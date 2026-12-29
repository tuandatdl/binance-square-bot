#!/usr/bin/env python3
"""Tier 4: Anomaly Radar — Intraday Volatility & Perp Funding Outlier Detector.

100% free pure-Python scanner (no paid LLM APIs):
  - Scans Binance Spot 24h + 1h klines (data-api.binance.vision) and Hyperliquid
    Perpetual Funding/OI (api.hyperliquid.xyz).
  - Filters out stablecoins, wrapped tokens, invalid cashtags, and Spot pairs
    with 24h quote volume < $15,000,000.
  - Triggers ONLY on real anomalies:
      * Spot 1h move: |1h_change_pct| >= 6.0% AND 24h_vol >= $15M; OR
      * Perp funding extreme: |funding_8h_eq_pct| >= 0.50% AND perp_oi >= $1M.
  - Anti-spam locks (data/anomaly_state.json + queue/published/):
      * Max 2 Anomaly posts per UTC day
      * Min 90 minutes spacing since the latest published post (any tier)
      * 24-hour cooldown per lead coin
  - Generates a 2400x1350px Minimal Swiss Card PNG (reusing generate_chart.py),
    builds a Discover-compliant English post, validates via compliance_check.py,
    publishes via square-post/scripts/post-image.mjs, archives to
    queue/published/anomaly_YYYY-MM-DD_HHMM_<symbol>.{md,png} (so it never
    interferes with Tier 3's 3/day cap for YYYY-MM-DD_*.md slots), updates
    data/anomaly_state.json, and notifies Telegram if configured.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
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
from generate_chart import (  # noqa: E402
    esc,
    format_compact_usd,
    format_funding_hero,
    format_pct,
    format_price,
    render_charts,
    strip_usdt,
    tone_class,
    wrap_html,
)

SPOT_KLINES_URL = "https://data-api.binance.vision/api/v3/klines"

# Thresholds
SPOT_MIN_24H_VOL_USD = 15_000_000.0
SPOT_1H_MOVE_THRESHOLD_PCT = 6.0
FUNDING_8H_THRESHOLD_PCT = 0.50
PERP_MIN_OI_USD = 1_000_000.0

# Anti-spam locks
MAX_DAILY_ANOMALIES = 2
MIN_SPACING_MINUTES = 90
COIN_COOLDOWN_HOURS = 24
DUPLICATE_CASHTAG_WINDOW_HOURS = 12

CASHTAG_BASE_RE = re.compile(r"^[A-Z]{2,10}$")
CASHTAG_IN_TEXT_RE = re.compile(r"(?<![A-Za-z0-9])\$[A-Z]{2,10}\b")
PUBLISHED_AT_RE = re.compile(r"^Published-At-UTC:\s*(\S+)\s*$", re.MULTILINE)
MAJOR_BASES = {"BTC", "ETH", "SOL", "BNB"}

EXCLUDED_STABLECOIN_BASES = {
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
}

EXCLUDED_WRAPPED_BASES = {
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

EXCLUDED_BASES = EXCLUDED_STABLECOIN_BASES | EXCLUDED_WRAPPED_BASES


def utc_now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def iso_utc(dt: datetime.datetime) -> str:
    return dt.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso_utc(raw: str | None) -> datetime.datetime | None:
    if not raw or not isinstance(raw, str):
        return None
    try:
        dt = datetime.datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc)
    except ValueError:
        return None


def is_valid_base(base: str) -> bool:
    return bool(CASHTAG_BASE_RE.fullmatch(base)) and base not in EXCLUDED_BASES


def format_trader_price(price: float | None) -> str:
    """Natural trader-style rounded price for post prose (e.g., $48.5K, $0.0244)."""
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


def format_trader_pct(pct: float, decimals: int = 1) -> str:
    sign = "+" if pct > 0 else ""
    return f"{sign}{pct:.{decimals}f}%"


def fetch_1h_kline(symbol: str, now_ms: int) -> dict[str, Any] | None:
    """Fetch last two 1h klines for a Binance Spot USDT symbol."""
    url = f"{SPOT_KLINES_URL}?symbol={urllib.parse.quote(symbol)}&interval=1h&limit=2"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            if getattr(resp, "status", resp.getcode()) != 200:
                return None
            klines = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None

    if not isinstance(klines, list) or not klines:
        return None

    def calc_pct(candle: list) -> tuple[float | None, float | None, int | None]:
        if not isinstance(candle, list) or len(candle) < 5:
            return None, None, None
        open_ms = int(candle[0])
        o = to_float(candle[1])
        c = to_float(candle[4])
        if o is None or c is None or o <= 0:
            return None, None, open_ms
        return round(((c - o) / o) * 100.0, 3), c, open_ms

    live_pct, live_close, open_ms = calc_pct(klines[-1])
    prev_pct, _, _ = calc_pct(klines[-2]) if len(klines) >= 2 else (None, None, None)
    if live_pct is None:
        return None

    candle_age_min = ((now_ms - open_ms) / 60_000.0) if open_ms else 60.0
    # Near the top of a new hour (<15m elapsed), also consider the just-closed 1h bar
    # so a 30m cron firing right at :00 does not miss an impulse bar that just closed.
    if candle_age_min < 15.0 and prev_pct is not None and abs(prev_pct) > abs(live_pct):
        selected_pct = prev_pct
        candle_window = "closed 1h"
    else:
        selected_pct = live_pct
        candle_window = "1h"

    return {
        "symbol": symbol,
        "change_1h_pct": selected_pct,
        "live_1h_pct": live_pct,
        "prev_1h_pct": prev_pct,
        "candle_window": candle_window,
        "close": live_close,
    }


def load_state(state_path: str, today_utc: str) -> dict[str, Any]:
    default_state = {
        "date_utc": today_utc,
        "daily_count": 0,
        "last_post_utc": None,
        "coin_cooldowns": {},
        "history": [],
    }
    if not os.path.isfile(state_path):
        return default_state
    try:
        with open(state_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            return default_state
    except (OSError, json.JSONDecodeError):
        return default_state

    if data.get("date_utc") != today_utc:
        data["date_utc"] = today_utc
        data["daily_count"] = 0
    data.setdefault("last_post_utc", None)
    data.setdefault("coin_cooldowns", {})
    data.setdefault("history", [])
    return data


def save_state(state_path: str, state: dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(state_path), exist_ok=True)
    with open(state_path, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


def get_file_publish_time(path: str) -> datetime.datetime | None:
    """Resolve post publication UTC timestamp from Published-At-UTC footer, git log, or mtime."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            content = fh.read()
        match = PUBLISHED_AT_RE.search(content)
        if match:
            parsed = parse_iso_utc(match.group(1))
            if parsed:
                return parsed
    except OSError:
        pass

    try:
        proc = subprocess.run(
            ["git", "log", "-1", "--format=%ct", "--", path],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0 and proc.stdout.strip().isdigit():
            return datetime.datetime.fromtimestamp(
                int(proc.stdout.strip()), tz=datetime.timezone.utc
            )
    except Exception:
        pass

    try:
        return datetime.datetime.fromtimestamp(
            os.path.getmtime(path), tz=datetime.timezone.utc
        )
    except OSError:
        return None


def scan_published_context(now: datetime.datetime) -> dict[str, Any]:
    """Read queue/published/ and queue/pending/ for latest timestamp, recent 12h cashtag sets,
    and recently led anomaly coins."""
    published_dir = os.path.join(REPO_ROOT, "queue", "published")
    pending_dir = os.path.join(REPO_ROOT, "queue", "pending")

    latest_pub_dt: datetime.datetime | None = None
    recent_12h_tag_sets: list[set[str]] = []
    recent_24h_anomaly_coins: set[str] = set()

    for qdir, is_published in ((published_dir, True), (pending_dir, False)):
        if not os.path.isdir(qdir):
            continue
        for entry in sorted(os.listdir(qdir)):
            if not entry.endswith(".md"):
                continue
            full_path = os.path.join(qdir, entry)
            if not os.path.isfile(full_path):
                continue
            pub_dt = get_file_publish_time(full_path)
            if is_published and pub_dt is not None:
                if latest_pub_dt is None or pub_dt > latest_pub_dt:
                    latest_pub_dt = pub_dt

            age_hours = (
                (now - pub_dt).total_seconds() / 3600.0 if pub_dt is not None else 999.0
            )
            if age_hours <= DUPLICATE_CASHTAG_WINDOW_HOURS:
                try:
                    with open(full_path, "r", encoding="utf-8") as fh:
                        tags = set(CASHTAG_IN_TEXT_RE.findall(fh.read()))
                    if tags:
                        recent_12h_tag_sets.append(tags)
                except OSError:
                    pass

            if is_published and entry.startswith("anomaly_") and age_hours <= COIN_COOLDOWN_HOURS:
                parts = entry[:-3].split("_")
                if len(parts) >= 4:
                    recent_24h_anomaly_coins.add(parts[-1].upper())

    return {
        "latest_published_utc": latest_pub_dt,
        "recent_12h_tag_sets": recent_12h_tag_sets,
        "recent_24h_anomaly_coins": recent_24h_anomaly_coins,
    }


def is_coin_in_cooldown(
    base: str,
    now: datetime.datetime,
    state: dict[str, Any],
    recent_24h_anomaly_coins: set[str],
) -> bool:
    if base in recent_24h_anomaly_coins:
        return True
    raw_ts = (state.get("coin_cooldowns") or {}).get(base)
    ts = parse_iso_utc(raw_ts)
    if ts is None:
        return False
    return (now - ts).total_seconds() < COIN_COOLDOWN_HOURS * 3600


def scan_market_anomalies(now: datetime.datetime) -> dict[str, Any]:
    """Fetch live Binance Spot 24h + 1h klines and Hyperliquid Perps, and score anomalies."""
    print(f"[INFO] Scanning Binance Spot 24h from {SPOT_24HR_URL} ...")
    spot_24hr = request_json(SPOT_24HR_URL)
    if not isinstance(spot_24hr, list):
        print("[ERROR] Unexpected Binance Spot 24h payload.", file=sys.stderr)
        sys.exit(1)

    print(f"[INFO] Scanning Perpetual Futures from {HYPERLIQUID_INFO_URL} ...")
    hl_payload = request_json(HYPERLIQUID_INFO_URL, payload={"type": "metaAndAssetCtxs"})
    hl_perps = parse_hyperliquid_perps(hl_payload)

    spot_map: dict[str, dict[str, Any]] = {}
    eligible_spot_symbols: list[str] = []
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
        if price is None or pct_24h is None or quote_vol is None:
            continue
        spot_map[base] = {
            "base": base,
            "symbol": symbol,
            "price": price,
            "change_24h_pct": pct_24h,
            "quote_vol_24h": round(quote_vol, 2),
        }
        if is_valid_base(base) and quote_vol >= SPOT_MIN_24H_VOL_USD:
            eligible_spot_symbols.append(symbol)

    if "BTC" not in spot_map:
        print("[ERROR] BTCUSDT missing from Binance Spot 24h response.", file=sys.stderr)
        sys.exit(1)

    btc_spot = spot_map["BTC"]
    btc_perp = hl_perps.get("BTC") or {}
    btc_context = {
        "symbol": "BTCUSDT",
        "price": btc_spot["price"],
        "change_24h_pct": btc_spot["change_24h_pct"],
        "quote_vol_24h": btc_spot["quote_vol_24h"],
        "funding_8h_eq_pct": btc_perp.get("fundingRate8hEquivPercent"),
        "open_interest_usd": btc_perp.get("openInterestUsd"),
    }

    print(
        f"[INFO] Fetching 1h klines for {len(eligible_spot_symbols)} Spot pairs "
        f"(>= ${SPOT_MIN_24H_VOL_USD / 1e6:.0f}M 24h vol) ..."
    )
    now_ms = int(now.timestamp() * 1000)
    kline_results: dict[str, dict[str, Any]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futures = {
            pool.submit(fetch_1h_kline, sym, now_ms): sym for sym in eligible_spot_symbols
        }
        for fut in concurrent.futures.as_completed(futures):
            res = fut.result()
            if res:
                kline_results[res["symbol"][:-4]] = res

    print(
        f"[INFO] Retrieved 1h klines for {len(kline_results)}/{len(eligible_spot_symbols)} pairs."
    )

    # Assemble unified candidate records (Spot 1h movers + Perp funding candidates)
    all_candidates: dict[str, dict[str, Any]] = {}

    for base, kinfo in kline_results.items():
        sp = spot_map[base]
        perp = hl_perps.get(base)
        change_1h = float(kinfo["change_1h_pct"])
        vol_24h = float(sp["quote_vol_24h"])
        funding_8h = (
            float(perp["fundingRate8hEquivPercent"])
            if perp and perp.get("fundingRate8hEquivPercent") is not None
            else None
        )
        funding_1h = (
            float(perp["lastFundingRatePercent"])
            if perp and perp.get("lastFundingRatePercent") is not None
            else None
        )
        oi_usd = (
            float(perp["openInterestUsd"])
            if perp and perp.get("openInterestUsd") is not None
            else None
        )

        spot_triggered = (
            abs(change_1h) >= SPOT_1H_MOVE_THRESHOLD_PCT
            and vol_24h >= SPOT_MIN_24H_VOL_USD
        )
        funding_triggered = (
            funding_8h is not None
            and oi_usd is not None
            and abs(funding_8h) >= FUNDING_8H_THRESHOLD_PCT
            and oi_usd >= PERP_MIN_OI_USD
        )

        spot_score = abs(change_1h) / SPOT_1H_MOVE_THRESHOLD_PCT
        funding_score = (
            abs(funding_8h) / FUNDING_8H_THRESHOLD_PCT
            if funding_8h is not None and oi_usd is not None and oi_usd >= PERP_MIN_OI_USD
            else 0.0
        )

        trigger_type = None
        if spot_triggered and funding_triggered:
            trigger_type = "spot_1h" if spot_score >= funding_score else "perp_funding"
        elif spot_triggered:
            trigger_type = "spot_1h"
        elif funding_triggered:
            trigger_type = "perp_funding"

        all_candidates[base] = {
            "base": base,
            "spot_symbol": sp["symbol"],
            "price": sp["price"],
            "change_1h_pct": change_1h,
            "candle_window": kinfo["candle_window"],
            "change_24h_pct": sp["change_24h_pct"],
            "quote_vol_24h": vol_24h,
            "funding_1h_pct": funding_1h,
            "funding_8h_eq_pct": funding_8h,
            "open_interest_usd": oi_usd,
            "perp_vol_24h": perp.get("quoteVolume") if perp else None,
            "spot_triggered": spot_triggered,
            "funding_triggered": funding_triggered,
            "triggered": bool(trigger_type),
            "trigger_type": trigger_type,
            "severity_score": max(spot_score, funding_score),
        }

    # Include eligible Hyperliquid Perp assets that meet OI threshold (even if Spot < $15M or not on Binance Spot)
    for asset, perp in hl_perps.items():
        if not is_valid_base(asset):
            continue
        oi_usd = perp.get("openInterestUsd")
        funding_8h = perp.get("fundingRate8hEquivPercent")
        funding_1h = perp.get("lastFundingRatePercent")
        if oi_usd is None or funding_8h is None:
            continue
        oi_usd = float(oi_usd)
        funding_8h = float(funding_8h)
        funding_triggered = (
            abs(funding_8h) >= FUNDING_8H_THRESHOLD_PCT and oi_usd >= PERP_MIN_OI_USD
        )
        if asset in all_candidates:
            continue
        sp = spot_map.get(asset)
        all_candidates[asset] = {
            "base": asset,
            "spot_symbol": sp["symbol"] if sp else None,
            "price": sp["price"] if sp else perp.get("markPrice"),
            "change_1h_pct": None,
            "candle_window": None,
            "change_24h_pct": sp["change_24h_pct"] if sp else None,
            "quote_vol_24h": sp["quote_vol_24h"] if sp else None,
            "funding_1h_pct": float(funding_1h) if funding_1h is not None else None,
            "funding_8h_eq_pct": funding_8h,
            "open_interest_usd": oi_usd,
            "perp_vol_24h": perp.get("quoteVolume"),
            "spot_triggered": False,
            "funding_triggered": funding_triggered,
            "triggered": funding_triggered,
            "trigger_type": "perp_funding" if funding_triggered else None,
            "severity_score": (
                abs(funding_8h) / FUNDING_8H_THRESHOLD_PCT
                if oi_usd >= PERP_MIN_OI_USD
                else 0.0
            ),
        }

    # Build sorted lists
    spot_1h_ranked = sorted(
        [
            c
            for c in all_candidates.values()
            if c["change_1h_pct"] is not None
            and (c["quote_vol_24h"] or 0.0) >= SPOT_MIN_24H_VOL_USD
            and c["base"] not in MAJOR_BASES
        ],
        key=lambda x: (abs(x["change_1h_pct"]), x["quote_vol_24h"] or 0.0),
        reverse=True,
    )

    funding_ranked = sorted(
        [
            c
            for c in all_candidates.values()
            if c["funding_8h_eq_pct"] is not None
            and (c["open_interest_usd"] or 0.0) >= PERP_MIN_OI_USD
            and c["base"] not in MAJOR_BASES
        ],
        key=lambda x: (abs(x["funding_8h_eq_pct"]), x["open_interest_usd"] or 0.0),
        reverse=True,
    )

    triggered_list = sorted(
        [c for c in all_candidates.values() if c["triggered"] and c["base"] != "BTC"],
        key=lambda x: (
            1 if x["base"] not in MAJOR_BASES else 0,
            x["severity_score"],
            x["quote_vol_24h"] or x["open_interest_usd"] or 0.0,
        ),
        reverse=True,
    )

    return {
        "timestamp_utc": iso_utc(now),
        "btc": btc_context,
        "all_candidates": all_candidates,
        "spot_1h_ranked": spot_1h_ranked,
        "funding_ranked": funding_ranked,
        "triggered": triggered_list,
    }


def choose_secondary_peer(
    lead: dict[str, Any],
    scan: dict[str, Any],
    recent_12h_tag_sets: list[set[str]],
) -> tuple[dict[str, Any], list[str]]:
    """Select a secondary peer (and return final 3 unique cashtags) that satisfies
    compliance_check.py: exact 3 unique $cashtags, >= 1 altcoin, no 12h set collision."""
    lead_base = lead["base"]
    lead_type = lead.get("trigger_type") or (
        "spot_1h" if lead.get("change_1h_pct") is not None else "perp_funding"
    )

    pool: list[dict[str, Any]] = []
    if lead_type == "perp_funding":
        pool.extend(scan["funding_ranked"])
        pool.extend(scan["spot_1h_ranked"])
    else:
        pool.extend(scan["spot_1h_ranked"])
        pool.extend(scan["funding_ranked"])

    # Deduplicate pool excluding lead and BTC
    seen = {lead_base, "BTC"}
    dedup_peers: list[dict[str, Any]] = []
    for item in pool:
        b = item["base"]
        if b not in seen:
            seen.add(b)
            dedup_peers.append(item)

    # Also allow ETH/SOL/BNB as fallback peers when lead is already an altcoin
    if lead_base not in MAJOR_BASES:
        for maj in ("ETH", "SOL", "BNB"):
            if maj not in seen and maj in scan["all_candidates"]:
                seen.add(maj)
                dedup_peers.append(scan["all_candidates"][maj])

    for peer in dedup_peers:
        if lead_base == "BTC":
            # Ensure we still get 2 altcoins if BTC itself triggered
            continue
        candidate_tags = {f"${lead_base}", "$BTC", f"${peer['base']}"}
        if len(candidate_tags) != 3:
            continue
        if not (candidate_tags - {"$BTC", "$ETH", "$SOL", "$BNB"}):
            continue
        if candidate_tags not in recent_12h_tag_sets:
            return peer, [f"${lead_base}", "$BTC", f"${peer['base']}"]

    # Fallback if all checked peers collided or lead was BTC
    if dedup_peers:
        peer = dedup_peers[0]
        return peer, [f"${lead_base}", "$BTC", f"${peer['base']}"]

    raise RuntimeError("Unable to select a valid secondary peer for 3-cashtag Discover post.")


def build_anomaly_chart_html(
    lead: dict[str, Any],
    scan: dict[str, Any],
    mode: str,
) -> str:
    """Build 2400x1350px Minimal Swiss Card HTML for ANOMALY RADAR."""
    timestamp_utc = scan["timestamp_utc"]
    btc = scan["btc"]
    lead_base = lead["base"]
    is_funding = mode == "perp_funding"

    if not is_funding:
        # Spot 1h Move Hero
        pct_1h = float(lead.get("change_1h_pct") or 0.0)
        tone = tone_class(pct_1h)
        dir_label = "1h Surge" if pct_1h >= 0 else "1h Flush"
        hero_val = format_pct(pct_1h, 2)
        size_cls = " size-md" if len(hero_val) >= 8 else ""
        stat3_label = "Perp OI" if lead.get("open_interest_usd") else "24h Change"
        stat3_val = (
            format_compact_usd(lead.get("open_interest_usd"))
            if lead.get("open_interest_usd")
            else format_pct(lead.get("change_24h_pct"), 2)
        )
        stat3_cls = (
            ""
            if lead.get("open_interest_usd")
            else f" {tone_class(lead.get('change_24h_pct'))}"
        )
        hero_html = f"""
        <section class="card card-hero">
          <div>
            <div class="kicker"><span class="kicker-mark"></span><span>Anomaly Radar · 1h Spot Move</span></div>
            <div class="hero-asset-row">
              <div class="hero-symbol">{esc(lead_base)}<span class="hero-symbol-sub">/ USDT</span></div>
              <span class="pill {tone} dir-pill">{esc(dir_label)}</span>
            </div>
            <div class="hero-value-block">
              <div class="hero-metric num {tone}{size_cls}">{esc(hero_val)}</div>
              <div class="hero-caption">1h Candle Move · Binance Spot (&ge;$15M 24h Vol)</div>
            </div>
          </div>
          <div class="hero-stats cols-3">
            <div>
              <div class="stat-label">Spot Price</div>
              <div class="stat-val compact num">{esc(format_price(lead.get("price")))}</div>
            </div>
            <div>
              <div class="stat-label">24h Spot Vol</div>
              <div class="stat-val compact num">{esc(format_compact_usd(lead.get("quote_vol_24h")))}</div>
            </div>
            <div>
              <div class="stat-label">{esc(stat3_label)}</div>
              <div class="stat-val compact num{stat3_cls}">{esc(stat3_val)}</div>
            </div>
          </div>
        </section>
        """
    else:
        # Perp Funding Extreme Hero
        rate_8h = float(lead.get("funding_8h_eq_pct") or 0.0)
        rate_1h = float(lead.get("funding_1h_pct") or 0.0)
        tone = tone_class(rate_8h)
        dir_label = (
            "Shorts Pay Longs"
            if rate_8h < 0
            else ("Longs Pay Shorts" if rate_8h > 0 else "Neutral")
        )
        hero_val = format_funding_hero(rate_8h)
        size_cls = " size-md" if len(hero_val) >= 8 else ""
        stat3_label = "24h Spot Vol" if lead.get("quote_vol_24h") else "Mark Price"
        stat3_val = (
            format_compact_usd(lead.get("quote_vol_24h"))
            if lead.get("quote_vol_24h")
            else format_price(lead.get("price"))
        )
        hero_html = f"""
        <section class="card card-hero">
          <div>
            <div class="kicker"><span class="kicker-mark"></span><span>Anomaly Radar · Perp Funding Skew</span></div>
            <div class="hero-asset-row">
              <div class="hero-symbol">{esc(lead_base)}<span class="hero-symbol-sub" style="margin-left:1px;">-PERP</span></div>
              <span class="pill {tone} dir-pill">{esc(dir_label)}</span>
            </div>
            <div class="hero-value-block">
              <div class="hero-metric num {tone}{size_cls}">{esc(hero_val)}</div>
              <div class="hero-caption">8h-Equivalent Market Perp Funding (OI &ge;$1M)</div>
            </div>
          </div>
          <div class="hero-stats cols-3">
            <div>
              <div class="stat-label">1h Rate</div>
              <div class="stat-val compact num {tone}">{esc(format_pct(rate_1h, 3))}</div>
            </div>
            <div>
              <div class="stat-label">Perp OI</div>
              <div class="stat-val compact num">{esc(format_compact_usd(lead.get("open_interest_usd")))}</div>
            </div>
            <div>
              <div class="stat-label">{esc(stat3_label)}</div>
              <div class="stat-val compact num">{esc(stat3_val)}</div>
            </div>
          </div>
        </section>
        """

    # Bottom-Left: BTC Benchmark Anchor
    btc_pct = float(btc.get("change_24h_pct") or 0.0)
    btc_tone = tone_class(btc_pct)
    btc_html = f"""
    <section class="card card-anchor">
      <div class="anchor-top">
        <div class="kicker"><span class="kicker-mark"></span><span>BTC Benchmark Reference</span></div>
        <span class="pill {btc_tone} num">{esc(format_pct(btc_pct, 2))}</span>
      </div>
      <div class="anchor-main">
        <div class="anchor-price num">{esc(format_price(btc.get("price")))}</div>
        <div class="card-head-meta">BTC / USDT</div>
      </div>
      <div class="anchor-meta num">
        <span>24h Vol <strong>{esc(format_compact_usd(btc.get("quote_vol_24h")))}</strong></span>
        <span>Perp OI <strong>{esc(format_compact_usd(btc.get("open_interest_usd")))}</strong></span>
      </div>
    </section>
    """

    # Right Table: Top 5 Radar Context Rows (ensure lead is row #1)
    peer_source = scan["funding_ranked"] if is_funding else scan["spot_1h_ranked"]
    table_items = [lead] + [c for c in peer_source if c["base"] != lead_base][:4]

    rows_html: list[str] = []
    if not is_funding:
        max_abs = max([abs(float(i.get("change_1h_pct") or 0.0)) for i in table_items] + [1.0])
        for idx, item in enumerate(table_items):
            asset = item["base"]
            px = format_price(item.get("price"))
            pct_1h = float(item.get("change_1h_pct") or 0.0)
            vol_str = format_compact_usd(item.get("quote_vol_24h"))
            t = tone_class(pct_1h)
            bar_pct = max(8.0, min(100.0, (abs(pct_1h) / max_abs) * 100.0))
            rank_badge = (
                '<span class="rank-top num">01</span>'
                if idx == 0
                else f'<span class="rank num">{idx + 1:02d}</span>'
            )
            top_cls = " is-top" if idx == 0 else ""
            rows_html.append(
                f"""
                <div class="t-row radar-spot-cols{top_cls}">
                  <div>{rank_badge}</div>
                  <div class="asset-cell">
                    <span class="asset-name">{esc(asset)}</span>
                    <span class="asset-price num">{esc(px)}</span>
                  </div>
                  <div class="bar-wrap">
                    <div class="bar-fill {t}" style="width: {bar_pct:.1f}%;"></div>
                  </div>
                  <div class="vol-cell num right">{esc(vol_str)}</div>
                  <div class="pct-cell num right {t}">{esc(format_pct(pct_1h, 2))}</div>
                </div>
                """
            )
        extra_css = """
        .radar-spot-cols {
          grid-template-columns: 42px 136px 1fr 94px 104px;
          gap: 12px;
        }
        """
        table_title = "Intraday 1h Spot Movers"
        table_meta = "24h Vol ≥ $15M · Trigger: |1h| ≥ 6.0%"
        table_header = """
          <div>#</div>
          <div>Pair / Spot</div>
          <div>1h Impulse</div>
          <div class="right">24h Vol</div>
          <div class="right">1h %</div>
        """
        ref_footer = (
            '<div class="ref-strip">'
            '<span>Filter: Spot Vol &ge; $15M &middot; Excl. Stables &amp; Wrapped</span>'
            '<span class="num">Threshold <strong>|1h| &ge; 6.0%</strong></span>'
            "</div>"
        )
        title = "Anomaly Radar · 1h Volatility Alert"
        subtitle = f"${lead_base} Intraday Spot Outlier vs BTC Benchmark & Active Peers"
    else:
        max_abs = max(
            [abs(float(i.get("funding_8h_eq_pct") or 0.0)) for i in table_items] + [0.10]
        )
        for idx, item in enumerate(table_items):
            asset = item["base"]
            px = format_price(item.get("price"))
            rate_8h = float(item.get("funding_8h_eq_pct") or 0.0)
            rate_1h = float(item.get("funding_1h_pct") or 0.0)
            oi_str = format_compact_usd(item.get("open_interest_usd"))
            t = tone_class(rate_8h)
            half_width = max(4.0, min(49.0, (abs(rate_8h) / max_abs) * 49.0))
            rank_badge = (
                '<span class="rank-top num">01</span>'
                if idx == 0
                else f'<span class="rank num">{idx + 1:02d}</span>'
            )
            top_cls = " is-top" if idx == 0 else ""
            rows_html.append(
                f"""
                <div class="t-row radar-fund-cols{top_cls}">
                  <div>{rank_badge}</div>
                  <div class="asset-cell">
                    <span class="asset-name">{esc(asset)}</span>
                    <span class="asset-price num">{esc(px)}</span>
                  </div>
                  <div class="div-track">
                    <div class="div-zero"></div>
                    <div class="div-fill {t}" style="width: {half_width:.1f}%;"></div>
                  </div>
                  <div class="right">
                    <div class="pct-cell num {t}">{esc(format_funding_hero(rate_8h))}</div>
                    <div class="asset-price num">{esc(format_pct(rate_1h, 3))}/1h</div>
                  </div>
                  <div class="vol-cell num right">{esc(oi_str)}</div>
                </div>
                """
            )
        extra_css = """
        .radar-fund-cols {
          grid-template-columns: 40px 130px 1fr 112px 92px;
          gap: 12px;
        }
        """
        table_title = "Perp Funding Outliers"
        table_meta = "Perp OI ≥ $1M · Trigger: |8h-eq| ≥ 0.50%"
        table_header = """
          <div>#</div>
          <div>Pair / Mark</div>
          <div class="center">Skew (0% Center)</div>
          <div class="right">8h-eq / 1h</div>
          <div class="right">Perp OI</div>
        """
        ref_footer = (
            '<div class="ref-strip">'
            '<span>Negative: Shorts pay Longs &middot; Positive: Longs pay Shorts</span>'
            '<span class="num">Threshold <strong>|8h-eq| &ge; 0.50%</strong></span>'
            "</div>"
        )
        title = "Anomaly Radar · Perp Funding Alert"
        subtitle = f"${lead_base} Perpetual Funding Extreme vs BTC Benchmark & Active Peers"

    body_html = f"""
    <div class="grid-main">
      <div class="col-stack">
        {hero_html}
        {btc_html}
      </div>
      <section class="card card-table">
        <div class="card-head">
          <div class="card-head-title">{esc(table_title)}</div>
          <div class="card-head-meta">{esc(table_meta)}</div>
        </div>
        <div class="table-cols {'radar-fund-cols' if is_funding else 'radar-spot-cols'}">
          {table_header}
        </div>
        <div class="table-body">
          {"".join(rows_html)}
        </div>
        {ref_footer}
      </section>
    </div>
    """

    return wrap_html(
        title=title,
        subtitle=subtitle,
        timestamp_utc=timestamp_utc,
        session_tag="ANOMALY RADAR",
        body_html=body_html,
        extra_css=extra_css,
    )


def build_discover_post(
    lead: dict[str, Any],
    peer: dict[str, Any],
    scan: dict[str, Any],
    mode: str,
) -> str:
    """Build a crisp, Discover-compliant English post (pure Python, zero LLM).

    Rules enforced:
      - Lead $cashtag within first 8 words
      - Exactly 3 unique $cashtags ($LEAD, $BTC, $PEER), >= 1 altcoin
      - 450-850 chars (well within 250-1800)
      - Max 1 'Binance Spot', max 1 'market perp funding', zero competitor names
      - Objective market flow insight + short A/B question + NFA
      - Template rotation based on symbol+date hash to avoid repetitive openings
    """
    lead_tag = f"${lead['base']}"
    peer_tag = f"${peer['base']}"
    btc = scan["btc"]
    btc_px = format_trader_price(btc["price"])
    btc_24h = format_trader_pct(float(btc["change_24h_pct"]), 1)
    btc_oi = format_compact_usd(btc.get("open_interest_usd"))

    seed_str = f"{scan['timestamp_utc'][:13]}:{lead['base']}:{mode}"
    variant = int(hashlib.sha256(seed_str.encode("utf-8")).hexdigest(), 16) % 3

    if mode == "spot_1h":
        pct_1h = float(lead.get("change_1h_pct") or 0.0)
        pct_1h_str = format_trader_pct(pct_1h, 1)
        lead_px = format_trader_price(lead.get("price"))
        lead_vol = format_compact_usd(lead.get("quote_vol_24h"))
        lead_24h = format_trader_pct(float(lead.get("change_24h_pct") or 0.0), 1)
        is_up = pct_1h >= 0

        peer_1h = peer.get("change_1h_pct")
        peer_vol = format_compact_usd(peer.get("quote_vol_24h"))
        if peer_1h is not None:
            peer_clause = (
                f"{peer_tag} is also active at {format_trader_pct(float(peer_1h), 1)} "
                f"over the past hour on {peer_vol} in 24h turnover"
            )
        else:
            peer_clause = (
                f"{peer_tag} sits near {format_trader_price(peer.get('price'))} "
                f"with {format_compact_usd(peer.get('open_interest_usd'))} in perp OI"
            )

        if is_up:
            hooks = [
                f"{lead_tag} just swung {pct_1h_str} in a single hour while $BTC stays steady near {btc_px} ({btc_24h} over 24h).",
                f"Hourly momentum just spiked on {lead_tag} ({pct_1h_str} in 1h) even as $BTC trades quietly around {btc_px}.",
                f"While $BTC holds a tight lane near {btc_px}, {lead_tag} broke away with a {pct_1h_str} hourly surge.",
            ]
            mechanism = (
                "Concentrated hourly breakouts backed by eight-figure spot volume typically reflect "
                "fast rotational liquidity chasing high-beta order books rather than broad major-pair expansion."
            )
            questions = [
                f"Does {lead_tag} keep absorbing bids above {lead_px}, or cool off if $BTC stays flat and attention shifts to {peer_tag}? NFA.",
                f"Follow-through spot demand on {lead_tag}, or a short-lived intraday spike while $BTC ranges near {btc_px}? NFA.",
                f"Are you watching {lead_tag} for continuation or expecting mean reversion back toward {peer_tag} and $BTC pace? NFA.",
            ]
        else:
            hooks = [
                f"{lead_tag} dropped {pct_1h_str} in the past hour while $BTC remains comparatively steady near {btc_px}.",
                f"Sharp hourly selling hit {lead_tag} ({pct_1h_str} in 1h) even as $BTC holds around {btc_px} ({btc_24h} 24h).",
                f"A {pct_1h_str} hourly flush just hit {lead_tag}, diverging sharply from $BTC near {btc_px}.",
            ]
            mechanism = (
                "Abrupt single-hour drawdowns on heavy turnover often point to rapid profit-taking or "
                "thinning bid depth in higher-beta names while benchmark majors remain anchored."
            )
            questions = [
                f"Will dip liquidity stabilize {lead_tag} around {lead_px}, or does volatility spill into {peer_tag} while $BTC holds {btc_px}? NFA.",
                f"Healthy leverage reset on {lead_tag}, or deeper distribution ahead while $BTC sits near {btc_px}? NFA.",
                f"Is {lead_tag} finding intraday footing here, or staying under pressure relative to {peer_tag} and $BTC? NFA.",
            ]

        extra_perp = ""
        if lead.get("open_interest_usd") and lead.get("funding_8h_eq_pct") is not None:
            extra_perp = (
                f" Meanwhile, market perp funding on {lead_tag} reads "
                f"{format_funding_hero(lead['funding_8h_eq_pct'])}/8h-eq on "
                f"{format_compact_usd(lead['open_interest_usd'])} in perp OI."
            )

        body = (
            f"Binance Spot turnover on {lead_tag} reached {lead_vol} around {lead_px} "
            f"({lead_24h} over 24h), while {peer_clause}.{extra_perp}"
        )
        return f"{hooks[variant]}\n\n{body}\n\n{mechanism}\n\n{questions[variant]}"

    # Perp Funding Mode
    rate_8h = float(lead.get("funding_8h_eq_pct") or 0.0)
    rate_1h = float(lead.get("funding_1h_pct") or 0.0)
    rate_8h_str = f"{format_funding_hero(rate_8h)}/8h-eq"
    rate_1h_str = f"{format_pct(rate_1h, 3)}/1h"
    lead_oi = format_compact_usd(lead.get("open_interest_usd"))
    lead_px = format_trader_price(lead.get("price"))
    btc_f8 = btc.get("funding_8h_eq_pct")
    btc_f8_str = (
        f"{format_pct(float(btc_f8), 3)}/8h-eq" if btc_f8 is not None else "near flat"
    )
    is_neg = rate_8h < 0

    peer_f8 = peer.get("funding_8h_eq_pct")
    peer_oi = format_compact_usd(peer.get("open_interest_usd"))
    if peer_f8 is not None and peer.get("open_interest_usd"):
        same_sign = (float(peer_f8) < 0 and is_neg) or (float(peer_f8) > 0 and not is_neg)
        verb = "also leans" if same_sign else "contrasts at"
        peer_detail = (
            f"{peer_tag} {verb} {format_funding_hero(peer_f8)}/8h-eq across {peer_oi} in perp OI"
        )
    else:
        peer_detail = (
            f"{peer_tag} trades around {format_trader_price(peer.get('price'))} "
            f"on {format_compact_usd(peer.get('quote_vol_24h'))} in 24h turnover"
        )

    if is_neg:
        hooks = [
            f"{lead_tag} shorts are paying a steep {rate_8h_str} in market perp funding while $BTC holds calm near {btc_px}.",
            f"Short positioning on {lead_tag} just stretched to {rate_8h_str} in market perp funding as $BTC trades steady at {btc_px}.",
            f"Deep negative market perp funding ({rate_8h_str}) just flared on {lead_tag} while $BTC sits balanced around {btc_px}.",
        ]
        mechanism = (
            "Elevated negative carry alongside active open interest signals crowded downside positioning "
            "in thinner altcoin contracts, where modest spot demand can trigger sharp basis repricing."
        )
        questions = [
            f"Crowded short unwind setup on {lead_tag}, or does heavy carry pay off if $BTC softens and drags {peer_tag}? NFA.",
            f"Do {lead_tag} shorts get squeezed by funding carry, or hold firm while $BTC ranges near {btc_px}? NFA.",
            f"Watching {lead_tag} and {peer_tag} for a funding reset, or expecting spot weakness to validate shorts? NFA.",
        ]
    else:
        hooks = [
            f"{lead_tag} longs are paying an elevated {rate_8h_str} in market perp funding while $BTC holds calm near {btc_px}.",
            f"Long leverage on {lead_tag} just pushed market perp funding to {rate_8h_str} as $BTC stays anchored at {btc_px}.",
            f"Heavy positive market perp funding ({rate_8h_str}) just appeared on {lead_tag} while $BTC trades steadily near {btc_px}.",
        ]
        mechanism = (
            "Paying steep positive carry while majors remain balanced points to aggressive leveraged "
            "long chasing in smaller-cap perps, leaving positioning sensitive if spot momentum cools."
        )
        questions = [
            f"Does spot demand sustain {lead_tag} above {lead_px}, or do crowded longs unwind while $BTC and {peer_tag} stay measured? NFA.",
            f"Real breakout conviction on {lead_tag}, or overheated perp leverage ready to cool near {btc_px} $BTC? NFA.",
            f"Can {lead_tag} keep paying {rate_8h_str}, or does funding normalize before {peer_tag} catches a bid? NFA.",
        ]

    spot_note = ""
    if lead.get("quote_vol_24h"):
        spot_note = f" ({format_compact_usd(lead['quote_vol_24h'])} in Binance Spot 24h vol)"

    body = (
        f"Bitcoin funding sits at {btc_f8_str} across {btc_oi} in perp OI ({btc_24h} 24h). "
        f"On the altcoin side, {lead_tag} prints {rate_1h_str} around {lead_px} on {lead_oi} OI{spot_note}, "
        f"while {peer_detail}."
    )
    return f"{hooks[variant]}\n\n{body}\n\n{mechanism}\n\n{questions[variant]}"


def run_compliance_check(draft_md_path: str) -> tuple[bool, str]:
    proc = subprocess.run(
        [sys.executable, os.path.join(SCRIPTS_DIR, "compliance_check.py"), draft_md_path],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    output = (proc.stdout or "") + (proc.stderr or "")
    return proc.returncode == 0, output.strip()


def publish_to_square(text: str, image_path: str) -> tuple[str, str]:
    """Publish image post using existing square-post/scripts/post-image.mjs."""
    if not os.environ.get("BINANCE_SQUARE_OPENAPI_KEY"):
        raise RuntimeError("Missing environment variable BINANCE_SQUARE_OPENAPI_KEY.")

    script_path = os.path.join(
        REPO_ROOT, ".agents", "skills", "square-post", "scripts", "post-image.mjs"
    )
    proc = subprocess.run(
        ["node", script_path, "--text", text, "--images", image_path],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=90,
    )
    combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    if proc.returncode != 0:
        raise RuntimeError(f"post-image.mjs failed (exit {proc.returncode}): {combined}")

    post_id = "unavailable"
    post_url = "unavailable"
    for line in combined.splitlines():
        if line.startswith("ID: "):
            post_id = line[4:].strip()
        elif line.startswith("Link: "):
            post_url = line[6:].strip()
    return post_id, post_url


def send_telegram_alert(message: str) -> bool:
    """Send a concise alert via Telegram Bot API if secrets are present."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("[INFO] Telegram secrets not set; skipping Telegram alert.")
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = json.dumps(
        {
            "chat_id": chat_id,
            "text": message[:3900],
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
            if status == 200:
                print("[INFO] Telegram alert sent.")
                return True
            print(f"[WARN] Telegram alert returned HTTP {status}.", file=sys.stderr)
            return False
    except Exception as exc:
        # Never leak bot token in exception strings
        safe_err = str(exc).replace(token, "***")
        print(f"[WARN] Telegram alert failed (non-fatal): {safe_err}", file=sys.stderr)
        return False


def main() -> None:
    parser = argparse.ArgumentParser(description="Tier 4: Binance Square Anomaly Radar")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run scan, chart render, and compliance check without publishing or mutating state.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Only valid with --dry-run: bypass cooldown/threshold locks using current top mover.",
    )
    args = parser.parse_args()

    if args.force and not args.dry_run:
        print("[ERROR] --force can only be used together with --dry-run.", file=sys.stderr)
        sys.exit(1)

    now = utc_now()
    today_utc = now.strftime("%Y-%m-%d")
    state_path = os.path.join(REPO_ROOT, "data", "anomaly_state.json")
    state = load_state(state_path, today_utc)
    pub_ctx = scan_published_context(now)

    # 1. Check daily cap (max 2/day UTC)
    daily_count = int(state.get("daily_count") or 0)
    if daily_count >= MAX_DAILY_ANOMALIES and not args.force:
        print(
            f"[SKIP] Daily anomaly cap reached ({daily_count}/{MAX_DAILY_ANOMALIES} for {today_utc} UTC)."
        )
        sys.exit(0)

    # 2. Check 90-minute spacing across anomaly_state.json and queue/published/
    latest_times = [
        dt
        for dt in (
            parse_iso_utc(state.get("last_post_utc")),
            pub_ctx["latest_published_utc"],
        )
        if dt is not None
    ]
    latest_post_dt = max(latest_times) if latest_times else None
    if latest_post_dt is not None:
        elapsed_min = (now - latest_post_dt).total_seconds() / 60.0
        if elapsed_min < MIN_SPACING_MINUTES:
            msg = (
                f"Minimum post spacing lock active: {elapsed_min:.1f}m elapsed since latest post "
                f"({iso_utc(latest_post_dt)}), requires >= {MIN_SPACING_MINUTES}m."
            )
            if not args.force:
                print(f"[SKIP] {msg}")
                sys.exit(0)
            print(f"[DRY-RUN --force] Bypassing spacing lock: {msg}")

    # 3. Scan live markets
    scan = scan_market_anomalies(now)
    triggered = scan["triggered"]

    eligible_triggered = [
        c
        for c in triggered
        if not is_coin_in_cooldown(
            c["base"], now, state, pub_ctx["recent_24h_anomaly_coins"]
        )
    ]

    lead: dict[str, Any] | None = None
    mode: str = "spot_1h"

    if eligible_triggered:
        lead = eligible_triggered[0]
        mode = lead["trigger_type"] or "spot_1h"
        print(
            f"[MATCH] Triggered anomaly: {lead['base']} (mode={mode}, "
            f"1h={lead.get('change_1h_pct')}, 8h_funding={lead.get('funding_8h_eq_pct')}, "
            f"vol24h={lead.get('quote_vol_24h')}, oi={lead.get('open_interest_usd')})"
        )
    else:
        if triggered:
            cooled = ", ".join(c["base"] for c in triggered[:5])
            print(f"[INFO] Triggered coins currently in 24h cooldown: {cooled}")
        else:
            print(
                "[INFO] No market pair met Anomaly Radar thresholds "
                f"(|1h| >= {SPOT_1H_MOVE_THRESHOLD_PCT}% & vol >= $15M, "
                f"or |8h-eq funding| >= {FUNDING_8H_THRESHOLD_PCT}% & OI >= $1M)."
            )

        if not args.force:
            print("[SKIP] Exiting cleanly without publishing.")
            sys.exit(0)

        # --dry-run --force fallback: pick top current mover/funding leader to test full pipeline
        if scan["spot_1h_ranked"]:
            lead = scan["spot_1h_ranked"][0]
            mode = "spot_1h"
        elif scan["funding_ranked"]:
            lead = scan["funding_ranked"][0]
            mode = "perp_funding"
        else:
            print("[ERROR] No market candidates available even in --force mode.", file=sys.stderr)
            sys.exit(1)
        print(
            f"[DRY-RUN --force] Selected top live candidate for pipeline verification: "
            f"{lead['base']} (mode={mode})"
        )

    # 4. Select secondary peer & generate Discover post + Minimal Swiss Card HTML
    peer, cashtags = choose_secondary_peer(lead, scan, pub_ctx["recent_12h_tag_sets"])
    post_text = build_discover_post(lead, peer, scan, mode)
    chart_html = build_anomaly_chart_html(lead, scan, mode)

    # 5. Render 2400x1350px PNG & run compliance_check.py
    if args.dry_run:
        logs_dir = os.path.join(REPO_ROOT, "logs")
        os.makedirs(logs_dir, exist_ok=True)
        draft_md_path = os.path.join(logs_dir, "anomaly_dry_run.md")
        chart_png_path = os.path.join(logs_dir, "anomaly_dry_run.png")
    else:
        tmp_dir = tempfile.mkdtemp(prefix="anomaly_radar_")
        draft_md_path = os.path.join(tmp_dir, "draft.md")
        chart_png_path = os.path.join(tmp_dir, "chart.png")

    try:
        with open(draft_md_path, "w", encoding="utf-8") as fh:
            fh.write(post_text.strip() + "\n")

        render_charts([("anomaly_radar", chart_png_path, chart_html)])

        passed, compliance_output = run_compliance_check(draft_md_path)
        print(compliance_output)
        if not passed:
            print(
                "[ABORT] Compliance check failed — stopping safely without publishing.",
                file=sys.stderr,
            )
            sys.exit(1 if args.dry_run else 0)

        if args.dry_run:
            print("\n=== DRY-RUN ANOMALY RADAR PREVIEW ===")
            print(f"Lead: {lead['base']} | Peer: {peer['base']} | Mode: {mode}")
            print(f"Cashtags: {', '.join(cashtags)}")
            print(f"Draft saved: {draft_md_path}")
            print(f"Chart saved: {chart_png_path}")
            print("--- POST TEXT ---")
            print(post_text)
            print("-----------------")
            print("[DRY-RUN COMPLETE] Skipped Binance Square publish, Telegram, and state update.")
            sys.exit(0)

        # 6. Publish to Binance Square
        post_id, post_url = publish_to_square(post_text, chart_png_path)
        pub_utc = iso_utc(utc_now())
        print(f"[SUCCESS] Published Anomaly Radar post -> ID: {post_id} | Link: {post_url}")

        # 7. Archive to queue/published/anomaly_YYYY-MM-DD_HHMM_<symbol>.{md,png}
        # Note: 'anomaly_' prefix intentionally preserves Tier 3's YYYY-MM-DD_*.md 3/day cap!
        vn_tz = datetime.timezone(datetime.timedelta(hours=7))
        now_vn = now.astimezone(vn_tz)
        slug = f"anomaly_{now_vn.strftime('%Y-%m-%d_%H%M')}_{lead['base'].lower()}"
        published_dir = os.path.join(REPO_ROOT, "queue", "published")
        os.makedirs(published_dir, exist_ok=True)
        dest_md = os.path.join(published_dir, f"{slug}.md")
        dest_png = os.path.join(published_dir, f"{slug}.png")

        archive_md = (
            f"{post_text.strip()}\n\n"
            f"---\n"
            f"Published-At-UTC: {pub_utc}\n"
            f"Post-ID: {post_id}\n"
            f"Post-URL: {post_url}\n"
            f"Tier: Anomaly-Radar ({mode})\n"
        )
        with open(dest_md, "w", encoding="utf-8") as fh:
            fh.write(archive_md)
        shutil.copy2(chart_png_path, dest_png)
        print(f"[SUCCESS] Archived to {os.path.relpath(dest_md, REPO_ROOT)}")

        # 8. Update data/anomaly_state.json
        state["date_utc"] = today_utc
        state["daily_count"] = daily_count + 1
        state["last_post_utc"] = pub_utc
        cooldowns = state.get("coin_cooldowns") or {}
        cooldowns[lead["base"]] = pub_utc
        # Prune expired cooldown entries (>48h)
        pruned_cooldowns = {}
        for k, v in cooldowns.items():
            ts = parse_iso_utc(v)
            if ts and (now - ts).total_seconds() < 48 * 3600:
                pruned_cooldowns[k] = v
        state["coin_cooldowns"] = pruned_cooldowns

        history = state.get("history") or []
        history.append(
            {
                "published_at_utc": pub_utc,
                "coin": lead["base"],
                "mode": mode,
                "cashtags": cashtags,
                "post_id": post_id,
                "post_url": post_url,
                "archive_file": os.path.relpath(dest_md, REPO_ROOT),
            }
        )
        state["history"] = history[-30:]
        save_state(state_path, state)
        print(f"[SUCCESS] Updated {os.path.relpath(state_path, REPO_ROOT)}")

        # 9. Notify Telegram (if configured)
        metric_summary = (
            f"1h: {format_pct(lead.get('change_1h_pct'), 2)} | 24h Vol: {format_compact_usd(lead.get('quote_vol_24h'))}"
            if mode == "spot_1h"
            else f"Funding 8h-eq: {format_funding_hero(lead.get('funding_8h_eq_pct'))} | OI: {format_compact_usd(lead.get('open_interest_usd'))}"
        )
        tg_msg = (
            f"🚨 Anomaly Radar Published ({state['daily_count']}/{MAX_DAILY_ANOMALIES} UTC)\n"
            f"Coin: ${lead['base']} ({mode})\n"
            f"Signal: {metric_summary}\n"
            f"Link: {post_url}"
        )
        send_telegram_alert(tg_msg)
    finally:
        if not args.dry_run:
            shutil.rmtree(os.path.dirname(draft_md_path), ignore_errors=True)


if __name__ == "__main__":
    main()
