#!/usr/bin/env python3
"""Daily Manual Copilot — Private Telegram Growth Briefing (12:30 UTC / 19:30 VN).

100% free pure-Python script (stdlib only, no paid LLM APIs, no Playwright):
  1. Fetches live Binance Spot 24h (data-api.binance.vision) and Perpetual
     Funding/OI (api.hyperliquid.xyz) market data.
  2. Builds a 3-part ready-to-copy growth package:
       - Part 1: Comment Hunter (Top 3 hottest altcoins x 2 sharp English
         comments each, with live Binance Square post lookup + silent WAF
         fallback to hashtag/search links).
       - Part 2: 1 Manual Widget Post for tonight (balanced two-sided view +
         exact Binance app Candle Chart Widget instructions).
       - Part 3: CreatorPad USDC campaign check reminder.
  3. Sends privately via Telegram Bot API (auto-splitting chunks <= 4000 chars),
     or saves locally to logs/daily_copilot_latest.md in --dry-run mode.
     Never commits drafts or exposes secrets.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys
import urllib.error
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

CASHTAG_BASE_RE = re.compile(r"^[A-Z]{2,10}$")
MAJOR_BASES = {"BTC", "ETH", "SOL", "BNB"}

EXCLUDED_BASES = {
    # Stablecoins & fiat/gold-pegged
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
    # Wrapped & liquid-staked tokens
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
TELEGRAM_CHUNK_LIMIT = 3850  # safely below Telegram's 4096-char ceiling


def is_valid_altcoin(base: str) -> bool:
    return (
        bool(CASHTAG_BASE_RE.fullmatch(base))
        and base not in EXCLUDED_BASES
        and base not in MAJOR_BASES
    )


def format_compact_usd(value: float | None) -> str:
    if value is None:
        return "N/A"
    v = abs(float(value))
    sign = "-" if float(value) < 0 else ""
    if v >= 1_000_000_000:
        return f"{sign}${v / 1_000_000_000:.2f}B"
    if v >= 100_000_000:
        return f"{sign}${v / 1_000_000:.0f}M"
    if v >= 10_000_000:
        return f"{sign}${v / 1_000_000:.1f}M"
    if v >= 1_000_000:
        return f"{sign}${v / 1_000_000:.2f}M"
    if v >= 1_000:
        return f"{sign}${v / 1_000:.0f}K"
    return f"{sign}${v:.0f}"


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
            # Prefer English ASCII-heavy posts with engagement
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
                        "url": f"https://www.binance.com/en/square/post/{post_id}",
                        "snippet": snippet or f"${symbol} discussion",
                    },
                )
            )

        if posts:
            posts.sort(key=lambda x: x[0], reverse=True)
            return [p[1] for p in posts[:limit]]

    return []


def collect_market_briefing() -> dict[str, Any]:
    """Fetch live Spot 24h + Perpetual Futures data and select Top 3 hot altcoins + spotlight."""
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
        high_24h = to_float(item.get("highPrice"))
        low_24h = to_float(item.get("lowPrice"))
        if price is None or pct_24h is None or quote_vol is None:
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

    # Sort spot altcoins by momentum + liquidity heat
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

    # Sort perp funding outliers (prefer coins with meaningful OI >= $500K)
    funding_alts: list[dict[str, Any]] = []
    for asset, perp in hl_perps.items():
        if not is_valid_altcoin(asset):
            continue
        oi = perp.get("openInterestUsd")
        f8 = perp.get("fundingRate8hEquivPercent")
        if oi is None or f8 is None or float(oi) < PERP_MIN_OI_USD:
            continue
        sp = spot_map.get(asset)
        funding_alts.append(
            {
                "base": asset,
                "symbol": sp["symbol"] if sp else f"{asset}-PERP",
                "has_spot": bool(sp),
                "price": sp["price"] if sp else perp.get("markPrice"),
                "change_24h_pct": sp["change_24h_pct"] if sp else None,
                "quote_vol_24h": sp["quote_vol_24h"] if sp else None,
                "high_24h": sp["high_24h"] if sp else None,
                "low_24h": sp["low_24h"] if sp else None,
                "funding_1h_pct": perp.get("lastFundingRatePercent"),
                "funding_8h_eq_pct": float(f8),
                "open_interest_usd": float(oi),
            }
        )
    funding_alts.sort(
        key=lambda x: (abs(x["funding_8h_eq_pct"]), x["open_interest_usd"]),
        reverse=True,
    )

    # Pick Top 3 hottest distinct altcoins:
    # Slot 1: #1 Spot Mover (big move + >= $10M vol)
    # Slot 2: #2 Spot Mover (or highest-volume active mover)
    # Slot 3: #1 Extreme Funding Outlier (if |8h-eq| >= 0.15%), else #3 Spot Mover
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

    # Pick the single best altcoin for the Manual Candle Chart Widget post tonight:
    # Must have a live Binance Spot USDT pair (<SYMBOL>/USDT) and strong liquidity + move.
    spot_candidates_for_widget = [c for c in top3 if c.get("has_spot")] or spot_by_move[:3]
    # Prefer high-liquidity mover (blend of |24h%| and log-scaled 24h volume)
    spotlight = max(
        spot_candidates_for_widget,
        key=lambda x: abs(float(x.get("change_24h_pct") or 0.0))
        * (1.0 + min(3.0, float(x.get("quote_vol_24h") or 0.0) / 30_000_000.0)),
    )

    now_utc = datetime.datetime.now(datetime.timezone.utc)
    now_vn = now_utc.astimezone(datetime.timezone(datetime.timedelta(hours=7)))

    return {
        "timestamp_utc": now_utc.strftime("%Y-%m-%d %H:%M UTC"),
        "timestamp_vn": now_vn.strftime("%Y-%m-%d %H:%M VN"),
        "btc": btc,
        "top3": top3,
        "spotlight": spotlight,
    }


def build_comments_for_coin(
    coin: dict[str, Any], btc: dict[str, Any], slot_index: int = 0
) -> list[str]:
    """Generate 2 sharp, data-backed English comments for a hot coin (pure Python)."""
    tag = f"${coin['base']}"
    px = format_price(coin.get("price"))
    btc_px = format_price(btc.get("price"))
    btc_24h = format_pct(btc.get("change_24h_pct"), 1)
    pct_24h = coin.get("change_24h_pct")
    vol_24h = coin.get("quote_vol_24h")
    f8 = coin.get("funding_8h_eq_pct")
    oi = coin.get("open_interest_usd")

    has_funding = f8 is not None and oi is not None and abs(float(f8)) >= 0.05

    if coin.get("angle") == "funding_skew" and has_funding:
        side = "shorts" if float(f8) < 0 else "longs"
        opp = "squeeze" if float(f8) < 0 else "flush"
        spot_clause = (
            f" ({format_pct(pct_24h, 1)} on {format_compact_usd(vol_24h)} Binance Spot vol)"
            if vol_24h is not None and pct_24h is not None
            else ""
        )
        c1 = (
            f"Wild derivatives skew on {tag} right now — market perp funding is sitting at "
            f"{format_funding_8h(f8)} across {format_compact_usd(oi)} in perp OI{spot_clause}. "
            f"When {side} pay that much carry while $BTC sits calm near {btc_px}, even modest spot flow can trigger a fast {opp}."
        )
        c2 = (
            f"Watching {tag} around {px} purely for the funding reset. "
            f"With {format_funding_8h(f8)} and {format_compact_usd(oi)} OI, the crowded side needs immediate momentum to justify the carry — "
            f"otherwise positioning usually unwinds first. How are you reading {tag} into the next session?"
        )
        return [c1, c2]

    # Spot mover / high-volume coin (varied phrasing by slot_index so #1 and #2 never look templated)
    move_val = float(pct_24h or 0.0)
    vol_str = format_compact_usd(vol_24h)
    pct_str = format_pct(move_val, 1)
    variant = slot_index % 2

    if move_val >= 0:
        if variant == 0:
            c1 = (
                f"Strong relative strength on {tag} ({pct_str} in 24h) backed by {vol_str} in Binance Spot volume near {px}. "
                f"While $BTC is only {btc_24h} around {btc_px}, real eight-figure turnover like this shows active spot rotation rather than a thin-book wick."
            )
            if has_funding:
                c2 = (
                    f"Key detail on {tag} here: {pct_str} on {vol_str} spot turnover, while market perp funding reads "
                    f"{format_funding_8h(f8)} on {format_compact_usd(oi)} OI. "
                    f"If volume holds through the US session without funding overheating, bulls keep the structure; if turnover fades, late chases usually get trapped."
                )
            else:
                c2 = (
                    f"After a {pct_str} run to {px} on {vol_str} 24h volume, the real test for {tag} is whether buyers defend prior breakout levels "
                    f"once intraday liquidity cools. Watching volume follow-through over pure price candles here — are you tracking {tag} for continuation or a retest?"
                )
        else:
            c1 = (
                f"Liquidity is clearly concentrating in {tag} today — {vol_str} in 24h Binance Spot turnover with price up {pct_str} around {px}, "
                f"even as $BTC stays quiet near {btc_px} ({btc_24h}). Hard to ignore that level of relative volume."
            )
            if has_funding:
                c2 = (
                    f"Keeping an eye on how {tag} handles {px} with {vol_str} in spot volume and {format_funding_8h(f8)} perp funding "
                    f"({format_compact_usd(oi)} OI). Spot-led legs tend to hold much better than pure leverage squeezes — watching whether bids stay sticky."
                )
            else:
                c2 = (
                    f"With {vol_str} already traded on {tag} ({pct_str} 24h), intraday range compression around {px} matters more than chasing green candles. "
                    f"If spot demand stays steady into US hours, momentum stays alive; otherwise quick profit-taking usually shows up first."
                )
    else:
        if variant == 0:
            c1 = (
                f"Heavy two-way repricing on {tag} ({pct_str} over 24h) with {vol_str} in Binance Spot turnover near {px}, "
                f"diverging sharply from $BTC ({btc_24h} near {btc_px}). Worth watching whether bids start absorbing supply or volume keeps expanding on red candles."
            )
            if has_funding:
                c2 = (
                    f"{tag} is down {pct_str} around {px} while market perp funding sits at {format_funding_8h(f8)} "
                    f"on {format_compact_usd(oi)} OI. Heavy volume ({vol_str}) during a drawdown often marks either capitulation absorption or forced unwinds — "
                    f"curious if spot depth stabilizes here."
                )
            else:
                c2 = (
                    f"Tough session for {tag} at {pct_str} ({vol_str} 24h vol) while $BTC holds near {btc_px}. "
                    f"Big volume pullbacks usually need a clear base before momentum rotates back in — waiting to see if {px} holds as support."
                )
        else:
            c1 = (
                f"Noticeable outflow on {tag} today ({pct_str} near {px} on {vol_str} Binance Spot volume) while $BTC sits at {btc_px}. "
                f"Watching whether lower wicks start attracting real spot absorption or sellers stay in control."
            )
            c2 = (
                f"After sliding {pct_str} on {vol_str} turnover, {tag} is entering a prove-it zone around {px}. "
                f"Until volume cools and a higher low forms, catching falling momentum tends to be tricky — where are you watching for stabilization?"
            )
    return [c1, c2]


def build_manual_widget_post(spotlight: dict[str, Any], btc: dict[str, Any]) -> str:
    """Build 1 balanced two-sided English post for tonight's Manual Candle Chart Widget."""
    base = spotlight["base"]
    tag = f"${base}"
    px = format_price(spotlight.get("price"))
    pct_24h = float(spotlight.get("change_24h_pct") or 0.0)
    pct_str = format_pct(pct_24h, 1)
    vol_str = format_compact_usd(spotlight.get("quote_vol_24h"))
    btc_px = format_price(btc.get("price"))
    btc_24h = format_pct(btc.get("change_24h_pct"), 1)
    high_24h = format_price(spotlight.get("high_24h"))
    low_24h = format_price(spotlight.get("low_24h"))

    perp_line = ""
    if spotlight.get("open_interest_usd") and spotlight.get("funding_8h_eq_pct") is not None:
        perp_line = (
            f" Derivatives positioning shows {format_funding_8h(spotlight['funding_8h_eq_pct'])} "
            f"market perp funding across {format_compact_usd(spotlight['open_interest_usd'])} OI."
        )

    if pct_24h >= 0:
        hook = (
            f"{tag} stood out today with a {pct_str} move on {vol_str} in Binance Spot volume "
            f"(24h range {low_24h}–{high_24h}) while $BTC held steady near {btc_px} ({btc_24h})."
        )
        two_sided = (
            f"Two scenarios to watch on the {base}/USDT chart tonight:{perp_line}\n"
            f"- Continuation case: 24h spot volume stays elevated and buyers keep absorbing pullbacks above intraday mid-range while $BTC remains stable.\n"
            f"- Reversal risk: Turnover thins out after the initial expansion, leaving late momentum bids vulnerable to a sharp mean-reversion flush back toward {low_24h}."
        )
        question = (
            f"Does {tag} build a higher base above {px} into the US session, or fade back into the range if $BTC stays quiet? NFA."
        )
    else:
        hook = (
            f"{tag} saw heavy volatility today, sliding {pct_str} near {px} on {vol_str} in Binance Spot turnover "
            f"(24h range {low_24h}–{high_24h}) even as $BTC traded calmly around {btc_px} ({btc_24h})."
        )
        two_sided = (
            f"Two scenarios to watch on the {base}/USDT chart tonight:{perp_line}\n"
            f"- Relief bounce case: Selling volume exhausts near {low_24h} and spot bids defend the intraday floor while $BTC holds steady.\n"
            f"- Continuation downside risk: Failed bounces on weak liquidity open room for another leg lower if broader altcoin risk appetite cools."
        )
        question = (
            f"Is {tag} carving out a high-volume base near {px}, or still working through supply before stabilizing? NFA."
        )

    return f"{hook}\n\n{two_sided}\n\n{question}"


def assemble_copilot_message(brief: dict[str, Any]) -> str:
    """Assemble the complete 3-part Daily Manual Copilot briefing."""
    btc = brief["btc"]
    top3 = brief["top3"]
    spotlight = brief["spotlight"]

    lines: list[str] = [
        f"🚀 DAILY MANUAL COPILOT — {brief['timestamp_vn']} ({brief['timestamp_utc']})",
        (
            f"📊 Market Anchor: $BTC {format_price(btc['price'])} ({format_pct(btc['change_24h_pct'], 1)} 24h, "
            f"Spot Vol {format_compact_usd(btc['quote_vol_24h'])}, "
            f"Perp OI {format_compact_usd(btc.get('open_interest_usd'))})"
        ),
        "",
        "━━━━━━━━━━━━━━━━━━━━",
        "1️⃣ COMMENT HUNTER (Top 3 Coin Nóng — 6 Comment Dán Ngay)",
        "━━━━━━━━━━━━━━━━━━━━",
    ]

    for idx, coin in enumerate(top3, start=1):
        sym = coin["base"]
        px = format_price(coin.get("price"))
        stat_bits = []
        if coin.get("change_24h_pct") is not None:
            stat_bits.append(f"24h {format_pct(coin['change_24h_pct'], 1)}")
        if coin.get("quote_vol_24h") is not None:
            stat_bits.append(f"Vol {format_compact_usd(coin['quote_vol_24h'])}")
        if coin.get("funding_8h_eq_pct") is not None and coin.get("open_interest_usd") is not None:
            stat_bits.append(
                f"Funding {format_funding_8h(coin['funding_8h_eq_pct'])} | OI {format_compact_usd(coin['open_interest_usd'])}"
            )
        stats_line = " · ".join(stat_bits)

        live_posts = fetch_square_posts_for_symbol(sym, limit=2)
        hashtag_url = f"https://www.binance.com/en/square/hashtag/{sym}"
        search_url = f"https://www.binance.com/en/square/search?s=%24{sym}"

        lines.append(f"\n🔥 #{idx} ${sym} ({px}) — {stats_line}")
        if live_posts:
            for p_idx, post in enumerate(live_posts, start=1):
                lines.append(f"   Post #{p_idx}: {post['url']}")
        lines.append(f"   Hashtag: {hashtag_url}")
        lines.append(f"   Search:  {search_url}")

        comments = build_comments_for_coin(coin, btc, slot_index=idx - 1)
        lines.append(f"   💬 Comment A:\n{comments[0]}")
        lines.append(f"   💬 Comment B:\n{comments[1]}")

    widget_post = build_manual_widget_post(spotlight, btc)
    spot_sym = spotlight["base"]

    lines.extend(
        [
            "",
            "━━━━━━━━━━━━━━━━━━━━",
            f"2️⃣ BÀI VIẾT THỦ CÔNG GẮN WIDGET TỐI NAY (${spot_sym})",
            "━━━━━━━━━━━━━━━━━━━━",
            widget_post,
            "",
            f"👉 Thao tác: Mở app Binance -> Dán bài -> Gắn Candle Chart Widget cho {spot_sym}/USDT -> Đăng",
            "",
            "━━━━━━━━━━━━━━━━━━━━",
            "3️⃣ NHẮC KIỂM TRA CREATORPAD (CHIẾN DỊCH THƯỞNG USDC)",
            "━━━━━━━━━━━━━━━━━━━━",
            "Kiểm tra nhanh các chiến dịch CreatorPad đang mở thưởng USDC tối nay (1 phút):",
            "https://www.binance.com/en/square/hashtag/creatorpad",
        ]
    )

    return "\n".join(lines).strip() + "\n"


def split_telegram_chunks(text: str, max_len: int = TELEGRAM_CHUNK_LIMIT) -> list[str]:
    """Split text cleanly along paragraph/line boundaries so each chunk fits Telegram's 4096-char limit."""
    text = text.strip()
    if len(text) <= max_len:
        return [text]

    chunks: list[str] = []
    current = ""
    for para in text.split("\n\n"):
        candidate = f"{current}\n\n{para}" if current else para
        if len(candidate) <= max_len:
            current = candidate
            continue
        if current:
            chunks.append(current)
            current = ""
        if len(para) <= max_len:
            current = para
        else:
            # Split oversized paragraph by single lines
            for line in para.splitlines():
                line_cand = f"{current}\n{line}" if current else line
                if len(line_cand) <= max_len:
                    current = line_cand
                else:
                    if current:
                        chunks.append(current)
                    current = line[:max_len]
    if current:
        chunks.append(current)

    if len(chunks) > 1:
        total = len(chunks)
        chunks = [f"[{i}/{total}]\n{chunk}" for i, chunk in enumerate(chunks, start=1)]
    return chunks


def send_telegram_messages(text: str) -> None:
    """Send briefing privately to Telegram, auto-splitting if > 4000 characters."""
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
            f"[SUCCESS] Sent Telegram chunk {idx}/{len(chunks)} ({len(chunk)} chars)."
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Daily Manual Copilot (Private Telegram Briefing)")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Generate briefing and save locally to logs/daily_copilot_latest.md without sending Telegram.",
    )
    args = parser.parse_args()

    print("[INFO] Collecting live Spot & Perp market data for Daily Manual Copilot ...")
    brief = collect_market_briefing()
    message = assemble_copilot_message(brief)
    chunks = split_telegram_chunks(message)

    print(
        f"[INFO] Assembled Copilot package: {len(message)} chars across {len(chunks)} Telegram chunk(s). "
        f"Top 3: {', '.join(c['base'] for c in brief['top3'])} | Widget Spotlight: {brief['spotlight']['base']}"
    )

    if args.dry_run:
        logs_dir = os.path.join(REPO_ROOT, "logs")
        os.makedirs(logs_dir, exist_ok=True)
        out_path = os.path.join(logs_dir, "daily_copilot_latest.md")
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(message)
        print(f"[DRY-RUN SUCCESS] Saved private preview locally to {out_path} (gitignored).")
        return

    send_telegram_messages(message)
    print("[SUCCESS] Daily Manual Copilot delivered privately via Telegram.")


if __name__ == "__main__":
    main()
