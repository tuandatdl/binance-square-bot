#!/usr/bin/env python3
"""Daily Manual Copilot v3 — Pro Market Intelligence Private Telegram Briefing.

100% free pure-Python stdlib script (no paid LLM APIs, no Playwright):
  1. Fetches live Binance Spot 24h (data-api.binance.vision), Perpetual
     Funding/OI (api.hyperliquid.xyz), Spot Orderflow + 7D breakouts + 48h
     rolling OI deltas (orderflow_engine.py), and Macro/On-chain + Binance
     Opportunities (macro_onchain.py).
  2. Builds a 3-part ready-to-copy growth package:
       - Part 1: Comment Hunter (Top 3 hottest altcoins x 2 sharp regime-aware
         English comments each, weaving real Taker Buy %, Vol Spike, OI Delta,
         7D Breakout, Fear & Greed, and Stablecoin 7d flow + live Square post
         lookup with silent WAF fallback to hashtag/search links).
       - Part 2: 1 Manual Widget Post for tonight (balanced two-sided view with
         Orderflow/Macro context + exact Binance app Candle Chart Widget guide).
       - Part 3: CreatorPad & Binance Opportunities (live CreatorPad / Write to
         Earn / Launchpool / Megadrop announcements above the default link).
  3. Sends privately via Telegram Bot API (auto-splitting chunks <= 4000 chars),
     or saves locally to logs/daily_copilot_latest.md in --dry-run mode.
     Never commits drafts or exposes secrets.
"""

from __future__ import annotations

import argparse
import datetime
import html
from html.parser import HTMLParser
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from typing import Any

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(SCRIPTS_DIR)
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

from fetch_market_data import (  # noqa: E402
    HYPERLIQUID_INFO_URL,
    SPOT_24HR_URL,
    USER_AGENT,
    parse_hyperliquid_perps,
    request_json,
    to_float,
)
from macro_onchain import (  # noqa: E402
    fetch_binance_opportunities,
    fetch_macro_onchain,
)
from orderflow_engine import (  # noqa: E402
    build_asset_orderflow_block,
    fetch_spot_orderflow,
    load_market_history,
)

CASHTAG_BASE_RE = re.compile(r"^[A-Z]{2,10}$")
MAJOR_BASES = {"BTC", "ETH", "SOL", "BNB"}

EXCLUDED_BASES = {
    "USDT",
    "USDC",
    "FDUSD",
    "TUSD",
    "USDP",
    "USDE",
    "EUR",
    "BFUSD",
    "DAI",
    "BUSD",
    "USD1",
    "USDS",
    "RLUSD",
    "PYUSD",
    "AEUR",
    "EURI",
    "XUSD",
    "SUSD",
    "GUSD",
    "USDD",
    "CRVUSD",
    "EURC",
    "PAXG",
    "XAUT",
    "WBTC",
    "WETH",
    "WBETH",
    "WBNB",
    "WSOL",
    "BETH",
    "BNSOL",
    "STETH",
    "WSTETH",
    "CBETH",
    "WEETH",
    "RETH",
    "MSOL",
    "JITOSOL",
    "RENBTC",
    "CBBTC",
    "TBTC",
    "LBTC",
    "SOLVBTC",
    "USDCE",
    "USDBC",
    "HBTC",
}

SPOT_MIN_VOL_USD = 10_000_000.0
PERP_MIN_OI_USD = 500_000.0
TELEGRAM_CHUNK_LIMIT = 3850
CASHTAG_IN_TEXT_RE = re.compile(r"(?<![A-Za-z0-9])\$[A-Z]{2,10}\b")
PUBLISHED_AT_RE = re.compile(r"^Published-At-UTC:\s*(\S+)\s*$", re.MULTILINE)
WIDGET_COOLDOWN_HOURS = 12.0


def is_valid_altcoin(base: str) -> bool:
    return (
        bool(CASHTAG_BASE_RE.fullmatch(base))
        and base not in EXCLUDED_BASES
        and base not in MAJOR_BASES
    )


def _parse_iso_utc(value: Any) -> datetime.datetime | None:
    if not value or not isinstance(value, str):
        return None
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(datetime.timezone.utc)


def collect_recent_auto_published_symbols(
    now_utc: datetime.datetime | None = None,
    published_dir: str | None = None,
    anomaly_state_path: str | None = None,
    window_hours: float = WIDGET_COOLDOWN_HOURS,
) -> set[str]:
    """Collect uppercase non-BTC $SYMBOLs published automatically in the last `window_hours`.

    Scans:
      1. `queue/published/*.md` (prefers `mtime`, bounded by `Published-At-UTC:` when present
         so fresh git checkouts in CI do not treat days-old archived posts as recent).
      2. `data/anomaly_state.json` (`coin_cooldowns` and `history` entries within the window).
    """
    now = now_utc or datetime.datetime.now(datetime.timezone.utc)
    cutoff = now - datetime.timedelta(hours=float(window_hours))
    pub_dir = published_dir or os.path.join(REPO_ROOT, "queue", "published")
    anom_path = anomaly_state_path or os.path.join(REPO_ROOT, "data", "anomaly_state.json")

    recent: set[str] = set()

    if os.path.isdir(pub_dir):
        for entry in sorted(os.listdir(pub_dir)):
            if not entry.endswith(".md"):
                continue
            full_path = os.path.join(pub_dir, entry)
            if not os.path.isfile(full_path):
                continue

            try:
                mtime_dt = datetime.datetime.fromtimestamp(
                    os.path.getmtime(full_path), tz=datetime.timezone.utc
                )
            except OSError:
                mtime_dt = None

            try:
                with open(full_path, "r", encoding="utf-8") as fh:
                    content = fh.read()
            except OSError:
                continue

            pub_dt = None
            m_pub = PUBLISHED_AT_RE.search(content)
            if m_pub:
                pub_dt = _parse_iso_utc(m_pub.group(1))

            if mtime_dt is not None and pub_dt is not None:
                # Honor mtime while preventing fresh git checkout from resurrecting old archives
                eff_dt = min(mtime_dt, pub_dt)
            else:
                eff_dt = mtime_dt or pub_dt

            if eff_dt is None or eff_dt < cutoff:
                continue

            body = content.split("\n---", 1)[0]
            for tag in CASHTAG_IN_TEXT_RE.findall(body):
                sym = tag[1:].upper()
                if sym and sym != "BTC":
                    recent.add(sym)

            if entry.startswith("anomaly_") and entry.endswith(".md"):
                parts = entry[:-3].split("_")
                if len(parts) >= 4 and parts[-1].isalpha():
                    slug_sym = parts[-1].upper()
                    if slug_sym != "BTC":
                        recent.add(slug_sym)

    if os.path.isfile(anom_path):
        try:
            with open(anom_path, "r", encoding="utf-8") as fh:
                state = json.load(fh)
        except Exception:
            state = None

        if isinstance(state, dict):
            cooldowns = state.get("coin_cooldowns")
            if isinstance(cooldowns, dict):
                for coin, ts_raw in cooldowns.items():
                    ts_dt = _parse_iso_utc(ts_raw)
                    sym = str(coin or "").strip().lstrip("$").upper()
                    if sym and sym != "BTC" and ts_dt is not None and ts_dt >= cutoff:
                        recent.add(sym)

            history = state.get("history")
            if isinstance(history, list):
                for item in history:
                    if not isinstance(item, dict):
                        continue
                    ts_dt = _parse_iso_utc(item.get("published_at_utc"))
                    if ts_dt is None or ts_dt < cutoff:
                        continue
                    coin = str(item.get("coin") or "").strip().lstrip("$").upper()
                    if coin and coin != "BTC":
                        recent.add(coin)
                    for tag in item.get("cashtags") or []:
                        sym = str(tag or "").strip().lstrip("$").upper()
                        if sym and sym != "BTC":
                            recent.add(sym)

    return recent


def _widget_candidate_score(rec: dict[str, Any]) -> tuple[float, float]:
    """Score liquid altcoins by clear 24h movement weighted by Binance Spot liquidity."""
    move = abs(float(rec.get("change_24h_pct") or 0.0))
    vol = float(rec.get("quote_vol_24h") or 0.0)
    return (move * (1.0 + min(3.0, vol / 30_000_000.0)), vol)


def select_manual_widget_altcoins(
    spot_map: dict[str, dict[str, Any]],
    recent_symbols: set[str],
    min_vol_usd: float = SPOT_MIN_VOL_USD,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Select 2 distinct active Binance Spot USDT altcoins for Section 2 Manual Widget Post.

    Priority:
      1. Fresh (not in 12h auto-published `recent_symbols`) with >= $10M 24h Spot vol,
         ranked by clear volatility + liquidity.
      2. Fresh with highest available 24h Spot vol (if fewer than 2 coins meet $10M).
      3. Fallback to recently auto-published altcoins ONLY if no other eligible altcoins exist.
    """
    recent_upper = {str(s).upper() for s in (recent_symbols or set())}
    valid_alts = [
        rec
        for rec in spot_map.values()
        if isinstance(rec, dict)
        and is_valid_altcoin(str(rec.get("base") or ""))
        and rec.get("has_spot", True)
        and float(rec.get("quote_vol_24h") or 0.0) > 0.0
    ]

    fresh_liquid = sorted(
        [
            r
            for r in valid_alts
            if r["base"] not in recent_upper and float(r.get("quote_vol_24h") or 0.0) >= min_vol_usd
        ],
        key=_widget_candidate_score,
        reverse=True,
    )
    fresh_other = sorted(
        [
            r
            for r in valid_alts
            if r["base"] not in recent_upper and float(r.get("quote_vol_24h") or 0.0) < min_vol_usd
        ],
        key=lambda r: (float(r.get("quote_vol_24h") or 0.0), abs(float(r.get("change_24h_pct") or 0.0))),
        reverse=True,
    )
    recent_liquid = sorted(
        [
            r
            for r in valid_alts
            if r["base"] in recent_upper and float(r.get("quote_vol_24h") or 0.0) >= min_vol_usd
        ],
        key=_widget_candidate_score,
        reverse=True,
    )
    recent_other = sorted(
        [
            r
            for r in valid_alts
            if r["base"] in recent_upper and float(r.get("quote_vol_24h") or 0.0) < min_vol_usd
        ],
        key=lambda r: (float(r.get("quote_vol_24h") or 0.0), abs(float(r.get("change_24h_pct") or 0.0))),
        reverse=True,
    )

    picked: list[dict[str, Any]] = []
    seen: set[str] = set()
    for pool in (fresh_liquid, fresh_other, recent_liquid, recent_other):
        for rec in pool:
            if len(picked) >= 2:
                break
            if rec["base"] not in seen:
                picked.append(rec)
                seen.add(rec["base"])
        if len(picked) >= 2:
            break

    if len(picked) < 2:
        raise ValueError("Need at least 2 active Binance Spot USDT altcoins for Manual Widget Post.")
    return picked[0], picked[1]


def get_widget_sentiment_label(coin: dict[str, Any]) -> str:
    """Return Binance Square sentiment label matching $ALT1's 24h price direction."""
    return "Giảm giá" if float(coin.get("change_24h_pct") or 0.0) < 0.0 else "Tăng giá"


def format_compact_usd(value: float | None, signed: bool = False) -> str:
    if value is None:
        return "N/A"
    v = float(value)
    abs_v = abs(v)
    if signed:
        sign = "+" if v > 0 else ("-" if v < 0 else "")
    else:
        sign = "-" if v < 0 else ""
    if abs_v >= 1_000_000_000:
        return f"{sign}${abs_v / 1_000_000_000:.2f}B"
    if abs_v >= 100_000_000:
        return f"{sign}${abs_v / 1_000_000:.0f}M"
    if abs_v >= 10_000_000:
        return f"{sign}${abs_v / 1_000_000:.1f}M"
    if abs_v >= 1_000_000:
        return f"{sign}${abs_v / 1_000_000:.2f}M"
    if abs_v >= 1_000:
        return f"{sign}${abs_v / 1_000:.0f}K"
    return f"{sign}${abs_v:.0f}"


def format_price(price: float | None) -> str:
    if price is None:
        return "N/A"
    p = float(price)
    if p >= 10_000:
        return f"${p / 1000:.1f}K"
    if p >= 1_000:
        return f"${p:,.0f}"
    if p >= 100:
        return f"${p:,.1f}"
    if p >= 1:
        return f"${p:.2f}"
    if p >= 0.01:
        return f"${p:.4f}".rstrip("0").rstrip(".")
    if p >= 0.0001:
        return f"${p:.5f}".rstrip("0").rstrip(".")
    return f"${p:.7f}".rstrip("0").rstrip(".")


def format_pct(value: float | None, decimals: int = 1) -> str:
    if value is None:
        return "N/A"
    v = float(value)
    sign = "+" if v > 0 else ""
    return f"{sign}{v:.{decimals}f}%"


def format_funding_8h(value: float | None) -> str:
    if value is None:
        return "N/A"
    v = float(value)
    decimals = 2 if abs(v) >= 0.1 else 3
    sign = "+" if v > 0 else ""
    return f"{sign}{v:.{decimals}f}%/8h-eq"


def fetch_square_posts_for_symbol(symbol: str, limit: int = 2) -> list[dict[str, str]]:
    """Best-effort lookup of recent English Binance Square posts for a symbol.

    Silently returns [] if blocked by AWS WAF (HTTP 202/403), rate-limited,
    non-JSON, or unavailable — never raises or prints errors.
    """
    endpoints = [
        (
            "https://www.binance.com/bapi/composite/v1/public/content/social/feed/list"
            f"?tagName={urllib.parse.quote(symbol)}&pageIndex=1&pageSize=10&lang=en"
        ),
        (
            "https://www.binance.com/bapi/composite/v1/public/pgc/openApi/content/search"
            f"?keyword={urllib.parse.quote('$' + symbol)}&pageIndex=1&pageSize=10"
        ),
    ]
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json",
        "Accept-Language": "en-US,en;q=0.9",
        "lang": "en",
    }

    for url in endpoints:
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=6) as resp:
                status = getattr(resp, "status", resp.getcode())
                if status != 200:
                    continue
                ctype = (resp.headers.get("Content-Type") or "").lower()
                if "json" not in ctype:
                    continue
                payload = json.loads(resp.read().decode("utf-8"))
        except Exception:
            continue

        if not isinstance(payload, dict):
            continue
        data = payload.get("data")
        items = []
        if isinstance(data, dict):
            for key in ("vos", "contents", "list", "items", "feedList"):
                if isinstance(data.get(key), list):
                    items = data[key]
                    break
        elif isinstance(data, list):
            items = data

        posts: list[tuple[int, dict[str, str]]] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            post_id = str(item.get("id") or item.get("contentId") or "").strip()
            if not post_id.isdigit():
                continue
            title_or_body = str(
                item.get("title") or item.get("bodyTextOnly") or item.get("content") or ""
            ).strip()
            if title_or_body:
                ascii_ratio = sum(1 for ch in title_or_body if ord(ch) < 128) / max(
                    1, len(title_or_body)
                )
                if ascii_ratio < 0.75:
                    continue
            likes = int(item.get("likeCount") or item.get("likes") or 0)
            comments = int(item.get("commentCount") or item.get("comments") or 0)
            views = int(item.get("viewCount") or item.get("views") or 0)
            engagement = likes * 3 + comments * 5 + (views // 100)
            snippet = re.sub(r"\s+", " ", title_or_body)[:75].strip()
            posts.append(
                (
                    engagement,
                    {
                        "id": post_id,
                        "url": f"https://app.binance.com/uni-qr/cpos/{post_id}",
                        "snippet": snippet or f"${symbol} discussion",
                    },
                )
            )

        if posts:
            posts.sort(key=lambda x: x[0], reverse=True)
            return [p[1] for p in posts[:limit]]

    return fetch_square_post_ids_via_search(symbol, limit=limit)


SQUARE_POST_ID_RE = re.compile(
    r"binance\.com/(?:[a-z]{2}(?:-[A-Z]{2})?/)?square/post/(\d{10,20})"
)


def extract_square_post_ids_from_text(raw_text: str, limit: int = 2) -> list[str]:
    """Extract unique Binance Square post IDs (10-20 digits) from raw RSS/HTML text."""
    if not raw_text or limit <= 0:
        return []
    decoded = urllib.parse.unquote(raw_text)
    seen: set[str] = set()
    ids: list[str] = []
    for source in (raw_text, decoded):
        for post_id in SQUARE_POST_ID_RE.findall(source):
            if post_id not in seen:
                seen.add(post_id)
                ids.append(post_id)
                if len(ids) >= limit:
                    return ids
    return ids


def fetch_square_post_ids_via_search(
    symbol: str,
    limit: int = 2,
    urlopen_fn=urllib.request.urlopen,
) -> list[dict[str, str]]:
    """Free search fallback (Bing RSS -> DuckDuckGo HTML) when Square API is WAF-blocked.

    Extracts real <POST_ID> values and builds native Binance App deep links:
    https://app.binance.com/uni-qr/cpos/{post_id}.
    """
    clean_sym = re.sub(r"[^A-Za-z0-9]", "", str(symbol or "")).upper()
    if not clean_sym or limit <= 0:
        return []

    encoded_sym = urllib.parse.quote(clean_sym)
    search_urls = (
        f"https://www.bing.com/search?format=rss&q=site%3Abinance.com%2Fen%2Fsquare%2Fpost+%22%24{encoded_sym}%22",
        f"https://html.duckduckgo.com/html/?q=site%3Abinance.com%2Fen%2Fsquare%2Fpost+%22%24{encoded_sym}%22",
    )
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
        ),
        "Accept": "application/rss+xml, application/xml, text/html;q=0.9, */*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }

    collected_ids: list[str] = []
    seen_ids: set[str] = set()
    for url in search_urls:
        if len(collected_ids) >= limit:
            break
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urlopen_fn(req, timeout=6) as resp:
                status = getattr(resp, "status", resp.getcode())
                if status != 200:
                    continue
                raw_body = resp.read().decode("utf-8", errors="replace")
        except Exception:
            continue

        for post_id in extract_square_post_ids_from_text(raw_body, limit=limit):
            if post_id not in seen_ids:
                seen_ids.add(post_id)
                collected_ids.append(post_id)
                if len(collected_ids) >= limit:
                    break

    return [
        {
            "id": pid,
            "url": f"https://app.binance.com/uni-qr/cpos/{pid}",
            "snippet": f"${clean_sym} Square post",
        }
        for pid in collected_ids[:limit]
    ]


def collect_market_briefing() -> dict[str, Any]:
    """Fetch live Spot, Perps, Orderflow, Macro/On-chain, and Binance Opportunities."""
    now_utc = datetime.datetime.now(datetime.timezone.utc)
    now_vn = now_utc.astimezone(datetime.timezone(datetime.timedelta(hours=7)))

    spot_24hr = request_json(SPOT_24HR_URL)
    if not isinstance(spot_24hr, list):
        print("[ERROR] Unexpected Binance Spot 24h payload.", file=sys.stderr)
        sys.exit(1)

    hl_payload = request_json(HYPERLIQUID_INFO_URL, payload={"type": "metaAndAssetCtxs"})
    hl_perps = parse_hyperliquid_perps(hl_payload)

    spot_map: dict[str, dict[str, Any]] = {}
    spot_alts: list[dict[str, Any]] = []
    for item in spot_24hr:
        if not isinstance(item, dict):
            continue
        symbol = item.get("symbol", "")
        if not symbol.endswith("USDT"):
            continue
        base = symbol[:-4]
        price = to_float(item.get("lastPrice"))
        pct_24h = to_float(item.get("priceChangePercent"))
        quote_vol = to_float(item.get("quoteVolume"))
        trade_count = int(item.get("count") or 0)
        high_24h = to_float(item.get("highPrice"))
        low_24h = to_float(item.get("lowPrice"))
        if (
            price is None
            or pct_24h is None
            or quote_vol is None
            or price <= 0.0
            or quote_vol <= 0.0
            or trade_count <= 0
        ):
            continue

        perp = hl_perps.get(base)
        rec = {
            "base": base,
            "symbol": symbol,
            "has_spot": True,
            "price": price,
            "change_24h_pct": pct_24h,
            "quote_vol_24h": round(quote_vol, 2),
            "high_24h": high_24h,
            "low_24h": low_24h,
            "funding_1h_pct": perp.get("lastFundingRatePercent") if perp else None,
            "funding_8h_eq_pct": perp.get("fundingRate8hEquivPercent") if perp else None,
            "open_interest_usd": perp.get("openInterestUsd") if perp else None,
        }
        spot_map[base] = rec
        if is_valid_altcoin(base) and quote_vol >= SPOT_MIN_VOL_USD:
            spot_alts.append(rec)

    if "BTC" not in spot_map:
        print("[ERROR] Missing BTCUSDT in Spot 24h payload.", file=sys.stderr)
        sys.exit(1)

    btc = spot_map["BTC"]

    spot_by_move = sorted(
        spot_alts,
        key=lambda x: (abs(x["change_24h_pct"]), x["quote_vol_24h"]),
        reverse=True,
    )
    spot_by_vol = sorted(
        spot_alts,
        key=lambda x: x["quote_vol_24h"],
        reverse=True,
    )

    # Strictly keep only Perp coins that have an active TRADING <BASE>USDT pair on Binance Spot
    funding_alts: list[dict[str, Any]] = []
    for asset, perp in hl_perps.items():
        if not is_valid_altcoin(asset) or asset not in spot_map:
            continue
        oi = perp.get("openInterestUsd")
        f8 = perp.get("fundingRate8hEquivPercent")
        if oi is None or f8 is None or float(oi) < PERP_MIN_OI_USD:
            continue
        sp = spot_map[asset]
        funding_alts.append(
            {
                "base": asset,
                "symbol": sp["symbol"],
                "has_spot": True,
                "price": sp["price"],
                "change_24h_pct": sp["change_24h_pct"],
                "quote_vol_24h": sp["quote_vol_24h"],
                "high_24h": sp["high_24h"],
                "low_24h": sp["low_24h"],
                "funding_1h_pct": perp.get("lastFundingRatePercent"),
                "funding_8h_eq_pct": float(f8),
                "open_interest_usd": float(oi),
            }
        )
    funding_alts.sort(
        key=lambda x: (abs(x["funding_8h_eq_pct"]), x["open_interest_usd"]),
        reverse=True,
    )

    top3: list[dict[str, Any]] = []
    picked_bases: set[str] = set()

    for candidate in spot_by_move:
        if len(top3) >= 2:
            break
        if candidate["base"] not in picked_bases:
            candidate["angle"] = "spot_mover"
            top3.append(candidate)
            picked_bases.add(candidate["base"])

    for fcand in funding_alts:
        if len(top3) >= 3:
            break
        if (
            fcand["base"] not in picked_bases
            and abs(fcand["funding_8h_eq_pct"]) >= 0.15
        ):
            fcand["angle"] = "funding_skew"
            top3.append(fcand)
            picked_bases.add(fcand["base"])

    for candidate in spot_by_move + spot_by_vol:
        if len(top3) >= 3:
            break
        if candidate["base"] not in picked_bases:
            candidate["angle"] = "high_volume"
            top3.append(candidate)
            picked_bases.add(candidate["base"])

    recent_auto_symbols = collect_recent_auto_published_symbols(now_utc=now_utc)
    spotlight, widget_peer = select_manual_widget_altcoins(
        spot_map, recent_auto_symbols, min_vol_usd=SPOT_MIN_VOL_USD
    )

    # Enrich BTC, Top 3, and Spotlight with real Spot Orderflow + 7D Breakout + 48h Rolling OI Deltas
    of_symbols = ["BTCUSDT"]
    daily_targets: list[str] = []
    for rec in top3 + [spotlight]:
        if rec.get("has_spot") and rec.get("symbol"):
            of_symbols.append(rec["symbol"])
            daily_targets.append(rec["symbol"])

    of_map = fetch_spot_orderflow(
        of_symbols,
        daily_breakout_symbols=daily_targets,
        max_symbols=8,
        max_daily_symbols=4,
    )
    snapshots = load_market_history()

    btc["orderflow"] = build_asset_orderflow_block(
        base_asset="BTC",
        spot_symbol="BTCUSDT",
        spot_orderflow_map=of_map,
        snapshots=snapshots,
        now_utc=now_utc,
        price_change_24h_pct=btc.get("change_24h_pct"),
        funding_8h_eq_pct=btc.get("funding_8h_eq_pct"),
        perp_oi_usd=btc.get("open_interest_usd"),
    )

    for rec in top3:
        rec["orderflow"] = build_asset_orderflow_block(
            base_asset=rec["base"],
            spot_symbol=rec["symbol"] if rec.get("has_spot") else None,
            spot_orderflow_map=of_map,
            snapshots=snapshots,
            now_utc=now_utc,
            price_change_24h_pct=rec.get("change_24h_pct"),
            funding_8h_eq_pct=rec.get("funding_8h_eq_pct"),
            perp_oi_usd=rec.get("open_interest_usd"),
        )
    if "orderflow" not in spotlight:
        spotlight["orderflow"] = build_asset_orderflow_block(
            base_asset=spotlight["base"],
            spot_symbol=spotlight["symbol"] if spotlight.get("has_spot") else None,
            spot_orderflow_map=of_map,
            snapshots=snapshots,
            now_utc=now_utc,
            price_change_24h_pct=spotlight.get("change_24h_pct"),
            funding_8h_eq_pct=spotlight.get("funding_8h_eq_pct"),
            perp_oi_usd=spotlight.get("open_interest_usd"),
        )

    # Fetch Macro/On-chain + Binance Opportunities (all fault-isolated)
    try:
        macro_onchain = fetch_macro_onchain()
    except Exception:
        macro_onchain = {
            "fear_greed": None,
            "stablecoins": None,
            "dex_volume": None,
            "btc_etf_flow": None,
            "btc_futures_positioning": None,
        }

    try:
        opportunities = fetch_binance_opportunities(max_items=3)
    except Exception:
        opportunities = []

    return {
        "timestamp_utc": now_utc.strftime("%Y-%m-%d %H:%M UTC"),
        "timestamp_vn": now_vn.strftime("%Y-%m-%d %H:%M VN"),
        "day_ordinal": now_utc.date().toordinal(),
        "btc": btc,
        "top3": top3,
        "spotlight": spotlight,
        "widget_peer": widget_peer,
        "recent_auto_symbols": sorted(recent_auto_symbols),
        "macro_onchain": macro_onchain,
        "opportunities": opportunities,
    }


def _flow_clause(coin: dict[str, Any]) -> str:
    """Compact factual orderflow clause using only non-None fields."""
    of = coin.get("orderflow") or {}
    bits: list[str] = []
    tb = of.get("taker_buy_pct_24h")
    vs = of.get("vol_spike_ratio")
    oi4 = of.get("oi_delta_4h_pct")
    brk = of.get("is_7d_high_breakout")
    if tb is not None:
        bits.append(f"Taker Buy {tb:.0f}%")
    if vs is not None:
        bits.append(f"{vs:.1f}x hourly vol")
    if brk is True:
        bits.append("7D high breakout")
    if oi4 is not None:
        bits.append(f"4h OI {format_pct(oi4, 1)}")
    return ", ".join(bits[:3])


def _macro_short_note(macro: dict[str, Any] | None) -> str:
    if not isinstance(macro, dict):
        return ""
    fg = macro.get("fear_greed") or {}
    sc = macro.get("stablecoins") or {}
    parts: list[str] = []
    if fg.get("value") is not None and fg.get("classification"):
        parts.append(f"Fear & Greed at {fg['value']} ({fg['classification']})")
    if sc.get("stablecoin_7d_change_usd") is not None:
        parts.append(
            f"7d stablecoin supply {format_compact_usd(sc['stablecoin_7d_change_usd'], signed=True)}"
        )
    return " and ".join(parts)


def _format_strike_compact(strike_usd: float | None) -> str:
    if strike_usd is None:
        return ""
    s = float(strike_usd)
    if s >= 1000:
        k = s / 1000.0
        return f"${k:.0f}K" if abs(k - round(k)) < 0.05 else f"${k:.1f}K"
    return f"${s:,.0f}"


def _shorten_prediction_question(question: str, max_len: int = 48) -> str:
    """Compact a prediction-market question cleanly while removing any third-party brand names."""
    q = re.sub(r"(?i)\b(?:polymarket|deribit)\b", "", question or "").strip()
    q = re.sub(r"^Will\s+(?:there\s+be\s+|the\s+)?", "", q, flags=re.IGNORECASE).rstrip("?").strip()
    q = re.sub(r"\s+", " ", q)
    if len(q) <= max_len:
        return q
    cut = q[: max_len - 1].rsplit(" ", 1)[0].rstrip(",;:-")
    return (cut or q[: max_len - 1]) + "…"


def _build_options_prediction_header(macro: dict[str, Any] | None) -> str:
    """Build 1 compact private Telegram header line for Options & Prediction Markets (non-None only)."""
    if not isinstance(macro, dict):
        return ""
    sections: list[str] = []

    opt = macro.get("deribit_options")
    if isinstance(opt, dict):
        opt_bits: list[str] = []
        if opt.get("btc_dvol") is not None:
            dvol_str = f"DVOL {float(opt['btc_dvol']):.1f}"
            chg = opt.get("btc_dvol_change_24h")
            direction = opt.get("btc_dvol_direction")
            if chg is not None and direction == "flat":
                dvol_str += " (flat)"
            elif chg is not None:
                dvol_str += f" ({float(chg):+.1f} 24h)"
            opt_bits.append(dvol_str)
        if opt.get("btc_put_call_oi_ratio") is not None:
            opt_bits.append(f"P/C OI {float(opt['btc_put_call_oi_ratio']):.2f}")
        if opt.get("btc_max_pain_usd") is not None:
            exp = opt.get("btc_max_pain_expiry")
            exp_txt = f" ({exp})" if exp else ""
            opt_bits.append(
                f"Max Pain {_format_strike_compact(opt['btc_max_pain_usd'])}{exp_txt}"
            )
        if opt_bits:
            sections.append("BTC Options: " + " · ".join(opt_bits))

    poly = macro.get("polymarket_odds")
    if isinstance(poly, list) and poly:
        odds_bits: list[str] = []
        for ev in poly[:2]:
            if not isinstance(ev, dict):
                continue
            q = _shorten_prediction_question(str(ev.get("question") or ""), max_len=42)
            prob = ev.get("yes_prob_pct")
            if q and prob is not None:
                odds_bits.append(f"{q} ({float(prob):.0f}%)")
        if odds_bits:
            sections.append("Prediction Odds: " + " · ".join(odds_bits))

    return " | ".join(sections)


def _build_neutral_alpha_clause(macro: dict[str, Any] | None) -> str:
    """Build 1 strictly neutral clause for Binance Square copy-paste posts (NEVER names Deribit/Polymarket)."""
    if not isinstance(macro, dict):
        return ""
    opt = macro.get("deribit_options")
    if isinstance(opt, dict):
        bits: list[str] = []
        if opt.get("btc_dvol") is not None:
            bits.append(f"DVOL near {float(opt['btc_dvol']):.1f}")
        if opt.get("btc_put_call_oi_ratio") is not None:
            bits.append(f"{float(opt['btc_put_call_oi_ratio']):.2f} P/C OI")
        if opt.get("btc_max_pain_usd") is not None:
            exp = opt.get("btc_max_pain_expiry")
            exp_txt = f" ({exp})" if exp else ""
            bits.append(
                f"{_format_strike_compact(opt['btc_max_pain_usd'])} max pain{exp_txt}"
            )
        if bits:
            return "BTC options positioning shows " + ", ".join(bits[:3])

    poly = macro.get("polymarket_odds")
    if isinstance(poly, list) and poly:
        top = poly[0]
        if isinstance(top, dict) and top.get("question") and top.get("yes_prob_pct") is not None:
            short_q = _shorten_prediction_question(str(top["question"]), max_len=52)
            return f"prediction markets price {float(top['yes_prob_pct']):.0f}% odds on '{short_q}'"
    return ""


def build_comments_for_coin(
    coin: dict[str, Any],
    btc: dict[str, Any],
    macro: dict[str, Any] | None,
    slot_index: int = 0,
    day_ordinal: int = 0,
) -> list[str]:
    """Generate 2 sharp, regime-aware English comments from a 12+ template bank."""
    tag = f"${coin['base']}"
    px = format_price(coin.get("price"))
    btc_px = format_price(btc.get("price"))
    btc_24h = format_pct(btc.get("change_24h_pct"), 1)
    pct_24h = coin.get("change_24h_pct")
    vol_24h = coin.get("quote_vol_24h")
    f8 = coin.get("funding_8h_eq_pct")
    oi = coin.get("open_interest_usd")
    of = coin.get("orderflow") or {}
    regime = of.get("regime") or "ACTIVE_ROTATION"
    flow_txt = _flow_clause(coin)
    flow_suffix = f" ({flow_txt})" if flow_txt else ""
    macro_note = _macro_short_note(macro)

    variant = (day_ordinal + slot_index) % 2
    vol_str = format_compact_usd(vol_24h)
    pct_str = format_pct(pct_24h, 1)

    if regime == "SPOT_LED_BREAKOUT":
        if variant == 0:
            c1 = (
                f"Clean spot-driven expansion on {tag} ({pct_str} in 24h) on {vol_str} Binance Spot volume near {px}{flow_suffix}. "
                f"When buyers consistently lift offers while $BTC sits {btc_24h} around {btc_px}, momentum tends to hold better than thin-book pumps."
            )
            lead_in = f"Even with {macro_note}, selective" if macro_note else "Selective"
            c2 = (
                f"Real orderflow is backing {tag} today{flow_suffix}. "
                f"{lead_in} liquidity is clearly chasing {tag} — the key watch into US hours is whether hourly volume stays above average or fades into consolidation."
            )
        else:
            c1 = (
                f"It is hard to ignore the spot tape on {tag}: {pct_str} around {px} with {vol_str} in 24h turnover{flow_suffix}. "
                f"Contrasted with a calm $BTC ({btc_24h} near {btc_px}), this reads like active spot accumulation rather than a leverage wick."
            )
            c2 = (
                f"Watching whether {tag} can hold its breakout structure above {px} while orderflow stays buyer-led{flow_suffix}. "
                f"Spot-backed leaders usually show their hand on the first shallow retest — are you tracking continuation or waiting for a pullback?"
            )
        return [c1, c2]

    if regime == "SHORT_SQUEEZE":
        c1 = (
            f"Classic squeeze dynamics on {tag} around {px}: {pct_str} over 24h with {format_funding_8h(f8)} market perp funding across {format_compact_usd(oi)} OI{flow_suffix}. "
            f"Bears paying steep carry into green candles usually fuel fast repricing while $BTC holds near {btc_px}."
        )
        c2 = (
            f"The key watch on {tag} now is post-squeeze follow-through — once short covering slows, "
            f"real spot bids ({vol_str} 24h vol) have to step in to defend {px}. Curious whether funding normalizes before the next move."
        )
        return [c1, c2]

    if regime == "CROWDED_SHORTS":
        spot_clause = (
            f" ({pct_str} on {vol_str} Binance Spot vol)"
            if vol_24h is not None and pct_24h is not None
            else ""
        )
        if variant == 0:
            c1 = (
                f"Downside positioning is crowded on {tag} right now — market perp funding sits at {format_funding_8h(f8)} "
                f"across {format_compact_usd(oi)} OI{spot_clause}{flow_suffix}. "
                f"With $BTC calm near {btc_px}, bears need timely spot weakness to justify that carry."
            )
            lead_in = f"Even with {macro_note}, paying" if macro_note else "Paying"
            c2 = (
                f"Tracking {tag} near {px} mainly for a funding reset. "
                f"{lead_in} {format_funding_8h(f8)} on {format_compact_usd(oi)} OI creates unwind risk whenever spot bids show up — how are you reading {tag} here?"
            )
        else:
            c1 = (
                f"Derivatives positioning on {tag} looks stretched at {format_funding_8h(f8)} perp funding with {format_compact_usd(oi)} OI{flow_suffix}. "
                f"Against balanced major pairs ($BTC at {btc_px}), skewed altcoin carry rarely stays extreme for long."
            )
            c2 = (
                f"Either spot weakness accelerates to validate {tag} shorts, or crowded positioning snaps back around funding intervals. "
                f"Keeping {px} and orderflow balance on watch rather than guessing direction."
            )
        return [c1, c2]

    if regime == "OVERHEATED_LONGS":
        c1 = (
            f"Long leverage is running hot on {tag} near {px}, with market perp funding elevated at {format_funding_8h(f8)} "
            f"on {format_compact_usd(oi)} OI{flow_suffix} — far hotter than $BTC around {btc_px}."
        )
        c2 = (
            f"When {tag} longs pay {format_funding_8h(f8)}, fresh spot turnover ({vol_str}) needs to stay strong to absorb carry pressure. "
            f"If spot momentum cools, crowded perps usually flush before resetting."
        )
        return [c1, c2]

    if regime == "DISTRIBUTION_RISK":
        if variant == 0:
            c1 = (
                f"Interesting divergence on {tag} near {px}: price is up {pct_str} on {vol_str} Binance Spot volume, "
                f"yet orderflow shows {flow_txt or 'sub-50% taker buying'}. Worth watching whether passive supply caps the run while $BTC sits near {btc_px}."
            )
            c2 = (
                f"After a {pct_str} push on {tag}, the tape matters more than the headline candle — "
                f"if net taker buying stays under 50%, late momentum bids often get absorbed into overhead supply. Watching how {px} reacts on volume dips."
            )
        else:
            c1 = (
                f"The headline move on {tag} looks huge ({pct_str} on {vol_str} 24h turnover), yet under the hood the tape shows {flow_txt or 'lagging taker flow'}. "
                f"High-beta spikes with soft taker aggression tend to turn choppy quickly if $BTC ({btc_px}) stays flat."
            )
            c2 = (
                f"Sellers are meeting strength on {tag} around {px} ({flow_txt or 'distribution tape'}). "
                f"Either buyers reclaim taker control above recent highs, or range mean-reversion kicks in — which side are you watching?"
            )
        return [c1, c2]

    # ACTIVE_ROTATION (split by up/down + slot variant)
    move_val = float(pct_24h or 0.0)
    if move_val >= 0:
        if variant == 0:
            c1 = (
                f"Active rotation into {tag} ({pct_str} in 24h) is backed by {vol_str} in Binance Spot volume near {px}{flow_suffix}. "
                f"While $BTC holds {btc_24h} around {btc_px}, real eight-figure liquidity shows traders focusing selectively on high-beta books."
            )
            lead_in = f"Even with {macro_note}, the" if macro_note else "The"
            c2 = (
                f"{tag} has already printed {vol_str} in 24h turnover around {px}{flow_suffix}. "
                f"{lead_in} real test into US hours is whether bids defend intraday structure once initial volume cools — are you tracking continuation or a retest?"
            )
        else:
            c1 = (
                f"Liquidity is concentrating in {tag} today — {vol_str} in 24h Binance Spot turnover with price up {pct_str} near {px}{flow_suffix}, "
                f"diverging cleanly from a quiet $BTC at {btc_px}."
            )
            c2 = (
                f"Orderflow check on {tag} ({flow_txt or vol_str + ' 24h vol'}): "
                f"tight consolidation near {px} usually signals healthier rotation than vertical chases. Watching how volume behaves into the next session."
            )
    else:
        if variant == 0:
            c1 = (
                f"Heavy two-way repricing is underway on {tag} ({pct_str} in 24h) on {vol_str} Binance Spot turnover near {px}{flow_suffix}, "
                f"diverging from $BTC ({btc_24h} at {btc_px}). Watching whether spot bids start absorbing supply here."
            )
            c2 = (
                f"After a {pct_str} slide on {vol_str} volume, {tag} needs seller exhaustion and steadier orderflow{flow_suffix} "
                f"before building a reliable base around {px}."
            )
        else:
            c1 = (
                f"{tag} is seeing a sharp pullback ({pct_str} near {px} on {vol_str} turnover){flow_suffix} even as $BTC stays near {btc_px}. "
                f"High-volume drawdowns usually mark either forced unwinds or early dip absorption."
            )
            c2 = (
                f"Keeping {tag} on watch around {px} and waiting for taker buy balance to stabilize before calling a floor. "
                f"Are you watching {tag} for a bounce or staying patient?"
            )
    return [c1, c2]


def build_manual_widget_post(
    spotlight: dict[str, Any],
    btc: dict[str, Any],
    macro: dict[str, Any] | None,
    secondary: dict[str, Any] | None = None,
) -> str:
    """Build 1 compact 4-paragraph English post (420-560 chars) for the Manual Candle Chart Widget.

    Strictly uses 100% publicly verifiable data only: Spot price, 24h %, 24h range,
    Binance Spot 24h volume, BTC Perp OI, and Fear & Greed Index. Never includes
    micro/derived metrics (Taker Buy, hourly volume, 4h OI delta, stablecoin 7d) or
    competitor names. Attaches '$' to each coin ($ALT1, $ALT2, $BTC) exactly once in
    paragraph 1 (total 3 $cashtag occurrences across the entire post) and uses bare
    tickers in paragraphs 2-4 to satisfy Binance Square's 3-coin editor limit.
    """
    base1 = str(spotlight["base"]).upper()
    tag1 = f"${base1}"
    px1 = format_price(spotlight.get("price"))
    pct1 = float(spotlight.get("change_24h_pct") or 0.0)
    pct1_str = format_pct(pct1, 1)
    vol1_str = format_compact_usd(spotlight.get("quote_vol_24h"))

    low_raw = to_float(spotlight.get("low_24h"))
    high_raw = to_float(spotlight.get("high_24h"))
    has_range = low_raw is not None and high_raw is not None and low_raw > 0 and high_raw > 0
    low_px = format_price(low_raw) if has_range else px1
    high_px = format_price(high_raw) if has_range else px1
    mid_px = format_price((low_raw + high_raw) / 2.0) if has_range else px1
    range_clause = f", range {low_px}–{high_px}" if has_range else ""

    btc_px = format_price(btc.get("price"))
    btc_pct = float(btc.get("change_24h_pct") or 0.0)
    btc_24h = format_pct(btc_pct, 1)
    btc_vol = format_compact_usd(btc.get("quote_vol_24h"))
    btc_oi = btc.get("open_interest_usd")
    btc_state = (
        "held"
        if abs(btc_pct) < 2.0
        else ("pushed" if btc_pct >= 0.0 else "pulled back")
    )

    fg = (macro or {}).get("fear_greed") or {}
    fg_val = fg.get("value")
    fg_cls = fg.get("classification")
    if fg_val is not None and fg_cls:
        fg_str = f"Fear & Greed {fg_val} ({fg_cls})"
    elif fg_val is not None:
        fg_str = f"Fear & Greed {fg_val}"
    else:
        fg_str = ""

    if btc_oi and fg_str:
        btc_ctx = f"BTC perp OI sits at {format_compact_usd(btc_oi)}; {fg_str}."
    elif fg_str:
        btc_ctx = f"BTC Spot vol sits at {btc_vol}; {fg_str}."
    elif btc_oi:
        btc_ctx = f"BTC perp OI sits at {format_compact_usd(btc_oi)} on {btc_vol} Spot vol."
    else:
        btc_ctx = f"BTC logged {btc_vol} in 24h Binance Spot vol."

    verb1 = "rallied" if pct1 >= 0.0 else "slid"
    negative_tail = (
        "altcoin selling is outpacing majors."
        if btc_pct < 0.0
        else "altcoin pressure splits from majors."
    )

    if secondary and str(secondary.get("base") or "").upper() not in ("", base1, "BTC"):
        base2 = str(secondary["base"]).upper()
        tag2 = f"${base2}"
        px2 = format_price(secondary.get("price"))
        pct2 = float(secondary.get("change_24h_pct") or 0.0)
        pct2_str = format_pct(pct2, 1)
        vol2_str = format_compact_usd(secondary.get("quote_vol_24h"))
        verb2 = "climbed" if pct2 >= 0.0 else "dropped"

        if (pct1 >= 0.0) == (pct2 >= 0.0):
            pair_hook = f"{tag1} {verb1} {pct1_str} and {tag2} {verb2} {pct2_str}"
            btc_conn = "while"
            tail = "selective rotation is active." if pct1 >= 0.0 else negative_tail
        else:
            pair_hook = f"{tag1} {verb1} {pct1_str} while {tag2} {verb2} {pct2_str}"
            btc_conn = "as"
            tail = "spot divergence is widening."

        p1 = f"{pair_hook} {btc_conn} $BTC {btc_state} {btc_24h} near {btc_px}—{tail}"
        p2 = (
            f"Binance Spot 24h: {base1} {px1} ({vol1_str} vol{range_clause}); "
            f"{base2} {px2} ({vol2_str} vol). {btc_ctx}"
        )
        p4 = (
            f"Chasing {base1}, rotating to {base2}, or waiting on BTC? NFA."
            if pct1 >= 0.0
            else f"Waiting on a {base1} base, watching {base2}, or sticking with BTC? NFA."
        )
    else:
        tail = "selective rotation is active." if pct1 >= 0.0 else negative_tail
        p1 = f"{tag1} {verb1} {pct1_str} near {px1} while $BTC {btc_state} {btc_24h} around {btc_px}—{tail}"
        p2 = f"Binance Spot 24h: {base1} at {px1} ({vol1_str} vol{range_clause}). {btc_ctx}"
        p4 = (
            f"Tracking {base1} continuation here, or waiting for BTC to lead? NFA."
            if pct1 >= 0.0
            else f"Watching {base1} build a base here, or staying patient with BTC? NFA."
        )

    if pct1 >= 0.0:
        p3 = (
            f"{base1}/USDT watch:\n"
            f"- Continuation: Holding {mid_px} mid-range keeps {high_px} in play.\n"
            f"- Fade risk: Losing {low_px} 24h support invites a pullback."
        )
    else:
        p3 = (
            f"{base1}/USDT watch:\n"
            f"- Continuation: Losing {low_px} 24h support extends downside.\n"
            f"- Fade risk: Reclaiming {mid_px} mid-range signals dip absorption."
        )

    return f"{p1}\n\n{p2}\n\n{p3}\n\n{p4}"


TELEGRAM_ALLOWED_TAGS = {"b", "strong", "i", "em", "u", "ins", "s", "strike", "del", "code", "pre", "a", "blockquote"}


def h(value: Any) -> str:
    """Escape text for Telegram HTML parse_mode (<, >, & -> HTML entities)."""
    return html.escape(str(value if value is not None else ""), quote=False)


class _TelegramHTMLValidator(HTMLParser):
    """Strict validator for Telegram Bot API HTML subset and balanced tag nesting."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.stack: list[str] = []
        self.errors: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t not in TELEGRAM_ALLOWED_TAGS:
            self.errors.append(f"Unsupported Telegram HTML tag <{tag}>")
        self.stack.append(t)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if not self.stack:
            self.errors.append(f"Unexpected closing tag </{tag}> with empty stack")
            return
        top = self.stack.pop()
        if top != t:
            self.errors.append(f"Mismatched closing tag </{tag}> (expected </{top}>)")

    def handle_data(self, data: str) -> None:
        if "<" in data or ">" in data:
            self.errors.append(f"Unescaped angle bracket in text data: {data[:40]!r}")


def validate_telegram_html(chunk: str, max_chars: int = 4000) -> None:
    """Raise ValueError if chunk exceeds max_chars or has invalid/unbalanced Telegram HTML."""
    if len(chunk) > max_chars:
        raise ValueError(
            f"Telegram HTML chunk exceeds {max_chars} chars (got {len(chunk)} chars)"
        )
    parser = _TelegramHTMLValidator()
    parser.feed(chunk)
    parser.close()
    if parser.stack:
        parser.errors.append(f"Unclosed Telegram HTML tag(s): {parser.stack}")
    if parser.errors:
        raise ValueError("Invalid Telegram HTML: " + "; ".join(parser.errors))


def _format_etf_millions(value: float | None) -> str:
    if value is None:
        return "N/A"
    v = float(value)
    sign = "+" if v > 0 else ("-" if v < 0 else "")
    return f"{sign}${abs(v):.1f}M"


def _build_institutional_block(macro: dict[str, Any] | None) -> str:
    """Build a concise 2-3 line Telegram HTML block for US Spot BTC ETF & Binance Top Trader L/S."""
    if not isinstance(macro, dict):
        return ""
    etf = macro.get("btc_etf_flow")
    pos = macro.get("btc_futures_positioning")
    lines: list[str] = []

    if isinstance(etf, dict) and etf.get("total_net_flow_m") is not None:
        etf_date = f" ({etf['date']})" if etf.get("date") else ""
        total_txt = _format_etf_millions(etf.get("total_net_flow_m"))
        detail_bits: list[str] = []
        if etf.get("ibit_m") is not None:
            detail_bits.append(f"IBIT {_format_etf_millions(etf.get('ibit_m'))}")
        if etf.get("fbtc_m") is not None:
            detail_bits.append(f"FBTC {_format_etf_millions(etf.get('fbtc_m'))}")
        detail_str = f" ({' · '.join(detail_bits)})" if detail_bits else ""
        lines.append(
            "• " + h(f"US Spot ETF{etf_date}: Total {total_txt}{detail_str} — Farside")
        )

    if isinstance(pos, dict) and (
        pos.get("top_trader_pos_ls") is not None
        or pos.get("top_trader_acc_ls") is not None
        or pos.get("global_acc_ls") is not None
    ):
        pos_date = f" ({pos['date']})" if pos.get("date") else ""
        pos_bits: list[str] = []
        if pos.get("top_trader_pos_ls") is not None:
            pos_bits.append(f"Pos {float(pos['top_trader_pos_ls']):.2f}")
        if pos.get("top_trader_acc_ls") is not None:
            pos_bits.append(f"Acc {float(pos['top_trader_acc_ls']):.2f}")
        if pos.get("global_acc_ls") is not None:
            pos_bits.append(f"Global {float(pos['global_acc_ls']):.2f}")
        lines.append(
            "• " + h(f"Top Trader L/S{pos_date}: {' · '.join(pos_bits)} (Binance Futures)")
        )

    if not lines:
        return ""
    return "\n".join([f"🏛️ <b>{h('DÒNG TIỀN TỔ CHỨC & CÁ VOI ($BTC)')}</b>", *lines])


def assemble_copilot_message(brief: dict[str, Any]) -> str:
    """Assemble the complete 3-part Daily Manual Copilot v3.2 briefing in Telegram HTML."""
    btc = brief["btc"]
    top3 = brief["top3"]
    spotlight = brief["spotlight"]
    macro = brief.get("macro_onchain") or {}
    opportunities = brief.get("opportunities") or []

    # Macro & On-chain header line (strictly non-None fields)
    macro_bits: list[str] = []
    fg = macro.get("fear_greed") or {}
    if fg.get("value") is not None:
        cls_txt = f" ({fg['classification']})" if fg.get("classification") else ""
        delta_txt = (
            f" [{fg['delta_1d']:+d} 1d]" if fg.get("delta_1d") is not None else ""
        )
        macro_bits.append(f"Fear & Greed: {fg['value']}{cls_txt}{delta_txt}")
    sc = macro.get("stablecoins") or {}
    if sc.get("stablecoin_7d_change_usd") is not None:
        pct_s = (
            f" ({format_pct(sc['stablecoin_7d_change_pct'], 2)})"
            if sc.get("stablecoin_7d_change_pct") is not None
            else ""
        )
        macro_bits.append(
            f"Stablecoins 7d: {format_compact_usd(sc['stablecoin_7d_change_usd'], signed=True)}{pct_s}"
        )
    dx = macro.get("dex_volume") or {}
    if dx.get("dex_vol_24h_usd") is not None:
        dx_chg = (
            f" ({format_pct(dx['dex_vol_change_1d_pct'], 1)} 1d)"
            if dx.get("dex_vol_change_1d_pct") is not None
            else ""
        )
        macro_bits.append(f"DEX 24h: {format_compact_usd(dx['dex_vol_24h_usd'])}{dx_chg}")

    header_lines: list[str] = [
        f"<b>🚀 DAILY MANUAL COPILOT v3.2 — {h(brief['timestamp_vn'])} ({h(brief['timestamp_utc'])})</b>",
        h(
            f"📊 Market Anchor: $BTC {format_price(btc['price'])} ({format_pct(btc['change_24h_pct'], 1)} 24h, "
            f"Spot Vol {format_compact_usd(btc['quote_vol_24h'])}, "
            f"Perp OI {format_compact_usd(btc.get('open_interest_usd'))})"
        ),
    ]
    if macro_bits:
        header_lines.append("🌐 " + h("Macro & On-chain: " + " · ".join(macro_bits)))

    opt_pred_header = _build_options_prediction_header(macro)
    if opt_pred_header:
        header_lines.append("🎯 " + h("Options & Prediction Markets: " + opt_pred_header))

    blocks: list[str] = ["\n".join(header_lines)]

    institutional_block = _build_institutional_block(macro)
    if institutional_block:
        blocks.append(institutional_block)

    blocks.append(
        (
            "━━━━━━━━━━━━━━━━━━━━\n"
            "<b>1️⃣ COMMENT HUNTER (Top 3 Coin Nóng — Chạm để Copy)</b>\n"
            "━━━━━━━━━━━━━━━━━━━━"
        )
    )

    for idx, coin in enumerate(top3, start=1):
        sym = coin["base"]
        px = format_price(coin.get("price"))
        of = coin.get("orderflow") or {}
        stat_bits: list[str] = []
        if coin.get("change_24h_pct") is not None:
            stat_bits.append(f"24h {format_pct(coin['change_24h_pct'], 1)}")
        if coin.get("quote_vol_24h") is not None:
            stat_bits.append(f"Vol {format_compact_usd(coin['quote_vol_24h'])}")
        if coin.get("funding_8h_eq_pct") is not None and coin.get("open_interest_usd") is not None:
            stat_bits.append(
                f"Funding {format_funding_8h(coin['funding_8h_eq_pct'])} | OI {format_compact_usd(coin['open_interest_usd'])}"
            )
        if of.get("taker_buy_pct_24h") is not None:
            stat_bits.append(f"Taker Buy {of['taker_buy_pct_24h']:.0f}%")
        if of.get("vol_spike_ratio") is not None:
            stat_bits.append(f"Vol {of['vol_spike_ratio']:.1f}x")
        if of.get("is_7d_high_breakout") is True:
            stat_bits.append("7D Breakout")
        if of.get("oi_delta_4h_pct") is not None:
            stat_bits.append(f"OI 4h {format_pct(of['oi_delta_4h_pct'], 1)}")
        regime = of.get("regime")
        if regime:
            stat_bits.append(regime)
        stats_line = " · ".join(stat_bits)

        live_posts = fetch_square_posts_for_symbol(sym, limit=2)
        hashtag_url = f"https://www.binance.com/en/square/hashtag/{sym}"

        coin_lines: list[str] = [
            f"🔥 <b>#{idx}</b> <code>${h(sym)}</code> ({h(px)}) — {h(stats_line)}"
        ]
        if live_posts:
            for p_idx, post in enumerate(live_posts, start=1):
                coin_lines.append(f"📱 App Post #{p_idx}: {h(post['url'])}")
        coin_lines.append(
            f"🌐 Web/Browser: {h(hashtag_url)} · Copy: <code>${h(sym)}</code>"
        )

        comments = build_comments_for_coin(
            coin,
            btc,
            macro,
            slot_index=idx - 1,
            day_ordinal=brief["day_ordinal"],
        )
        coin_lines.append(f"💬 <b>Comment A:</b>\n<pre>{h(comments[0])}</pre>")
        coin_lines.append(f"💬 <b>Comment B:</b>\n<pre>{h(comments[1])}</pre>")
        blocks.append("\n".join(coin_lines))

    widget_peer = brief.get("widget_peer")
    if widget_peer is None:
        for cand in top3:
            if cand.get("base") and cand["base"] not in (spotlight["base"], "BTC"):
                widget_peer = cand
                break

    widget_post = build_manual_widget_post(spotlight, btc, macro, secondary=widget_peer)
    spot_sym = spotlight["base"]
    sentiment_label = get_widget_sentiment_label(spotlight)
    header_tags = (
        f"<code>${h(spot_sym)}</code> + <code>${h(widget_peer['base'])}</code>"
        if widget_peer
        else f"<code>${h(spot_sym)}</code>"
    )
    guide_line = (
        f"Dán bài -> Gắn Widget nến {spot_sym}/USDT -> "
        f"Chọn nhãn {sentiment_label} -> Đăng "
        f"(nên đăng trước 20:00 hoặc sau 21:00 để tránh sát bài 20:30)"
    )

    blocks.append(
        "\n".join(
            [
                "━━━━━━━━━━━━━━━━━━━━",
                f"<b>2️⃣ BÀI VIẾT THỦ CÔNG GẮN WIDGET TỐI NAY</b> ({header_tags})",
                "━━━━━━━━━━━━━━━━━━━━",
                f"<pre>{h(widget_post)}</pre>",
                f"👉 {h(guide_line)}",
            ]
        )
    )

    opp_lines: list[str] = [
        "━━━━━━━━━━━━━━━━━━━━",
        f"<b>3️⃣ {h('NHẮC KIỂM TRA CREATORPAD & CƠ HỘI BINANCE')}</b>",
        "━━━━━━━━━━━━━━━━━━━━",
    ]
    if opportunities:
        opp_lines.append(
            h(
                "📢 Thông báo Binance mới lọc được (CreatorPad / Write to Earn / Launchpool / Megadrop):"
            )
        )
        for opp in opportunities:
            date_tag = f"[{opp['release_date']}] " if opp.get("release_date") else ""
            opp_lines.append(f"- {h(date_tag + opp['title'])}")
            opp_lines.append(f"  {h(opp['url'])}")
        opp_lines.append("")

    opp_lines.extend(
        [
            h("Kiểm tra nhanh các chiến dịch CreatorPad đang mở thưởng USDC tối nay (1 phút):"),
            "https://www.binance.com/en/square/hashtag/creatorpad",
        ]
    )
    blocks.append("\n".join(opp_lines))

    return "\n\n".join(blocks).strip() + "\n"


def _split_top_level_html_blocks(text: str) -> list[str]:
    """Split HTML text on blank lines (\\n\\n) ONLY outside <pre>...</pre> blocks
    so multi-paragraph <pre> blocks are never torn in half."""
    raw_parts = text.split("\n\n")
    blocks: list[str] = []
    buf: list[str] = []
    in_pre = False

    for part in raw_parts:
        buf.append(part)
        opens = len(re.findall(r"(?i)<pre(?:\s[^>]*)?>", part))
        closes = len(re.findall(r"(?i)</pre>", part))
        if opens > closes:
            in_pre = True
        elif closes > opens:
            in_pre = False
        if not in_pre:
            blocks.append("\n\n".join(buf))
            buf = []

    if buf:
        blocks.append("\n\n".join(buf))
    return blocks


def _split_oversized_html_block(block: str, max_len: int) -> list[str]:
    """Safely split a single oversized block without leaving unclosed <pre> tags."""
    if len(block) <= max_len:
        return [block]

    # Split line-by-line while tracking <pre> state so every sub-chunk stays valid HTML
    sub_chunks: list[str] = []
    current_lines: list[str] = []
    current_len = 0
    in_pre = False

    def flush(close_pre: bool) -> None:
        nonlocal current_lines, current_len
        if not current_lines:
            return
        body = "\n".join(current_lines)
        if close_pre:
            body += "</pre>"
        sub_chunks.append(body)
        current_lines = []
        current_len = 0

    for line in block.splitlines():
        opens = len(re.findall(r"(?i)<pre(?:\s[^>]*)?>", line))
        closes = len(re.findall(r"(?i)</pre>", line))
        # Reserve room for closing </pre> if we are currently inside a <pre> block
        reserve = 6 if (in_pre or opens > closes) else 0
        added_len = len(line) + (1 if current_lines else 0)
        if current_lines and current_len + added_len + reserve > max_len:
            flush(close_pre=in_pre)
            if in_pre:
                current_lines.append("<pre>" + line)
                current_len = len(line) + 5
            else:
                current_lines.append(line)
                current_len = len(line)
        else:
            current_lines.append(line)
            current_len += added_len

        if opens > closes:
            in_pre = True
        elif closes > opens:
            in_pre = False

    flush(close_pre=False)
    return sub_chunks


def split_telegram_chunks(text: str, max_len: int = TELEGRAM_CHUNK_LIMIT) -> list[str]:
    """Split Telegram HTML cleanly across top-level blocks so every chunk <= 4000 chars
    and never cuts through an open HTML tag."""
    text = text.strip()
    if len(text) <= max_len:
        validate_telegram_html(text)
        return [text]

    # Reserve prefix overhead for "<b>[i/N]</b>\n" when multiple chunks are needed
    effective_limit = min(max_len, 4000) - 20
    blocks = _split_top_level_html_blocks(text)

    chunks: list[str] = []
    current = ""
    for blk in blocks:
        candidate = f"{current}\n\n{blk}" if current else blk
        if len(candidate) <= effective_limit:
            current = candidate
            continue
        if current:
            chunks.append(current)
            current = ""
        if len(blk) <= effective_limit:
            current = blk
        else:
            for sub in _split_oversized_html_block(blk, effective_limit):
                chunks.append(sub)
    if current:
        chunks.append(current)

    if len(chunks) > 1:
        total = len(chunks)
        chunks = [f"<b>[{i}/{total}]</b>\n{chunk}" for i, chunk in enumerate(chunks, start=1)]

    for chunk in chunks:
        validate_telegram_html(chunk)
    return chunks


def send_telegram_messages(text: str) -> None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print(
            "[ERROR] Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID environment variables.",
            file=sys.stderr,
        )
        sys.exit(1)

    chunks = split_telegram_chunks(text)
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    for idx, chunk in enumerate(chunks, start=1):
        payload = json.dumps(
            {
                "chat_id": chat_id,
                "text": chunk,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                status = getattr(resp, "status", resp.getcode())
                if status != 200:
                    print(
                        f"[ERROR] Telegram sendMessage chunk {idx}/{len(chunks)} returned HTTP {status}.",
                        file=sys.stderr,
                    )
                    sys.exit(1)
        except Exception as exc:
            safe_err = str(exc).replace(token, "***")
            print(
                f"[ERROR] Failed sending Telegram chunk {idx}/{len(chunks)}: {safe_err}",
                file=sys.stderr,
            )
            sys.exit(1)
        print(
            f"[SUCCESS] Sent Telegram HTML chunk {idx}/{len(chunks)} ({len(chunk)} chars)."
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Daily Manual Copilot v3 (Private Telegram Briefing)")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Generate HTML briefing, validate chunks, and save locally to logs/daily_copilot_latest.md.",
    )
    args = parser.parse_args()

    print("[INFO] Collecting live Spot, Perp, Orderflow & Macro data for Daily Manual Copilot v3 ...")
    brief = collect_market_briefing()
    message = assemble_copilot_message(brief)
    chunks = split_telegram_chunks(message)

    peer_base = (brief.get("widget_peer") or {}).get("base")
    widget_pair_txt = (
        f"{brief['spotlight']['base']}/{peer_base}"
        if peer_base
        else brief["spotlight"]["base"]
    )
    cooldown_list = brief.get("recent_auto_symbols") or []
    print(
        f"[INFO] Assembled Copilot v3 HTML package: {len(message)} chars across {len(chunks)} Telegram chunk(s) "
        f"(chunk sizes: {[len(c) for c in chunks]}). "
        f"Top 3: {', '.join(c['base'] for c in brief['top3'])} | Widget Pair: {widget_pair_txt} "
        f"(12h auto-cooldown skipped: {', '.join(cooldown_list) or 'none'}) | "
        f"Opportunities found: {len(brief.get('opportunities') or [])}"
    )
    print(f"[PASS] Telegram HTML validation passed for all {len(chunks)} chunk(s) (balanced tags, <= 4000 chars).")

    if args.dry_run:
        logs_dir = os.path.join(REPO_ROOT, "logs")
        os.makedirs(logs_dir, exist_ok=True)
        out_path = os.path.join(logs_dir, "daily_copilot_latest.md")
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(message)
        print(f"[DRY-RUN SUCCESS] Saved private HTML preview locally to {out_path} (gitignored).")
        return

    send_telegram_messages(message)
    print("[SUCCESS] Daily Manual Copilot v3 delivered privately via Telegram (HTML mode).")


if __name__ == "__main__":
    main()
