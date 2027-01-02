#!/usr/bin/env python3
"""Tier 4: Anomaly Radar v3.1 — Hardened Intraday Volatility, Orderflow & Perp Funding Detector.

100% free pure-Python scanner (no paid LLM APIs):
  - Strictly filters 100% of candidates (lead, peer, chart table) to assets with
    an actively TRADING <BASE>USDT pair on Binance Spot (data-api.binance.vision).
    Assets not listed on Binance Spot (e.g., MNT) are completely excluded.
  - Scans Spot 24h + 24x 1h klines (deriving 1h change %, vol_spike_ratio, taker
    buy %) and Hyperliquid Perpetual Funding/OI (api.hyperliquid.xyz).
  - Hardened thresholds (triggers ONLY on genuine high-conviction events):
      * Spot 1h breakout (priority #1):
        |1h_change_pct| >= 7.0% AND vol_spike_ratio >= 1.8 AND 24h_vol >= $20M
      * Perp funding extreme (max 1/day UTC):
        |funding_8h_eq_pct| >= 1.50% AND (perp_oi >= $2M OR spot_24h_vol >= $10M)
  - Hardened anti-spam locks (data/anomaly_state.json + ALL queue/published/*.md):
      * Max 2 Anomaly posts per UTC day (max 1 perp_funding/day UTC)
      * Min 180 minutes (3 hours) spacing since the latest published post (any tier)
      * 24-hour per-coin cooldown scanning BOTH anomaly_state.json AND all posts in
        queue/published/ (fixed-slot 07:30/14:30/20:30 posts + anomaly posts)
      * 48-hour anti-repetition across 14 regime-aware copy templates
  - Renders a 2400x1350px Minimal Swiss Card PNG with strictly descending ranking
    (highlighting the lead coin in its true rank row without inverting the table),
    validates via compliance_check.py, publishes via post-image.mjs, archives to
    queue/published/anomaly_YYYY-MM-DD_HHMM_<symbol>.{md,png}, updates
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
    format_signed_compact_usd,
    render_charts,
    render_macro_strip,
    render_orderflow_pills,
    tone_class,
    wrap_html,
)
from macro_onchain import fetch_macro_onchain  # noqa: E402
from orderflow_engine import (  # noqa: E402
    _analyze_1h_klines,
    build_asset_orderflow_block,
    fetch_spot_orderflow,
    load_market_history,
)
from square_publish import check_circuit_breaker, publish_post  # noqa: E402

SPOT_KLINES_URL = "https://data-api.binance.vision/api/v3/klines"

# Hardened thresholds
SPOT_MIN_24H_VOL_USD = 20_000_000.0
SPOT_1H_MOVE_THRESHOLD_PCT = 7.0
SPOT_MIN_VOL_SPIKE_RATIO = 1.8
FUNDING_8H_THRESHOLD_PCT = 1.50
PERP_MIN_OI_USD = 2_000_000.0
PERP_ALT_SPOT_VOL_USD = 10_000_000.0

# Hardened anti-spam & template locks
MAX_DAILY_ANOMALIES = 2
MAX_DAILY_FUNDING_ANOMALIES = 1
MIN_SPACING_MINUTES = 180
COIN_COOLDOWN_HOURS = 24
DUPLICATE_CASHTAG_WINDOW_HOURS = 12
TEMPLATE_COOLDOWN_HOURS = 48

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

# 14 distinct regime-aware template IDs (anti-repetition tracked over 48h)
REGIME_TEMPLATE_IDS: dict[str, list[str]] = {
    "SPOT_LED_BREAKOUT": ["slb_1", "slb_2", "slb_3"],
    "SHORT_SQUEEZE": ["ssq_1", "ssq_2"],
    "CROWDED_SHORTS": ["csh_1", "csh_2", "csh_3"],
    "OVERHEATED_LONGS": ["ovl_1", "ovl_2"],
    "DISTRIBUTION_RISK": ["dst_1", "dst_2"],
    "ACTIVE_ROTATION": ["rot_1", "rot_2"],
}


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
    """Fetch 24x 1h klines for a Binance Spot USDT symbol to compute 1h change % and vol_spike_ratio."""
    url = f"{SPOT_KLINES_URL}?symbol={urllib.parse.quote(symbol)}&interval=1h&limit=24"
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

    metrics = _analyze_1h_klines(symbol, klines, now_ms)
    if not metrics or metrics.get("change_1h_pct") is None:
        return None
    return metrics


def load_state(state_path: str, today_utc: str) -> dict[str, Any]:
    default_state = {
        "date_utc": today_utc,
        "daily_count": 0,
        "daily_funding_count": 0,
        "last_post_utc": None,
        "coin_cooldowns": {},
        "template_history": [],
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
        data["daily_funding_count"] = 0
    data.setdefault("last_post_utc", None)
    data.setdefault("coin_cooldowns", {})
    data.setdefault("template_history", [])
    data.setdefault("history", [])

    # Derive daily_funding_count from today's history entries if missing or lower
    hist_funding_today = sum(
        1
        for entry in (data.get("history") or [])
        if isinstance(entry, dict)
        and str(entry.get("published_at_utc") or "").startswith(today_utc)
        and entry.get("mode") == "perp_funding"
    )
    data["daily_funding_count"] = max(
        int(data.get("daily_funding_count") or 0), hist_funding_today
    )
    return data


def save_state(state_path: str, state: dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(state_path), exist_ok=True)
    with open(state_path, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


def select_template_id(
    regime: str,
    state: dict[str, Any],
    now: datetime.datetime,
    seed_str: str,
) -> str:
    """Pick a regime-appropriate template ID not used in the last 48 hours."""
    candidates = REGIME_TEMPLATE_IDS.get(regime) or REGIME_TEMPLATE_IDS["ACTIVE_ROTATION"]
    cutoff = now - datetime.timedelta(hours=TEMPLATE_COOLDOWN_HOURS)

    recent_used: dict[str, datetime.datetime] = {}
    for entry in state.get("template_history") or []:
        if not isinstance(entry, dict):
            continue
        tid = entry.get("id")
        ts = parse_iso_utc(entry.get("used_at_utc"))
        if tid and ts and ts >= cutoff:
            if tid not in recent_used or ts > recent_used[tid]:
                recent_used[tid] = ts

    fresh = [tid for tid in candidates if tid not in recent_used]
    if fresh:
        idx = int(hashlib.sha256(seed_str.encode("utf-8")).hexdigest(), 16) % len(fresh)
        return fresh[idx]

    return min(candidates, key=lambda tid: recent_used.get(tid, cutoff))


def extract_lead_coins_from_post(text: str, filename: str = "") -> set[str]:
    """Extract the primary/lead coin(s) from any published post (fixed-slot or anomaly).

    Checks:
      1. Anomaly filename slug (anomaly_YYYY-MM-DD_HHMM_<symbol>.md)
      2. First non-major altcoin $cashtag appearing in the post body
      3. Very first $cashtag on line 1 if it is not $BTC (e.g., $INIT, $ETH, $SOL)
    """
    leads: set[str] = set()
    base_name = os.path.basename(filename)
    if base_name.startswith("anomaly_") and base_name.endswith(".md"):
        parts = base_name[:-3].split("_")
        if len(parts) >= 4 and parts[-1].isalpha():
            leads.add(parts[-1].upper())

    body = text.split("\n---", 1)[0].strip()
    if not body:
        return leads

    first_line = body.splitlines()[0] if body.splitlines() else body
    first_line_tags = [t[1:] for t in CASHTAG_IN_TEXT_RE.findall(first_line)]
    if first_line_tags and first_line_tags[0] != "BTC":
        leads.add(first_line_tags[0])

    all_tags = [t[1:] for t in CASHTAG_IN_TEXT_RE.findall(body)]
    for sym in all_tags:
        if sym not in MAJOR_BASES:
            leads.add(sym)
            break

    return leads


def get_file_publish_time(path: str) -> datetime.datetime | None:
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


def scan_published_context(
    now: datetime.datetime,
    published_dir: str | None = None,
    pending_dir: str | None = None,
) -> dict[str, Any]:
    """Scan queue/published/ and queue/pending/ for latest timestamp, 12h cashtag sets,
    and ALL 24h lead coins (covering BOTH fixed-slot posts AND anomaly posts)."""
    pub_dir = published_dir or os.path.join(REPO_ROOT, "queue", "published")
    pend_dir = pending_dir or os.path.join(REPO_ROOT, "queue", "pending")

    latest_pub_dt: datetime.datetime | None = None
    recent_12h_tag_sets: list[set[str]] = []
    recent_24h_published_coins: set[str] = set()

    for qdir, is_published in ((pub_dir, True), (pend_dir, False)):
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
            try:
                mtime_dt = datetime.datetime.fromtimestamp(
                    os.path.getmtime(full_path), tz=datetime.timezone.utc
                )
                mtime_age_hours = (now - mtime_dt).total_seconds() / 3600.0
            except OSError:
                mtime_age_hours = 999.0

            within_12h = (
                age_hours <= DUPLICATE_CASHTAG_WINDOW_HOURS
                or mtime_age_hours <= DUPLICATE_CASHTAG_WINDOW_HOURS
            )
            content = ""
            if within_12h or age_hours <= COIN_COOLDOWN_HOURS:
                try:
                    with open(full_path, "r", encoding="utf-8") as fh:
                        content = fh.read()
                except OSError:
                    content = ""

            if content and within_12h:
                tags = set(CASHTAG_IN_TEXT_RE.findall(content))
                if tags:
                    recent_12h_tag_sets.append(tags)

            # Enforce 24h cooldown across ALL published posts (07:30/14:30/20:30 + anomaly)
            if is_published and age_hours <= COIN_COOLDOWN_HOURS:
                recent_24h_published_coins.update(
                    extract_lead_coins_from_post(content, entry)
                )

    return {
        "latest_published_utc": latest_pub_dt,
        "recent_12h_tag_sets": recent_12h_tag_sets,
        "recent_24h_published_coins": recent_24h_published_coins,
    }


def is_coin_in_cooldown(
    base: str,
    now: datetime.datetime,
    state: dict[str, Any],
    recent_24h_published_coins: set[str],
) -> bool:
    if base in recent_24h_published_coins:
        return True
    raw_ts = (state.get("coin_cooldowns") or {}).get(base)
    ts = parse_iso_utc(raw_ts)
    if ts is None:
        return False
    return (now - ts).total_seconds() < COIN_COOLDOWN_HOURS * 3600


def build_active_binance_spot_map(spot_24hr: list[Any]) -> dict[str, dict[str, Any]]:
    """Return map of base -> Spot record ONLY for actively TRADING <BASE>USDT pairs on Binance Spot."""
    spot_map: dict[str, dict[str, Any]] = {}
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
        if (
            price is None
            or pct_24h is None
            or quote_vol is None
            or price <= 0.0
            or quote_vol <= 0.0
            or trade_count <= 0
        ):
            continue
        spot_map[base] = {
            "base": base,
            "symbol": symbol,
            "price": price,
            "change_24h_pct": pct_24h,
            "quote_vol_24h": round(quote_vol, 2),
        }
    return spot_map


def scan_market_anomalies(now: datetime.datetime) -> dict[str, Any]:
    """Fetch live Binance Spot 24h + 24x 1h klines and Hyperliquid Perps,
    strictly restricting all candidates to actively TRADING Binance Spot coins."""
    print(f"[INFO] Scanning Binance Spot 24h from {SPOT_24HR_URL} ...")
    spot_24hr = request_json(SPOT_24HR_URL)
    if not isinstance(spot_24hr, list):
        print("[ERROR] Unexpected Binance Spot 24h payload.", file=sys.stderr)
        sys.exit(1)

    print(f"[INFO] Scanning Perpetual Futures from {HYPERLIQUID_INFO_URL} ...")
    hl_payload = request_json(HYPERLIQUID_INFO_URL, payload={"type": "metaAndAssetCtxs"})
    hl_perps = parse_hyperliquid_perps(hl_payload)

    spot_map = build_active_binance_spot_map(spot_24hr)
    binance_spot_symbols = set(spot_map.keys())
    if "BTC" not in spot_map:
        print("[ERROR] BTCUSDT missing from Binance Spot 24h response.", file=sys.stderr)
        sys.exit(1)

    eligible_spot_symbols = [
        sp["symbol"]
        for base, sp in spot_map.items()
        if is_valid_base(base) and sp["quote_vol_24h"] >= SPOT_MIN_24H_VOL_USD
    ]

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
        f"[INFO] Fetching 24x 1h klines for {len(eligible_spot_symbols)} Spot pairs "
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
        f"[INFO] Retrieved 1h kline orderflow for {len(kline_results)}/{len(eligible_spot_symbols)} pairs."
    )

    all_candidates: dict[str, dict[str, Any]] = {}

    for base, kinfo in kline_results.items():
        sp = spot_map[base]
        perp = hl_perps.get(base)
        change_1h = float(kinfo["change_1h_pct"])
        vol_spike = (
            float(kinfo["vol_spike_ratio"])
            if kinfo.get("vol_spike_ratio") is not None
            else None
        )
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
            and vol_spike is not None
            and vol_spike >= SPOT_MIN_VOL_SPIKE_RATIO
            and vol_24h >= SPOT_MIN_24H_VOL_USD
        )
        funding_liq_ok = (
            (oi_usd is not None and oi_usd >= PERP_MIN_OI_USD)
            or vol_24h >= PERP_ALT_SPOT_VOL_USD
        )
        funding_triggered = (
            funding_8h is not None
            and abs(funding_8h) >= FUNDING_8H_THRESHOLD_PCT
            and funding_liq_ok
        )

        spot_score = abs(change_1h) / SPOT_1H_MOVE_THRESHOLD_PCT
        funding_score = (
            abs(funding_8h) / FUNDING_8H_THRESHOLD_PCT
            if funding_8h is not None and funding_liq_ok
            else 0.0
        )

        # Always prioritize spot_1h breakout when both trigger
        trigger_type = None
        if spot_triggered:
            trigger_type = "spot_1h"
        elif funding_triggered:
            trigger_type = "perp_funding"

        all_candidates[base] = {
            "base": base,
            "spot_symbol": sp["symbol"],
            "price": sp["price"],
            "change_1h_pct": change_1h,
            "vol_spike_ratio": vol_spike,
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

    # Add Hyperliquid Perp candidates ONLY if actively TRADING on Binance Spot (e.g., excludes MNT)
    for asset, perp in hl_perps.items():
        if not is_valid_base(asset) or asset not in binance_spot_symbols:
            continue
        oi_usd = perp.get("openInterestUsd")
        funding_8h = perp.get("fundingRate8hEquivPercent")
        funding_1h = perp.get("lastFundingRatePercent")
        if oi_usd is None or funding_8h is None:
            continue
        oi_usd = float(oi_usd)
        funding_8h = float(funding_8h)
        if asset in all_candidates:
            continue
        sp = spot_map[asset]
        vol_24h = float(sp["quote_vol_24h"])
        funding_liq_ok = oi_usd >= PERP_MIN_OI_USD or vol_24h >= PERP_ALT_SPOT_VOL_USD
        funding_triggered = (
            abs(funding_8h) >= FUNDING_8H_THRESHOLD_PCT and funding_liq_ok
        )
        all_candidates[asset] = {
            "base": asset,
            "spot_symbol": sp["symbol"],
            "price": sp["price"],
            "change_1h_pct": None,
            "vol_spike_ratio": None,
            "change_24h_pct": sp["change_24h_pct"],
            "quote_vol_24h": vol_24h,
            "funding_1h_pct": float(funding_1h) if funding_1h is not None else None,
            "funding_8h_eq_pct": funding_8h,
            "open_interest_usd": oi_usd,
            "perp_vol_24h": perp.get("quoteVolume"),
            "spot_triggered": False,
            "funding_triggered": funding_triggered,
            "triggered": funding_triggered,
            "trigger_type": "perp_funding" if funding_triggered else None,
            "severity_score": (
                abs(funding_8h) / FUNDING_8H_THRESHOLD_PCT if funding_liq_ok else 0.0
            ),
        }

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
            and (
                (c["open_interest_usd"] or 0.0) >= 1_000_000.0
                or (c["quote_vol_24h"] or 0.0) >= PERP_ALT_SPOT_VOL_USD
            )
            and c["base"] not in MAJOR_BASES
        ],
        key=lambda x: (abs(x["funding_8h_eq_pct"]), x["open_interest_usd"] or 0.0),
        reverse=True,
    )

    # Prioritize spot_1h breakouts ahead of perp_funding extremes
    triggered_list = sorted(
        [c for c in all_candidates.values() if c["triggered"] and c["base"] != "BTC"],
        key=lambda x: (
            1 if x["trigger_type"] == "spot_1h" else 0,
            1 if x["base"] not in MAJOR_BASES else 0,
            x["severity_score"],
            x["quote_vol_24h"] or x["open_interest_usd"] or 0.0,
        ),
        reverse=True,
    )

    return {
        "timestamp_utc": iso_utc(now),
        "binance_spot_symbols": binance_spot_symbols,
        "btc": btc_context,
        "all_candidates": all_candidates,
        "spot_1h_ranked": spot_1h_ranked,
        "funding_ranked": funding_ranked,
        "triggered": triggered_list,
    }


def enrich_with_intelligence(
    lead: dict[str, Any],
    peer: dict[str, Any],
    scan: dict[str, Any],
    now: datetime.datetime,
) -> dict[str, Any]:
    """Attach orderflow blocks to lead, peer, and BTC, and fetch macro_onchain safely."""
    of_symbols = ["BTCUSDT"]
    daily_targets: list[str] = []
    for rec in (lead, peer):
        sym = rec.get("spot_symbol")
        if sym:
            of_symbols.append(sym)
            daily_targets.append(sym)

    of_map = fetch_spot_orderflow(
        of_symbols,
        daily_breakout_symbols=daily_targets,
        max_symbols=6,
        max_daily_symbols=2,
    )
    snapshots = load_market_history()

    btc = scan["btc"]
    btc["orderflow"] = build_asset_orderflow_block(
        base_asset="BTC",
        spot_symbol="BTCUSDT",
        spot_orderflow_map=of_map,
        snapshots=snapshots,
        now_utc=now,
        price_change_24h_pct=btc.get("change_24h_pct"),
        funding_8h_eq_pct=btc.get("funding_8h_eq_pct"),
        perp_oi_usd=btc.get("open_interest_usd"),
    )

    for rec in (lead, peer):
        rec["orderflow"] = build_asset_orderflow_block(
            base_asset=rec["base"],
            spot_symbol=rec.get("spot_symbol"),
            spot_orderflow_map=of_map,
            snapshots=snapshots,
            now_utc=now,
            price_change_24h_pct=rec.get("change_24h_pct"),
            funding_8h_eq_pct=rec.get("funding_8h_eq_pct"),
            perp_oi_usd=rec.get("open_interest_usd"),
        )

    try:
        macro_onchain = fetch_macro_onchain()
    except Exception:
        macro_onchain = {
            "fetched_at_utc": iso_utc(now),
            "fear_greed": None,
            "stablecoins": None,
            "dex_volume": None,
        }
    scan["macro_onchain"] = macro_onchain
    return macro_onchain


def choose_secondary_peer(
    lead: dict[str, Any],
    scan: dict[str, Any],
    recent_12h_tag_sets: list[set[str]],
) -> tuple[dict[str, Any], list[str]]:
    lead_base = lead["base"]
    lead_type = lead.get("trigger_type") or (
        "spot_1h" if lead.get("change_1h_pct") is not None else "perp_funding"
    )
    binance_spot_symbols = scan.get("binance_spot_symbols")

    pool: list[dict[str, Any]] = []
    if lead_type == "perp_funding":
        pool.extend(scan["funding_ranked"])
        pool.extend(scan["spot_1h_ranked"])
    else:
        pool.extend(scan["spot_1h_ranked"])
        pool.extend(scan["funding_ranked"])

    seen = {lead_base, "BTC"}
    dedup_peers: list[dict[str, Any]] = []
    for item in pool:
        b = item["base"]
        if b in seen:
            continue
        if binance_spot_symbols is not None and b not in binance_spot_symbols:
            continue
        seen.add(b)
        dedup_peers.append(item)

    if lead_base not in MAJOR_BASES:
        for maj in ("ETH", "SOL", "BNB"):
            if maj not in seen and maj in scan["all_candidates"]:
                if binance_spot_symbols is None or maj in binance_spot_symbols:
                    seen.add(maj)
                    dedup_peers.append(scan["all_candidates"][maj])

    for peer in dedup_peers:
        candidate_tags = {f"${lead_base}", "$BTC", f"${peer['base']}"}
        if len(candidate_tags) != 3:
            continue
        if not (candidate_tags - {"$BTC", "$ETH", "$SOL", "$BNB"}):
            continue
        if candidate_tags not in recent_12h_tag_sets:
            return peer, [f"${lead_base}", "$BTC", f"${peer['base']}"]

    if dedup_peers:
        peer = dedup_peers[0]
        return peer, [f"${lead_base}", "$BTC", f"${peer['base']}"]

    raise RuntimeError("Unable to select a valid Binance Spot secondary peer for 3-cashtag Discover post.")


def build_ranked_table_items(
    lead: dict[str, Any],
    peer_source: list[dict[str, Any]],
    is_funding: bool,
) -> list[dict[str, Any]]:
    """Build Top 5 right-column table rows strictly sorted descending by |metric|.

    Never inverts the ranking order by forcing a lower-magnitude lead coin to #01.
    """
    metric_key = "funding_8h_eq_pct" if is_funding else "change_1h_pct"
    tie_key = "open_interest_usd" if is_funding else "quote_vol_24h"

    merged: dict[str, dict[str, Any]] = {}
    for item in peer_source:
        if item.get("base"):
            merged[item["base"]] = item
    merged[lead["base"]] = lead

    ranked = sorted(
        merged.values(),
        key=lambda x: (
            abs(float(x.get(metric_key) or 0.0)),
            float(x.get(tie_key) or 0.0),
        ),
        reverse=True,
    )
    top5 = ranked[:5]
    if all(item["base"] != lead["base"] for item in top5):
        top5 = ranked[:4] + [lead]
    return top5


def build_anomaly_chart_html(
    lead: dict[str, Any],
    scan: dict[str, Any],
    mode: str,
) -> str:
    """Build 2400x1350px Minimal Swiss Card HTML for ANOMALY RADAR with strictly descending ranking."""
    timestamp_utc = scan["timestamp_utc"]
    btc = scan["btc"]
    lead_base = lead["base"]
    is_funding = mode == "perp_funding"
    of_pills = render_orderflow_pills(lead.get("orderflow"))
    macro_strip = render_macro_strip(scan.get("macro_onchain"))

    if not is_funding:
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
              <div class="hero-caption">1h Candle Move · Binance Spot (&ge;$20M Vol · &ge;1.8x)</div>
              {of_pills}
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
              <div class="hero-caption">8h-Equivalent Market Perp Funding (Binance Spot Listed)</div>
              {of_pills}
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
      {macro_strip}
    </section>
    """

    # Strictly sorted descending by |metric|; highlight the true rank row of lead_base
    peer_source = scan["funding_ranked"] if is_funding else scan["spot_1h_ranked"]
    table_items = build_ranked_table_items(lead, peer_source, is_funding=is_funding)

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
            is_lead_row = asset == lead_base
            rank_num = f"{idx + 1:02d}"
            rank_badge = (
                f'<span class="rank-top num">{rank_num}</span>'
                if is_lead_row
                else f'<span class="rank num">{rank_num}</span>'
            )
            top_cls = " is-top" if is_lead_row else ""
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
        table_meta = "24h Vol ≥ $20M · Trigger: |1h| ≥ 7.0% & Vol ≥ 1.8x"
        table_header = """
          <div>#</div>
          <div>Pair / Spot</div>
          <div>1h Impulse</div>
          <div class="right">24h Vol</div>
          <div class="right">1h %</div>
        """
        ref_footer = (
            '<div class="ref-strip">'
            '<span>Filter: Binance Spot Vol &ge; $20M &middot; Excl. Stables &amp; Wrapped</span>'
            '<span class="num">Threshold <strong>|1h| &ge; 7.0% &middot; 1.8x</strong></span>'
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
            is_lead_row = asset == lead_base
            rank_num = f"{idx + 1:02d}"
            rank_badge = (
                f'<span class="rank-top num">{rank_num}</span>'
                if is_lead_row
                else f'<span class="rank num">{rank_num}</span>'
            )
            top_cls = " is-top" if is_lead_row else ""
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
        table_meta = "Binance Spot Listed · Trigger: |8h-eq| ≥ 1.50%"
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
            '<span class="num">Threshold <strong>|8h-eq| &ge; 1.50%</strong></span>'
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


def _build_intel_snippet(
    lead: dict[str, Any], macro: dict[str, Any] | None
) -> str:
    """Build one concise factual clause using only publicly verifiable metrics
    (7-day breakout & Fear & Greed Index) to avoid Binance Square AI Fact-Check flags.
    Internal micro-metrics (taker buy %, hourly vol spike, 4h OI delta) remain on the
    PNG chart and trigger engine only."""
    of = lead.get("orderflow") or {}
    parts: list[str] = []

    if of.get("is_7d_high_breakout") is True:
        parts.append("price cleared its 7-day high")

    if isinstance(macro, dict):
        fg = macro.get("fear_greed") or {}
        if fg.get("value") is not None and fg.get("classification"):
            parts.append(f"Fear & Greed sits at {fg['value']} ({fg['classification']})")

    if not parts:
        return ""
    return " Broader context: " + ", while ".join(parts[:2]) + "."


SPOT_UP_VERBS = ("surged", "spiked", "rallied")
SPOT_DOWN_VERBS = ("sold off", "dropped", "slid")


def pick_spot_move_verb(pct: float, seed_str: str = "", offset: int = 0) -> str:
    """Return a direction-accurate verb for a Spot % move (never upward phrasing on negative %)."""
    verbs = SPOT_UP_VERBS if float(pct) >= 0.0 else SPOT_DOWN_VERBS
    base_idx = int(hashlib.sha256(seed_str.encode("utf-8")).hexdigest(), 16) % len(verbs)
    return verbs[(base_idx + offset) % len(verbs)]


def resolve_safe_regime(lead: dict[str, Any]) -> str:
    """Double-check regime against hard price & volume gates so breakout/squeeze/rally copy
    is NEVER rendered when direction or volume conditions are unmet."""
    of = lead.get("orderflow") or {}
    regime = of.get("regime") or "ACTIVE_ROTATION"
    chg_24h = lead.get("change_24h_pct")
    chg_1h = of.get("change_1h_pct") if of.get("change_1h_pct") is not None else lead.get("change_1h_pct")
    vspike = of.get("vol_spike_ratio") if of.get("vol_spike_ratio") is not None else lead.get("vol_spike_ratio")
    f8 = lead.get("funding_8h_eq_pct")

    verified_up_and_vol = (
        chg_24h is not None
        and float(chg_24h) > 0.0
        and vspike is not None
        and float(vspike) >= 1.5
    )

    if regime == "SHORT_SQUEEZE":
        if not (verified_up_and_vol and chg_1h is not None and float(chg_1h) >= 2.5):
            return "CROWDED_SHORTS" if (f8 is not None and float(f8) <= -0.15) else "ACTIVE_ROTATION"

    if regime == "SPOT_LED_BREAKOUT":
        if not (verified_up_and_vol and (chg_1h is None or float(chg_1h) >= 0.0)):
            return "CROWDED_SHORTS" if (f8 is not None and float(f8) <= -0.35) else "ACTIVE_ROTATION"

    if regime == "DISTRIBUTION_RISK":
        if not (
            chg_24h is not None
            and float(chg_24h) > 0.0
            and (chg_1h is None or float(chg_1h) >= 0.0)
        ):
            return "CROWDED_SHORTS" if (f8 is not None and float(f8) <= -0.35) else "ACTIVE_ROTATION"

    return regime


def build_discover_post(
    lead: dict[str, Any],
    peer: dict[str, Any],
    scan: dict[str, Any],
    mode: str,
    template_id: str,
) -> str:
    """Build a crisp, Discover-compliant English post from the 14-template regime bank.

    Guards against any breakout/squeeze/upward phrasing unless direction & volume gates pass.
    """
    lead_tag = f"${lead['base']}"
    peer_tag = f"${peer['base']}"
    btc = scan["btc"]
    macro = scan.get("macro_onchain")
    btc_px = format_trader_price(btc["price"])
    btc_24h = format_trader_pct(float(btc["change_24h_pct"]), 1)
    btc_oi = format_compact_usd(btc.get("open_interest_usd"))
    lead_px = format_trader_price(lead.get("price"))
    intel_sentence = _build_intel_snippet(lead, macro)

    pct_1h = float(lead.get("change_1h_pct") or 0.0)

    # Guard template_id against mismatch with verified price, direction & volume conditions
    safe_regime = resolve_safe_regime(lead)
    if template_id.startswith(("ssq_", "slb_")) and safe_regime not in ("SHORT_SQUEEZE", "SPOT_LED_BREAKOUT"):
        template_id = (
            REGIME_TEMPLATE_IDS.get(safe_regime) or REGIME_TEMPLATE_IDS["ACTIVE_ROTATION"]
        )[0]
    if template_id.startswith("dst_") and safe_regime != "DISTRIBUTION_RISK":
        template_id = (
            REGIME_TEMPLATE_IDS.get(safe_regime) or REGIME_TEMPLATE_IDS["ACTIVE_ROTATION"]
        )[0]
    if mode == "spot_1h":
        if pct_1h < 0.0 and not template_id.startswith("rot_"):
            template_id = "rot_2" if template_id.endswith("_2") else "rot_1"
        elif template_id.startswith(("csh_", "ovl_")):
            template_id = "rot_2" if template_id.endswith("_2") else "rot_1"

    if mode == "spot_1h":
        pct_1h_str = format_trader_pct(pct_1h, 1)
        lead_vol = format_compact_usd(lead.get("quote_vol_24h"))
        lead_24h = format_trader_pct(float(lead.get("change_24h_pct") or 0.0), 1)
        peer_1h = peer.get("change_1h_pct")
        peer_vol = format_compact_usd(peer.get("quote_vol_24h"))
        if peer_1h is not None:
            peer_clause = (
                f"{peer_tag} moved {format_trader_pct(float(peer_1h), 1)} over the hour on {peer_vol} 24h turnover"
            )
        else:
            peer_clause = (
                f"{peer_tag} holds near {format_trader_price(peer.get('price'))} "
                f"with {format_compact_usd(peer.get('open_interest_usd'))} perp OI"
            )
        body = (
            f"Binance Spot turnover on {lead_tag} reached {lead_vol} near {lead_px} "
            f"({lead_24h} over 24h), while {peer_clause}.{intel_sentence}"
        )
        signal_short = f"{pct_1h_str} in 1h"

        verb_seed = f"{lead['base']}:{pct_1h:.2f}"
        spot_verb_1 = pick_spot_move_verb(pct_1h, verb_seed, offset=0)
        spot_verb_2 = pick_spot_move_verb(pct_1h, verb_seed, offset=1)
        rot_1_hook = (
            f"{lead_tag} {spot_verb_1} ({signal_short}) while $BTC keeps a tight range near {btc_px}."
        )
        rot_2_hook = (
            f"{lead_tag} {spot_verb_2} ({signal_short}) in sharp intraday action even as $BTC sits steady at {btc_px}."
        )
        if pct_1h >= 0.0:
            rot_1_q = (
                f"Does {lead_tag} hold above {lead_px}, or fade back once attention rotates toward {peer_tag} and $BTC? NFA."
            )
            rot_2_q = (
                f"Tracking {lead_tag} for continuation above {lead_px}, or expecting momentum to cool back toward $BTC and {peer_tag}? NFA."
            )
        else:
            rot_1_q = (
                f"Does {lead_tag} stabilize near {lead_px}, or stay under pressure while attention rotates toward {peer_tag} and $BTC? NFA."
            )
            rot_2_q = (
                f"Watching {lead_tag} for a bounce off {lead_px}, or expecting downside pressure to linger beside $BTC and {peer_tag}? NFA."
            )
    else:
        rate_8h = float(lead.get("funding_8h_eq_pct") or 0.0)
        rate_1h = float(lead.get("funding_1h_pct") or 0.0)
        rate_8h_str = f"{format_funding_hero(rate_8h)}/8h-eq"
        rate_1h_str = f"{format_pct(rate_1h, 3)}/1h"
        lead_oi = format_compact_usd(lead.get("open_interest_usd"))
        lead_24h_val = lead.get("change_24h_pct")
        lead_24h_note = (
            f", {format_trader_pct(float(lead_24h_val), 1)} 24h"
            if lead_24h_val is not None
            else ""
        )
        btc_f8 = btc.get("funding_8h_eq_pct")
        btc_f8_str = (
            f"{format_pct(float(btc_f8), 3)}/8h-eq" if btc_f8 is not None else "near flat"
        )
        peer_f8 = peer.get("funding_8h_eq_pct")
        peer_oi = format_compact_usd(peer.get("open_interest_usd"))
        if peer_f8 is not None and peer.get("open_interest_usd"):
            same_sign = (float(peer_f8) < 0 and rate_8h < 0) or (
                float(peer_f8) > 0 and rate_8h > 0
            )
            verb = "also leans" if same_sign else "contrasts at"
            peer_detail = (
                f"{peer_tag} {verb} {format_funding_hero(peer_f8)}/8h-eq on {peer_oi} OI"
            )
        else:
            peer_detail = (
                f"{peer_tag} trades near {format_trader_price(peer.get('price'))} "
                f"on {format_compact_usd(peer.get('quote_vol_24h'))} 24h turnover"
            )
        spot_note = (
            f" ({format_compact_usd(lead['quote_vol_24h'])} Binance Spot vol{lead_24h_note})"
            if lead.get("quote_vol_24h")
            else ""
        )
        body = (
            f"Bitcoin prints {btc_f8_str} across {btc_oi} perp OI ({btc_24h} 24h), "
            f"while {lead_tag} sits at {rate_1h_str} around {lead_px} on {lead_oi} OI{spot_note} "
            f"and {peer_detail}.{intel_sentence}"
        )
        signal_short = f"{rate_8h_str} market perp funding"
        rot_1_hook = (
            f"{lead_tag} perp positioning diverged ({signal_short}) while $BTC keeps a tight range near {btc_px}."
        )
        rot_2_hook = (
            f"Intraday derivatives volatility concentrated in {lead_tag} ({signal_short}) even as $BTC sits steady at {btc_px}."
        )
        rot_1_q = (
            f"Does {lead_tag} stay in play around {lead_px}, or cool back once attention rotates toward {peer_tag} and $BTC? NFA."
        )
        rot_2_q = (
            f"Tracking {lead_tag} for continuation here, or expecting volatility to cool back toward $BTC and {peer_tag}? NFA."
        )

    # 14 audited regime-aware templates:
    # - ONLY slb_* and ssq_* use breakout/squeeze language (hard-gated on change_24h > 0, chg_1h >= 0 & vol_spike >= 1.5)
    # - csh_*, ovl_*, dst_*, rot_* strictly avoid "broke away", "squeezing higher", "rising spot volume", and "surging"
    # - rot_1 / rot_2 in spot_1h mode use sign-matched verbs: ("surged","spiked","rallied") vs ("sold off","dropped","slid")
    templates: dict[str, tuple[str, str, str]] = {
        "slb_1": (
            f"{lead_tag} broke out ({signal_short}) on heavy spot demand while $BTC stays steady near {btc_px}.",
            "Sustained spot demand paired with active turnover usually reflects genuine spot participation stepping up the book rather than thin-liquidity noise.",
            f"Does {lead_tag} hold above {lead_px} as spot bids rotate in, or cool off while $BTC and {peer_tag} lag? NFA.",
        ),
        "slb_2": (
            f"Spot buyers just took control of {lead_tag} ({signal_short}) even as $BTC trades quietly around {btc_px}.",
            "When aggressive spot turnover expands while majors consolidate, liquidity is typically rotating selectively into high-beta leaders.",
            f"Follow-through breakout on {lead_tag}, or an intraday volume climax before attention rotates to {peer_tag} and $BTC? NFA.",
        ),
        "slb_3": (
            f"Aggressive spot flow propelled {lead_tag} ({signal_short}) away from $BTC near {btc_px} ({btc_24h} 24h).",
            "Multi-million spot turnover separates real spot accumulation from leverage-only wicks, though elevated pace needs follow-through bids.",
            f"Are buyers defending {lead_tag} around {lead_px}, or taking quick profits relative to {peer_tag} and $BTC? NFA.",
        ),
        "ssq_1": (
            f"{lead_tag} is squeezing higher ({signal_short}) against crowded shorts while $BTC anchors near {btc_px}.",
            "Elevated spot turnover against negative carry points to forced short covering driving sharp repricing across thinner altcoin order books.",
            f"Does real spot demand sustain {lead_tag} after shorts clear, or does momentum fade once funding resets near {peer_tag} and $BTC? NFA.",
        ),
        "ssq_2": (
            f"Short-cover pressure just accelerated on {lead_tag} ({signal_short}) while $BTC holds a calm lane at {btc_px}.",
            "When bears pay steep carry into upward price momentum and active turnover, mechanical buybacks can amplify volatility quickly until positioning normalizes.",
            f"Watching {lead_tag} for a sustained squeeze above {lead_px}, or expecting a post-unwind pullback toward $BTC and {peer_tag} pace? NFA.",
        ),
        "csh_1": (
            f"{lead_tag} shorts are paying steep carry ({signal_short}) while $BTC holds calm near {btc_px}.",
            "Heavy negative carry alongside meaningful open interest signals crowded downside positioning in thinner altcoin contracts, where even modest spot bids can force abrupt basis repricing.",
            f"Crowded short unwind setup on {lead_tag}, or does heavy carry pay off if $BTC softens and drags {peer_tag}? NFA.",
        ),
        "csh_2": (
            f"Downside leverage is getting crowded on {lead_tag} ({signal_short}) as $BTC trades steadily at {btc_px}.",
            "Sustained negative perp funding while major pairs remain balanced shows bearish conviction clustering in a single contract, raising two-way volatility risk around funding intervals.",
            f"Do {lead_tag} shorts hold their nerve through carry costs, or unwind first while $BTC and {peer_tag} stay measured? NFA.",
        ),
        "csh_3": (
            f"Steep negative funding just flared on {lead_tag} ({signal_short}) even as $BTC sits balanced around {btc_px}.",
            "Paying heavy hourly carry to stay short requires timely spot weakness; without follow-through selling, skewed derivatives positioning often snaps back toward neutral.",
            f"Will spot pressure validate {lead_tag} shorts, or trigger a funding reset ahead of {peer_tag} and $BTC? NFA.",
        ),
        "ovl_1": (
            f"{lead_tag} longs are paying elevated carry ({signal_short}) while $BTC holds calm near {btc_px}.",
            "Steep positive funding in mid-cap contracts while majors stay flat indicates leveraged long crowding, leaving positioning vulnerable if spot turnover slows.",
            f"Can spot bids sustain {lead_tag} above {lead_px}, or do overheated longs flush while $BTC and {peer_tag} remain steady? NFA.",
        ),
        "ovl_2": (
            f"Leveraged long positioning is running hot on {lead_tag} ({signal_short}) as $BTC anchors near {btc_px}.",
            "When perpetual funding runs far hotter than benchmark majors, upside continuation depends heavily on fresh spot volume absorbing ongoing carry pressure.",
            f"Real breakout conviction on {lead_tag}, or crowded long leverage due for a reset relative to {peer_tag} and $BTC? NFA.",
        ),
        "dst_1": (
            f"{lead_tag} pushed sharply higher ({signal_short}), yet overhead supply is meeting momentum bids near {btc_px} $BTC.",
            "Large rallies running into steady passive supply often highlight profit-taking against late momentum bids, raising short-term mean-reversion risk.",
            f"Can {lead_tag} chew through overhead supply at {lead_px}, or stall out while liquidity shifts toward {peer_tag} and $BTC? NFA.",
        ),
        "dst_2": (
            f"Watch the supply test on {lead_tag} ({signal_short}): price extended fast even as $BTC holds {btc_px} and momentum meets sellers.",
            "When price runs ahead of sustained spot demand, order books can thin quickly if momentum buyers step back and early entries lock in gains.",
            f"Healthy consolidation above {lead_px} for {lead_tag}, or distribution risk creeping in next to $BTC and {peer_tag}? NFA.",
        ),
        "rot_1": (
            rot_1_hook,
            "Isolated intraday moves on solid turnover point to selective trader rotation across altcoin order books rather than broad market-wide repricing.",
            rot_1_q,
        ),
        "rot_2": (
            rot_2_hook,
            "Fast single-name swings against calm major pairs typically test whether real two-way liquidity sticks beyond the initial impulse bar.",
            rot_2_q,
        ),
    }

    hook, mechanism, question = templates.get(template_id, templates["rot_1"])
    return f"{hook}\n\n{body}\n\n{mechanism}\n\n{question}"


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


def publish_to_square(
    text: str,
    image_path: str,
    publish_fn=publish_post,
) -> dict[str, Any]:
    """Execute a single non-retrying publish call via square_publish.publish_post."""
    return publish_fn(text, image_path=image_path)


def execute_anomaly_publish(
    *,
    lead: dict[str, Any],
    mode: str,
    regime: str,
    template_id: str,
    cashtags: list[str],
    post_text: str,
    chart_png_path: str,
    state: dict[str, Any],
    state_path: str,
    published_dir: str,
    now: datetime.datetime,
    publish_fn=publish_post,
    telegram_fn=None,
    breaker_path: str | None = None,
) -> dict[str, Any]:
    """Publish once (circuit-breaker guarded, zero retries), handle HTTP 504 as published_without_id,
    stop cleanly on sensitive-word 20002/20022 or paused breaker, archive, and update state."""
    cb = check_circuit_breaker(breaker_path=breaker_path, now_utc=now)
    if not cb["allowed"]:
        print(
            f"[CIRCUIT BREAKER] Skipping anomaly publish for ${lead['base']} until "
            f"{cb['paused_until_utc']}: {cb['reason']}. Exiting cleanly without calling API."
        )
        return {
            "status": "circuit_breaker_open",
            "published": False,
            "error_code": "CIRCUIT_BREAKER_OPEN",
            "post_id": None,
            "post_url": None,
            "retryable": False,
            "alert_required": False,
            "paused_until_utc": cb["paused_until_utc"],
            "reason": cb["reason"],
        }

    result = publish_to_square(post_text, chart_png_path, publish_fn=publish_fn)
    status = result.get("status")

    if result.get("alert_required") and telegram_fn is not None:
        paused_until = result.get("paused_until_utc")
        pause_note = f" until {paused_until}" if paused_until else " for 24h"
        urgent_msg = (
            f"🚨 URGENT: Binance Square Account Restricted (Anomaly Radar ${lead['base']})\n"
            f"Error Code: {result.get('error_code')}\n"
            f"Action: Circuit breaker paused publishing{pause_note}.\n"
            f"Please check Binance Square account status before resuming."
        )
        telegram_fn(urgent_msg)

    if status == "circuit_breaker_open":
        print(
            f"[CIRCUIT BREAKER] Skipped anomaly publish for ${lead['base']} until "
            f"{result.get('paused_until_utc')}: {result.get('reason') or result.get('raw_output', '')}"
        )
        return result

    if status == "sensitive_word_blocked":
        err_code = result.get("error_code")
        print(
            f"[BLOCKED] Binance Square rejected ${lead['base']} draft due to sensitive-word policy "
            f"(code {err_code}). Stopping cleanly without retry.",
            file=sys.stderr,
        )
        return result

    if status == "validation_blocked":
        print(
            f"[BLOCKED] Pre-publish shield blocked ${lead['base']} draft ({result.get('error_code')}): "
            f"{result.get('raw_output', '')}",
            file=sys.stderr,
        )
        return result

    if status == "account_restricted":
        print(
            f"[CIRCUIT BREAKER] Account restricted on ${lead['base']} (code {result.get('error_code')}) — "
            f"paused 24h until {result.get('paused_until_utc')}. Stopping cleanly.",
            file=sys.stderr,
        )
        return result

    if status == "daily_quota_exceeded":
        print(
            f"[CIRCUIT BREAKER] Daily quota exceeded on ${lead['base']} (code {result.get('error_code')}) — "
            f"paused until {result.get('paused_until_utc')}. Stopping cleanly.",
            file=sys.stderr,
        )
        return result

    if status not in ("published", "published_without_id"):
        raise RuntimeError(
            f"Binance Square publish failed (status={status}, code={result.get('error_code')}): "
            f"{result.get('raw_output', '')}"
        )

    post_id = result.get("post_id") or "unavailable"
    post_url = result.get("post_url") or "unavailable"
    pub_utc = iso_utc(utc_now())
    today_utc = now.strftime("%Y-%m-%d")

    if status == "published_without_id":
        print(
            "[WARN] HTTP 504 / ID unavailable on /content/add — treating as published_without_id "
            "(NOT retrying to prevent duplicate posts)."
        )
    else:
        print(f"[SUCCESS] Published Anomaly Radar post -> ID: {post_id} | Link: {post_url}")

    vn_tz = datetime.timezone(datetime.timedelta(hours=7))
    now_vn = now.astimezone(vn_tz)
    slug = f"anomaly_{now_vn.strftime('%Y-%m-%d_%H%M')}_{lead['base'].lower()}"
    os.makedirs(published_dir, exist_ok=True)
    dest_md = os.path.join(published_dir, f"{slug}.md")
    dest_png = os.path.join(published_dir, f"{slug}.png")

    archive_md = (
        f"{post_text.strip()}\n\n"
        f"---\n"
        f"Published-At-UTC: {pub_utc}\n"
        f"Publish-Status: {status}\n"
        f"Post-ID: {post_id}\n"
        f"Post-URL: {post_url}\n"
        f"Tier: Anomaly-Radar ({mode} / {regime} / {template_id})\n"
    )
    with open(dest_md, "w", encoding="utf-8") as fh:
        fh.write(archive_md)
    if chart_png_path and os.path.isfile(chart_png_path):
        shutil.copy2(chart_png_path, dest_png)
    rel_dest = os.path.relpath(dest_md, REPO_ROOT) if dest_md.startswith(REPO_ROOT) else dest_md
    print(f"[SUCCESS] Archived to {rel_dest}")

    daily_count = int(state.get("daily_count") or 0)
    daily_funding_count = int(state.get("daily_funding_count") or 0)
    state["date_utc"] = today_utc
    state["daily_count"] = daily_count + 1
    state["daily_funding_count"] = daily_funding_count + (
        1 if mode == "perp_funding" else 0
    )
    state["last_post_utc"] = pub_utc

    cooldowns = state.get("coin_cooldowns") or {}
    cooldowns[lead["base"]] = pub_utc
    pruned_cooldowns = {}
    for k, v in cooldowns.items():
        ts = parse_iso_utc(v)
        if ts and (now - ts).total_seconds() < 48 * 3600:
            pruned_cooldowns[k] = v
    state["coin_cooldowns"] = pruned_cooldowns

    tpl_cutoff = now - datetime.timedelta(hours=72)
    tpl_hist = [
        entry
        for entry in (state.get("template_history") or [])
        if isinstance(entry, dict)
        and (parse_iso_utc(entry.get("used_at_utc")) or now) >= tpl_cutoff
    ]
    tpl_hist.append({"id": template_id, "used_at_utc": pub_utc})
    state["template_history"] = tpl_hist[-40:]

    history = state.get("history") or []
    history.append(
        {
            "published_at_utc": pub_utc,
            "publish_status": status,
            "coin": lead["base"],
            "mode": mode,
            "regime": regime,
            "template_id": template_id,
            "cashtags": cashtags,
            "post_id": post_id,
            "post_url": post_url,
            "archive_file": rel_dest,
        }
    )
    state["history"] = history[-30:]
    save_state(state_path, state)
    print(f"[SUCCESS] Updated {os.path.relpath(state_path, REPO_ROOT) if state_path.startswith(REPO_ROOT) else state_path}")

    metric_summary = (
        f"1h: {format_pct(lead.get('change_1h_pct'), 2)} | 24h Vol: {format_compact_usd(lead.get('quote_vol_24h'))}"
        if mode == "spot_1h"
        else f"Funding 8h-eq: {format_funding_hero(lead.get('funding_8h_eq_pct'))} | OI: {format_compact_usd(lead.get('open_interest_usd'))}"
    )
    status_note = (
        " (HTTP 504: published_without_id, no retry)"
        if status == "published_without_id"
        else ""
    )
    tg_msg = (
        f"🚨 Anomaly Radar v3.2 Published{status_note} ({state['daily_count']}/{MAX_DAILY_ANOMALIES} UTC)\n"
        f"Coin: ${lead['base']} ({regime})\n"
        f"Signal: {metric_summary}\n"
        f"Link: {post_url}"
    )
    if telegram_fn is not None:
        telegram_fn(tg_msg)
    return {
        **result,
        "archive_md": dest_md,
        "archive_png": dest_png,
    }


def send_telegram_alert(message: str) -> bool:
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
        safe_err = str(exc).replace(token, "***")
        print(f"[WARN] Telegram alert failed (non-fatal): {safe_err}", file=sys.stderr)
        return False


def main() -> None:
    parser = argparse.ArgumentParser(description="Tier 4: Binance Square Anomaly Radar v3.1")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run scan, orderflow/macro enrichment, chart render, and compliance check without publishing.",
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

    if not args.dry_run:
        cb = check_circuit_breaker(now_utc=now)
        if not cb["allowed"]:
            print(
                f"[CIRCUIT BREAKER] Skipping Anomaly Radar until {cb['paused_until_utc']}: "
                f"{cb['reason']}. Exiting cleanly."
            )
            sys.exit(0)

    state_path = os.path.join(REPO_ROOT, "data", "anomaly_state.json")
    state = load_state(state_path, today_utc)
    pub_ctx = scan_published_context(now)

    daily_count = int(state.get("daily_count") or 0)
    daily_funding_count = int(state.get("daily_funding_count") or 0)
    if daily_count >= MAX_DAILY_ANOMALIES and not args.force:
        print(
            f"[SKIP] Daily anomaly cap reached ({daily_count}/{MAX_DAILY_ANOMALIES} for {today_utc} UTC)."
        )
        sys.exit(0)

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
                f"({iso_utc(latest_post_dt)}), requires >= {MIN_SPACING_MINUTES}m (3h)."
            )
            if not args.force:
                print(f"[SKIP] {msg}")
                sys.exit(0)
            print(f"[DRY-RUN --force] Bypassing spacing lock: {msg}")

    scan = scan_market_anomalies(now)
    triggered = scan["triggered"]

    eligible_triggered = []
    for c in triggered:
        if is_coin_in_cooldown(
            c["base"], now, state, pub_ctx["recent_24h_published_coins"]
        ):
            continue
        if (
            c["trigger_type"] == "perp_funding"
            and daily_funding_count >= MAX_DAILY_FUNDING_ANOMALIES
            and not args.force
        ):
            continue
        eligible_triggered.append(c)

    lead: dict[str, Any] | None = None
    mode: str = "spot_1h"

    if eligible_triggered:
        lead = eligible_triggered[0]
        mode = lead["trigger_type"] or "spot_1h"
        print(
            f"[MATCH] Triggered anomaly: {lead['base']} (mode={mode}, "
            f"1h={lead.get('change_1h_pct')}, vol_spike={lead.get('vol_spike_ratio')}, "
            f"8h_funding={lead.get('funding_8h_eq_pct')}, "
            f"vol24h={lead.get('quote_vol_24h')}, oi={lead.get('open_interest_usd')})"
        )
    else:
        if triggered:
            reasons = []
            for c in triggered[:5]:
                if is_coin_in_cooldown(
                    c["base"], now, state, pub_ctx["recent_24h_published_coins"]
                ):
                    reasons.append(f"{c['base']} (24h cooldown)")
                elif (
                    c["trigger_type"] == "perp_funding"
                    and daily_funding_count >= MAX_DAILY_FUNDING_ANOMALIES
                ):
                    reasons.append(
                        f"{c['base']} (funding cap {daily_funding_count}/{MAX_DAILY_FUNDING_ANOMALIES})"
                    )
            print(f"[INFO] Triggered candidates skipped by safety locks: {', '.join(reasons)}")
        else:
            print(
                "[INFO] No Binance Spot pair met hardened Anomaly Radar thresholds "
                f"(Spot: |1h| >= {SPOT_1H_MOVE_THRESHOLD_PCT}% & vol_spike >= {SPOT_MIN_VOL_SPIKE_RATIO}x & vol >= $20M; "
                f"Perp: |8h-eq| >= {FUNDING_8H_THRESHOLD_PCT}% & [OI >= $2M or Spot >= $10M])."
            )

        if not args.force:
            print("[SKIP] Exiting cleanly without publishing.")
            sys.exit(0)

        # --dry-run --force: prefer a non-cooled Binance Spot candidate to exercise full pipeline
        fresh_spot = [
            c
            for c in scan["spot_1h_ranked"]
            if not is_coin_in_cooldown(
                c["base"], now, state, pub_ctx["recent_24h_published_coins"]
            )
        ]
        fresh_fund = [
            c
            for c in scan["funding_ranked"]
            if not is_coin_in_cooldown(
                c["base"], now, state, pub_ctx["recent_24h_published_coins"]
            )
        ]
        if fresh_spot:
            lead = fresh_spot[0]
            mode = "spot_1h"
        elif fresh_fund:
            lead = fresh_fund[0]
            mode = "perp_funding"
        elif scan["spot_1h_ranked"]:
            lead = scan["spot_1h_ranked"][0]
            mode = "spot_1h"
        elif scan["funding_ranked"]:
            lead = scan["funding_ranked"][0]
            mode = "perp_funding"
        else:
            print("[ERROR] No Binance Spot candidates available even in --force mode.", file=sys.stderr)
            sys.exit(1)
        print(
            f"[DRY-RUN --force] Selected top live Binance Spot candidate for verification: "
            f"{lead['base']} (mode={mode})"
        )

    peer, cashtags = choose_secondary_peer(lead, scan, pub_ctx["recent_12h_tag_sets"])
    enrich_with_intelligence(lead, peer, scan, now)

    regime = resolve_safe_regime(lead)
    seed_str = f"{scan['timestamp_utc'][:13]}:{lead['base']}:{mode}:{regime}"
    template_id = select_template_id(regime, state, now, seed_str)

    post_text = build_discover_post(lead, peer, scan, mode, template_id)
    chart_html = build_anomaly_chart_html(lead, scan, mode)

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
            print("\n=== DRY-RUN ANOMALY RADAR v3.1 PREVIEW ===")
            print(
                f"Lead: {lead['base']} | Peer: {peer['base']} | Mode: {mode} | "
                f"Regime: {regime} | Template: {template_id}"
            )
            print(f"24h Cooldown Coins Detected: {sorted(pub_ctx['recent_24h_published_coins'])}")
            print(f"Orderflow: {json.dumps(lead.get('orderflow') or {})}")
            print(f"Cashtags: {', '.join(cashtags)}")
            print(f"Draft saved: {draft_md_path}")
            print(f"Chart saved: {chart_png_path}")
            print("--- POST TEXT ---")
            print(post_text)
            print("-----------------")
            print("[DRY-RUN COMPLETE] Skipped Binance Square publish, Telegram, and state update.")
            sys.exit(0)

        execute_anomaly_publish(
            lead=lead,
            mode=mode,
            regime=regime,
            template_id=template_id,
            cashtags=cashtags,
            post_text=post_text,
            chart_png_path=chart_png_path,
            state=state,
            state_path=state_path,
            published_dir=os.path.join(REPO_ROOT, "queue", "published"),
            now=now,
            publish_fn=publish_post,
            telegram_fn=send_telegram_alert,
        )
    finally:
        if not args.dry_run:
            shutil.rmtree(os.path.dirname(draft_md_path), ignore_errors=True)


if __name__ == "__main__":
    main()
