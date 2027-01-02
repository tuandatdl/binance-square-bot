#!/usr/bin/env python3
"""Fixed-Schedule Binance Square Publisher (07:30 Daily Close / 14:30 Futures Pulse / 20:30 US Watchlist).

100% pure-Python stdlib publisher running directly on GitHub Actions ($0, no paid LLM APIs):
  - Reads pre-fetched v3.2 snapshot `data/latest_market_data.json` (Spot, Perps, Orderflow,
    Macro/On-chain, Options) and pairs with its Minimal Swiss Card PNG chart:
      * daily_close   -> 07:30 VN -> data/chart_daily_close.png
      * futures_pulse -> 14:30 VN -> data/chart_futures_pulse.png
      * us_watchlist  -> 20:30 VN -> data/chart_us_watchlist.png
  - Enforces clean 3-$cashtag formula (1 Major + 2 Binance Spot USDT altcoins), avoiding
    non-Binance-Spot tokens (e.g. MNT), 24h lead-altcoin repeats, and 12h 3-tag duplicates.
  - Rotates across 18 audited Discover templates (6 per slot) with 48h anti-repetition
    tracked in `data/schedule_state.json`.
  - Weaves real v3.2 indicators (Taker Buy %, Vol Spike, OI Delta 4h, Fear & Greed,
    Stablecoins 7d, options max pain / DVOL / put-call OI) using strictly neutral labels
    (zero competitor exchange names) and contradiction-free directional copy.
  - Enforces same-slot same-day duplicate lock (`queue/published/YYYY-MM-DD_{0730|1430|2030}_*.md`),
    validates via `scripts/compliance_check.py`, publishes ONCE via `scripts/square_publish.py`
    (zero retries on HTTP 504; clean stop on sensitive-word 20002/20022), archives `.md` + `.png`,
    updates `data/schedule_state.json`, and sends a concise Telegram alert if configured.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from typing import Any, Callable

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(SCRIPTS_DIR)
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

from fetch_market_data import USER_AGENT  # noqa: E402
from square_publish import check_circuit_breaker, publish_post  # noqa: E402

VN_TZ = datetime.timezone(datetime.timedelta(hours=7))

SLOT_CONFIG: dict[str, dict[str, Any]] = {
    "daily_close": {
        "time_code": "0730",
        "chart_file": "chart_daily_close.png",
        "label": "07:30 Daily Close",
        "template_ids": ["dc_1", "dc_2", "dc_3", "dc_4", "dc_5", "dc_6"],
    },
    "futures_pulse": {
        "time_code": "1430",
        "chart_file": "chart_futures_pulse.png",
        "label": "14:30 Futures Pulse",
        "template_ids": ["fp_1", "fp_2", "fp_3", "fp_4", "fp_5", "fp_6"],
    },
    "us_watchlist": {
        "time_code": "2030",
        "chart_file": "chart_us_watchlist.png",
        "label": "20:30 US Watchlist",
        "template_ids": ["us_1", "us_2", "us_3", "us_4", "us_5", "us_6"],
    },
}

MIN_POST_CHARS = 350
MAX_POST_CHARS = 600
LEAD_COOLDOWN_HOURS = 24
DUPLICATE_SET_WINDOW_HOURS = 12
TEMPLATE_COOLDOWN_HOURS = 48

CASHTAG_BASE_RE = re.compile(r"^[A-Z]{2,10}$")
CASHTAG_IN_TEXT_RE = re.compile(r"(?<![A-Za-z0-9])\$[A-Z]{2,10}\b")
PUBLISHED_AT_RE = re.compile(r"^Published-At-UTC:\s*(\S+)\s*$", re.MULTILINE)

MAJOR_BASES = {"BTC", "ETH", "SOL", "BNB"}
PREFERRED_MAJORS = ("BTC", "ETH", "SOL")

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

# Known non-Binance-Spot tokens defensively excluded even if injected into snapshot JSON
EXCLUDED_NON_BINANCE_SPOT = {
    "MNT",
    "HYPE",
    "PURR",
    "JEFF",
    "KPEPE",
    "KSHIB",
    "KBONK",
    "KFLOKI",
    "KLUNC",
    "KNEIRO",
}

EXCLUDED_BASES = EXCLUDED_STABLECOIN_BASES | EXCLUDED_WRAPPED_BASES | EXCLUDED_NON_BINANCE_SPOT

FORBIDDEN_COMPETITOR_TERMS = (
    "deribit",
    "polymarket",
    "hyperliquid",
    "bybit",
    "okx",
    "coinbase",
    "kraken",
    "bitget",
    "kucoin",
    "gate.io",
    "mexc",
    "defillama",
)

VOLUME_SURGE_PHRASES = (
    "surging",
    "rising volume",
    "expanding volume",
    "volume surge",
    "spiking volume",
    "breakout volume",
)

# Micro / derived metrics kept on PNG charts ONLY — excluded from Square text captions
# to avoid AI Fact-Check unverifiable-metric warnings.
FORBIDDEN_FACTCHECK_PHRASES = (
    "taker buy",
    "hourly pace",
    "hourly volume",
    "stablecoin supply",
    "stablecoins 7d",
    "4h oi",
    "4h perp oi",
    "1h oi",
    "1h perp oi",
    "oi delta",
    "oi shifted",
)
HOURLY_PACE_RE = re.compile(r"\b\d+(?:\.\d+)?x\s+hourly\b", re.IGNORECASE)
OI_DELTA_RE = re.compile(r"\b[+-]?\d+(?:\.\d+)?%\s*(?:1h|4h)\s*(?:perp\s+)?oi\b", re.IGNORECASE)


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


def resolve_slot(slot_arg: str, now_utc: datetime.datetime) -> str:
    """Resolve explicit slot or map Vietnam (UTC+7) hour to fixed slot:
    05:00-11:59 -> daily_close, 12:00-17:59 -> futures_pulse, 18:00-04:59 -> us_watchlist.
    """
    if slot_arg in SLOT_CONFIG:
        return slot_arg
    if slot_arg != "auto":
        raise ValueError(f"Unsupported slot: {slot_arg}")
    vn_hour = now_utc.astimezone(VN_TZ).hour
    if 5 <= vn_hour <= 11:
        return "daily_close"
    if 12 <= vn_hour <= 17:
        return "futures_pulse"
    return "us_watchlist"


def is_valid_altcoin_base(base: str) -> bool:
    return (
        bool(CASHTAG_BASE_RE.fullmatch(base))
        and base not in MAJOR_BASES
        and base not in EXCLUDED_BASES
    )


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


def format_funding_1h(value: float | None) -> str:
    if value is None:
        return "N/A"
    v = float(value)
    sign = "+" if v > 0 else ""
    return f"{sign}{v:.3f}%/1h"


def format_max_pain_price(price: float | None) -> str:
    if price is None:
        return "N/A"
    p = float(price)
    if p >= 1000 and p % 1000 == 0:
        return f"${int(p // 1000)}K"
    return format_price(p)


def load_schedule_state(state_path: str) -> dict[str, Any]:
    default_state: dict[str, Any] = {
        "updated_at_utc": None,
        "template_history": [],
        "lead_history": [],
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

    data.setdefault("updated_at_utc", None)
    data.setdefault("template_history", [])
    data.setdefault("lead_history", [])
    data.setdefault("history", [])
    return data


def save_schedule_state(state_path: str, state: dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(state_path)), exist_ok=True)
    with open(state_path, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


def find_existing_slot_post(
    published_dir: str,
    date_vn: str,
    slot: str,
) -> str | None:
    """Return existing published filename if today's VN slot was already published.

    Matches `YYYY-MM-DD_{0730|1430|2030}_*.md` (covering both `us_watchlist` and
    legacy `us_session_watchlist` filenames).
    """
    if not os.path.isdir(published_dir):
        return None
    time_code = SLOT_CONFIG[slot]["time_code"]
    prefix = f"{date_vn}_{time_code}_"
    for entry in sorted(os.listdir(published_dir)):
        if entry.startswith(prefix) and entry.endswith(".md"):
            return os.path.join(published_dir, entry)
    return None


def extract_lead_altcoins_from_post(text: str, filename: str = "") -> set[str]:
    """Extract the lead altcoin(s) from a published post body/filename."""
    leads: set[str] = set()
    base_name = os.path.basename(filename)
    if base_name.startswith("anomaly_") and base_name.endswith(".md"):
        parts = base_name[:-3].split("_")
        if len(parts) >= 4 and parts[-1].isalpha():
            sym = parts[-1].upper()
            if sym not in MAJOR_BASES:
                leads.add(sym)

    body = text.split("\n---", 1)[0].strip()
    if not body:
        return leads

    all_tags = [t[1:] for t in CASHTAG_IN_TEXT_RE.findall(body)]
    for sym in all_tags:
        if sym not in MAJOR_BASES:
            leads.add(sym)
            break
    return leads


def get_file_publish_time(path: str, repo_root: str = REPO_ROOT) -> datetime.datetime | None:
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
            cwd=repo_root,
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


def scan_recent_posts(
    now_utc: datetime.datetime,
    published_dir: str,
    pending_dir: str | None = None,
    state: dict[str, Any] | None = None,
    repo_root: str = REPO_ROOT,
) -> dict[str, Any]:
    """Scan queue/published/ (24h lead altcoins + 12h 3-tag sets) and queue/pending/ (12h sets)."""
    recent_24h_leads: set[str] = set()
    recent_12h_sets: list[set[str]] = []

    if state:
        cutoff_24h = now_utc - datetime.timedelta(hours=LEAD_COOLDOWN_HOURS)
        for entry in state.get("lead_history") or []:
            if not isinstance(entry, dict):
                continue
            coin = str(entry.get("coin") or "").upper()
            ts = parse_iso_utc(entry.get("used_at_utc"))
            if coin and ts and ts >= cutoff_24h:
                recent_24h_leads.add(coin)

    scan_dirs: list[tuple[str, bool]] = [(published_dir, True)]
    if pending_dir:
        scan_dirs.append((pending_dir, False))

    for qdir, is_published in scan_dirs:
        if not qdir or not os.path.isdir(qdir):
            continue
        for entry in sorted(os.listdir(qdir)):
            if not entry.endswith(".md"):
                continue
            full_path = os.path.join(qdir, entry)
            if not os.path.isfile(full_path):
                continue

            pub_dt = get_file_publish_time(full_path, repo_root=repo_root)
            age_hours = (
                (now_utc - pub_dt).total_seconds() / 3600.0
                if pub_dt is not None
                else 999.0
            )
            try:
                mtime_dt = datetime.datetime.fromtimestamp(
                    os.path.getmtime(full_path), tz=datetime.timezone.utc
                )
                mtime_age_hours = (now_utc - mtime_dt).total_seconds() / 3600.0
            except OSError:
                mtime_age_hours = 999.0

            within_12h = (
                age_hours <= DUPLICATE_SET_WINDOW_HOURS
                or mtime_age_hours <= DUPLICATE_SET_WINDOW_HOURS
            )
            within_24h = age_hours <= LEAD_COOLDOWN_HOURS

            if not (within_12h or (is_published and within_24h)):
                continue

            try:
                with open(full_path, "r", encoding="utf-8") as fh:
                    content = fh.read()
            except OSError:
                continue

            if within_12h:
                tags = set(CASHTAG_IN_TEXT_RE.findall(content))
                if tags:
                    recent_12h_sets.append(tags)

            if is_published and within_24h:
                recent_24h_leads.update(extract_lead_altcoins_from_post(content, entry))

    return {
        "recent_24h_leads": recent_24h_leads,
        "recent_12h_sets": recent_12h_sets,
    }


def _normalize_major(item: dict[str, Any]) -> dict[str, Any]:
    sym = str(item.get("symbol") or "")
    base = sym[:-4] if sym.endswith("USDT") else sym
    return {
        "base": base,
        "symbol": sym,
        "price": item.get("price"),
        "change_24h_pct": item.get("priceChangePercent"),
        "quote_vol_24h": item.get("quoteVolume"),
        "funding_1h_pct": item.get("lastFundingRatePercent"),
        "funding_8h_eq_pct": item.get("fundingRate8hEquivPercent"),
        "open_interest_usd": item.get("openInterestUsd"),
        "orderflow": item.get("orderflow") or {},
    }


def _normalize_spot_alt(item: dict[str, Any]) -> dict[str, Any] | None:
    sym = str(item.get("symbol") or "")
    if not sym.endswith("USDT"):
        return None
    base = sym[:-4].upper()
    if not is_valid_altcoin_base(base):
        return None
    return {
        "base": base,
        "symbol": sym,
        "source": "spot",
        "price": item.get("price"),
        "change_24h_pct": item.get("priceChangePercent"),
        "quote_vol_24h": item.get("quoteVolume"),
        "funding_1h_pct": None,
        "funding_8h_eq_pct": None,
        "open_interest_usd": None,
        "orderflow": item.get("orderflow") or {},
    }


def _normalize_futures_alt(
    item: dict[str, Any],
    spot_map: dict[str, dict[str, Any]],
    binance_spot_bases: set[str] | None = None,
) -> dict[str, Any] | None:
    base = str(item.get("asset") or "").upper()
    if not is_valid_altcoin_base(base):
        return None

    # Strict Binance Spot USDT eligibility check:
    # 1. If explicit binance_spot_bases set is provided, require membership.
    # 2. Otherwise require presence in spot_map OR Binance Spot kline orderflow (taker_buy_pct_24h).
    of = item.get("orderflow") or {}
    if binance_spot_bases is not None:
        if base not in binance_spot_bases:
            return None
    else:
        has_binance_spot_of = of.get("taker_buy_pct_24h") is not None
        if base not in spot_map and not has_binance_spot_of:
            return None

    spot_rec = spot_map.get(base) or {}
    return {
        "base": base,
        "symbol": f"{base}USDT",
        "source": "futures",
        "price": spot_rec.get("price") if spot_rec.get("price") is not None else item.get("markPrice"),
        "change_24h_pct": spot_rec.get("change_24h_pct"),
        "quote_vol_24h": spot_rec.get("quote_vol_24h"),
        "perp_vol_24h": item.get("quoteVolume"),
        "funding_1h_pct": item.get("lastFundingRatePercent"),
        "funding_8h_eq_pct": item.get("fundingRate8hEquivPercent"),
        "open_interest_usd": item.get("openInterestUsd"),
        "orderflow": of if of else (spot_rec.get("orderflow") or {}),
    }


def select_cashtag_trio(
    slot: str,
    market_data: dict[str, Any],
    recent_24h_leads: set[str],
    recent_12h_sets: list[set[str]],
    binance_spot_bases: set[str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Select clean (major, alt1, alt2) strictly on Binance Spot USDT.

    Avoids repeating any recent 24h lead altcoin as alt1 (and prefers fresh alt2)
    and guarantees the 3-$cashtag set does not collide with recent 12h posts.
    """
    majors_map: dict[str, dict[str, Any]] = {}
    for m in market_data.get("major_pairs") or []:
        norm = _normalize_major(m)
        if norm["base"] in MAJOR_BASES:
            majors_map[norm["base"]] = norm
    if not majors_map:
        raise RuntimeError("No major pairs found in market snapshot.")

    spot_alts: list[dict[str, Any]] = []
    spot_map: dict[str, dict[str, Any]] = {}
    for item in market_data.get("top_spot_movers") or []:
        norm = _normalize_spot_alt(item)
        if norm is None:
            continue
        if binance_spot_bases is not None and norm["base"] not in binance_spot_bases:
            continue
        if norm["base"] not in spot_map:
            spot_map[norm["base"]] = norm
            spot_alts.append(norm)

    futures_alts: list[dict[str, Any]] = []
    futures_map: dict[str, dict[str, Any]] = {}
    for item in market_data.get("top_futures_funding") or []:
        norm = _normalize_futures_alt(item, spot_map, binance_spot_bases=binance_spot_bases)
        if norm is None:
            continue
        if norm["base"] not in futures_map:
            futures_map[norm["base"]] = norm
            futures_alts.append(norm)
            # Enrich matching spot alt with funding/OI if present in both
            if norm["base"] in spot_map:
                spot_map[norm["base"]]["funding_1h_pct"] = norm["funding_1h_pct"]
                spot_map[norm["base"]]["funding_8h_eq_pct"] = norm["funding_8h_eq_pct"]
                spot_map[norm["base"]]["open_interest_usd"] = norm["open_interest_usd"]

    # Build slot-ordered candidate pool
    if slot == "daily_close":
        primary = sorted(
            spot_alts,
            key=lambda x: abs(float(x.get("change_24h_pct") or 0.0)),
            reverse=True,
        )
        secondary = futures_alts
    elif slot == "futures_pulse":
        primary = sorted(
            futures_alts,
            key=lambda x: (
                abs(float(x.get("funding_8h_eq_pct") or 0.0)),
                float(x.get("open_interest_usd") or 0.0),
            ),
            reverse=True,
        )
        secondary = spot_alts
    else:  # us_watchlist
        primary = sorted(
            spot_alts,
            key=lambda x: float(x.get("quote_vol_24h") or 0.0),
            reverse=True,
        )
        secondary = futures_alts

    pool: list[dict[str, Any]] = []
    seen_bases: set[str] = set()
    for rec in primary + secondary:
        if rec["base"] not in seen_bases:
            seen_bases.add(rec["base"])
            pool.append(rec)

    if len(pool) < 2:
        raise RuntimeError(
            f"Insufficient Binance Spot USDT altcoin candidates ({len(pool)}) for slot {slot}."
        )

    ordered_majors = [majors_map[m] for m in PREFERRED_MAJORS if m in majors_map]
    if not ordered_majors:
        ordered_majors = list(majors_map.values())

    def _is_12h_dup(maj_base: str, a1_base: str, a2_base: str) -> bool:
        tag_set = {f"${maj_base}", f"${a1_base}", f"${a2_base}"}
        return tag_set in recent_12h_sets

    # Pass 1: Preferred major (BTC), BOTH alt1 and alt2 fresh (not in 24h leads), no 12h dup
    btc_major = ordered_majors[0]
    for i, a1 in enumerate(pool):
        if a1["base"] in recent_24h_leads:
            continue
        for j, a2 in enumerate(pool):
            if i == j or a2["base"] in recent_24h_leads:
                continue
            if not _is_12h_dup(btc_major["base"], a1["base"], a2["base"]):
                return btc_major, a1, a2

    # Pass 2: Preferred major (BTC), alt1 fresh (not in 24h leads), any distinct alt2, no 12h dup
    for i, a1 in enumerate(pool):
        if a1["base"] in recent_24h_leads:
            continue
        for j, a2 in enumerate(pool):
            if i == j:
                continue
            if not _is_12h_dup(btc_major["base"], a1["base"], a2["base"]):
                return btc_major, a1, a2

    # Pass 3: Alternate major (ETH/SOL), alt1 fresh, no 12h dup
    for maj in ordered_majors[1:]:
        for i, a1 in enumerate(pool):
            if a1["base"] in recent_24h_leads:
                continue
            for j, a2 in enumerate(pool):
                if i == j:
                    continue
                if not _is_12h_dup(maj["base"], a1["base"], a2["base"]):
                    return maj, a1, a2

    # Pass 4: Fallback if every candidate is in 24h cooldown — still avoid 12h duplicate set
    for maj in ordered_majors:
        for i, a1 in enumerate(pool):
            for j, a2 in enumerate(pool):
                if i == j:
                    continue
                if not _is_12h_dup(maj["base"], a1["base"], a2["base"]):
                    return maj, a1, a2

    raise RuntimeError("Unable to select a non-duplicate 3-cashtag trio.")


def select_template_id(
    slot: str,
    state: dict[str, Any],
    now_utc: datetime.datetime,
    seed_str: str,
) -> str:
    """Pick a slot template ID not used in the last 48 hours."""
    candidates = list(SLOT_CONFIG[slot]["template_ids"])
    cutoff = now_utc - datetime.timedelta(hours=TEMPLATE_COOLDOWN_HOURS)

    recent_used: dict[str, datetime.datetime] = {}
    for entry in state.get("template_history") or []:
        if not isinstance(entry, dict):
            continue
        tid = entry.get("id")
        ts = parse_iso_utc(entry.get("used_at_utc"))
        if tid in candidates and ts and ts >= cutoff:
            if tid not in recent_used or ts > recent_used[tid]:
                recent_used[tid] = ts

    fresh = [tid for tid in candidates if tid not in recent_used]
    if fresh:
        idx = int(hashlib.sha256(seed_str.encode("utf-8")).hexdigest(), 16) % len(fresh)
        return fresh[idx]

    # If all 6 were used in the last 48h, pick least-recently-used
    return min(candidates, key=lambda tid: recent_used.get(tid, cutoff))


def _describe_move(pct: float | None, idx: int = 0) -> str:
    """Direction-aware, contradiction-free verb + signed percent."""
    if pct is None:
        return "held steady"
    v = float(pct)
    s = format_pct(v, 1)
    if v >= 10.0:
        verbs = ("climbed", "advanced", "pushed up", "rallied")
        return f"{verbs[idx % len(verbs)]} {s}"
    if v >= 1.5:
        verbs = ("gained", "rose", "edged up", "added")
        return f"{verbs[idx % len(verbs)]} {s}"
    if v > -1.5:
        verbs = ("held near flat at", "stayed tight at", "barely moved at", "traded flat at")
        return f"{verbs[idx % len(verbs)]} {s}"
    if v > -10.0:
        verbs = ("slipped", "eased", "pulled back", "dipped")
        return f"{verbs[idx % len(verbs)]} {s}"
    verbs = ("slid", "dropped", "fell", "pulled back")
    return f"{verbs[idx % len(verbs)]} {s}"


def _describe_major_tone(pct: float | None) -> str:
    if pct is None or abs(float(pct)) < 1.0:
        return "flat"
    return "higher" if float(pct) > 0 else "softer"


def _describe_pair_dispersion(p1: float | None, p2: float | None) -> str:
    if p1 is not None and p2 is not None:
        if p1 > 0 and p2 > 0:
            return "selective altcoin strength"
        if p1 < 0 and p2 < 0:
            return "broad altcoin repricing"
        return "sharp two-way altcoin dispersion"
    return "selective altcoin rotation"


def _can_use_volume_expansion(asset: dict[str, Any]) -> bool:
    of = asset.get("orderflow") or {}
    vspike = of.get("vol_spike_ratio")
    chg = asset.get("change_24h_pct")
    return (
        vspike is not None
        and float(vspike) >= 1.2
        and chg is not None
        and float(chg) > 0.0
    )


def _extract_macro_snippets(macro: dict[str, Any] | None) -> dict[str, str]:
    """Extract only publicly verifiable macro sentiment (Fear & Greed Index)."""
    out = {
        "fg": "",
        "fg_short": "",
    }
    if not isinstance(macro, dict):
        return out

    fg = macro.get("fear_greed") or {}
    if isinstance(fg, dict) and fg.get("value") is not None:
        val = int(fg["value"])
        cls = str(fg.get("classification") or "").strip()
        if cls:
            out["fg"] = f"Fear & Greed sits at {val} ({cls})"
            out["fg_short"] = f"Fear & Greed at {val} ({cls})"
        else:
            out["fg"] = f"Fear & Greed sits at {val}"
            out["fg_short"] = f"Fear & Greed at {val}"

    return out


def _alt_spot_metric(alt: dict[str, Any]) -> str:
    tag = f"${alt['base']}"
    px = format_price(alt.get("price"))
    vol = alt.get("quote_vol_24h")
    oi = alt.get("open_interest_usd")
    if vol is not None:
        return f"{tag} logged {format_compact_usd(vol)} near {px}"
    if oi is not None:
        return f"{tag} holds {format_compact_usd(oi)} perp OI near {px}"
    return f"{tag} trades near {px}"


def _alt_perp_metric(alt: dict[str, Any]) -> str:
    tag = f"${alt['base']}"
    f8 = alt.get("funding_8h_eq_pct")
    oi = alt.get("open_interest_usd")
    px = format_price(alt.get("price"))
    if f8 is not None and oi is not None:
        return f"{tag} sits at {format_funding_8h(f8)} on {format_compact_usd(oi)} OI"
    if oi is not None:
        return f"{tag} holds {format_compact_usd(oi)} perp OI near {px}"
    vol = alt.get("quote_vol_24h")
    return f"{tag} trades near {px} on {format_compact_usd(vol)} spot vol"


def build_scheduled_post(
    slot: str,
    major: dict[str, Any],
    alt1: dict[str, Any],
    alt2: dict[str, Any],
    market_data: dict[str, Any],
    template_id: str,
) -> str:
    """Build a crisp 350-600 char Discover post using only publicly verifiable metrics."""
    m_tag = f"${major['base']}"
    a1_tag = f"${alt1['base']}"
    a2_tag = f"${alt2['base']}"

    m_px = format_price(major.get("price"))
    m_pct = major.get("change_24h_pct")
    m_pct_str = format_pct(m_pct, 1)
    m_vol = format_compact_usd(major.get("quote_vol_24h"))
    m_oi = format_compact_usd(major.get("open_interest_usd"))
    m_f8 = (
        format_funding_8h(major.get("funding_8h_eq_pct"))
        if major.get("funding_8h_eq_pct") is not None
        else "near flat"
    )

    a1_px = format_price(alt1.get("price"))
    a1_pct = alt1.get("change_24h_pct")
    a2_pct = alt2.get("change_24h_pct")
    a1_vol = format_compact_usd(alt1.get("quote_vol_24h"))
    a2_vol = format_compact_usd(alt2.get("quote_vol_24h"))

    macro = _extract_macro_snippets(market_data.get("macro_onchain"))
    fg_clause = f" while {macro['fg']}" if macro["fg"] else ""
    fg_short_clause = f" with {macro['fg_short']}" if macro["fg_short"] else ""
    fg_and_clause = f" and {macro['fg_short']}" if macro["fg_short"] else ""

    dispersion = _describe_pair_dispersion(a1_pct, a2_pct)
    m_tone = _describe_major_tone(m_pct)

    # Qualitative momentum / rotation read gated against internal vol_spike & 24h direction
    if _can_use_volume_expansion(alt1):
        spot_mech_base = (
            "Elevated spot turnover alongside calm majors points to selective capital rotation "
            "into liquid mid-caps rather than thin-book leverage."
        )
    elif a1_pct is not None and a2_pct is not None and ((a1_pct < 0) != (a2_pct < 0)):
        spot_mech_base = (
            "Diverging eight-figure moves point to selective capital rotation across mid-caps "
            "rather than a broad directional sweep."
        )
    elif a1_pct is not None and a1_pct < 0:
        spot_mech_base = (
            "Active two-way spot turnover during a pullback tests whether bids absorb supply "
            "around key levels while majors stay measured."
        )
    else:
        spot_mech_base = (
            "Steady multi-million spot turnover reflects selective capital rotation into liquid "
            "mid-caps rather than crowded leverage chasing."
        )

    # Direction-safe funding context for futures_pulse
    a1_f8_val = float(alt1.get("funding_8h_eq_pct") or 0.0)
    a1_f8_str = format_funding_8h(alt1.get("funding_8h_eq_pct"))
    if a1_f8_val < 0:
        crowd_side = "shorts"
        funding_adj = "negative"
        carry_side = "downside"
        unwind_verb = "short-cover unwind"
        stay_side = "shorts hold through carry"
        spot_validation_need = "without matching spot weakness"
    elif a1_f8_val > 0:
        crowd_side = "longs"
        funding_adj = "positive"
        carry_side = "upside"
        unwind_verb = "long-leverage flush"
        stay_side = "longs absorb carry"
        spot_validation_need = "without fresh spot demand"
    else:
        crowd_side = "perp traders"
        funding_adj = "neutral"
        carry_side = "two-way"
        unwind_verb = "positioning shift"
        stay_side = "rates stay balanced"
        spot_validation_need = "without clear spot follow-through"

    a1_spot_s = _alt_spot_metric(alt1)
    a2_spot_s = _alt_spot_metric(alt2)
    a1_perp_s = _alt_perp_metric(alt1)
    a2_perp_s = _alt_perp_metric(alt2)

    m_name = "Bitcoin" if major["base"] == "BTC" else ("Ethereum" if major["base"] == "ETH" else major["base"])
    a1_move_0 = _describe_move(a1_pct, 0)
    a1_move_1 = _describe_move(a1_pct, 1)
    a1_move_2 = _describe_move(a1_pct, 2)
    a2_move_0 = _describe_move(a2_pct, 0)
    a2_move_1 = _describe_move(a2_pct, 1)
    m_move_0 = _describe_move(m_pct, 0)
    m_move_1 = _describe_move(m_pct, 1)

    if slot == "daily_close":
        templates: dict[str, tuple[str, str, str, str]] = {
            "dc_1": (
                f"{m_tag} {m_move_0} at the daily close while {a1_tag} {a1_move_0} and {a2_tag} {a2_move_1} in {dispersion}.",
                f"{m_name} closed near {m_px} on {m_vol} Binance Spot volume{fg_clause}. Below majors, {a1_spot_s}, while {a2_spot_s}.",
                spot_mech_base,
                f"Does rotation stick in {a1_tag} and {a2_tag}, or fade if {m_tag} loses {m_px}? NFA.",
            ),
            "dc_2": (
                f"At the daily close, {a1_tag} {a1_move_1} and {a2_tag} {a2_move_0} while {m_tag} {m_move_1} near {m_px}.",
                f"{m_name} logged {m_vol} in Binance Spot turnover with {m_f8} funding across {m_oi} perp OI{fg_and_clause}. In mid-caps, {a1_spot_s} and {a2_spot_s}.",
                "Calm major funding paired with active altcoin turnover shows selective capital rotation instead of broad leverage chasing.",
                f"Are {a1_tag} and {a2_tag} setting the next session tone, or just noise around {m_tag}? NFA.",
            ),
            "dc_3": (
                f"{a1_tag} {a1_move_2} into the daily close as {m_tag} {m_move_0} ({m_px}) and {a2_tag} {a2_move_1}.",
                f"Binance Spot volume on {m_name} reached {m_vol} across {m_oi} perp OI{fg_short_clause}. On the altcoin board, {a1_spot_s}; {a2_spot_s}.",
                spot_mech_base,
                f"Which carries into Asia hours: follow-through in {a1_tag} and {a2_tag}, or mean reversion to {m_tag}? NFA.",
            ),
            "dc_4": (
                f"Two-way flow split the close as {m_tag} {m_move_1} at {m_px}, while {a1_tag} {a1_move_0} and {a2_tag} {a2_move_0}.",
                f"{m_name} held {m_vol} in Binance Spot volume and {m_oi} perp OI{fg_clause}. Mid-cap liquidity stayed active as {a1_spot_s} and {a2_spot_s}.",
                "Active spot turnover against restrained major price action points to selective positioning around single-name catalysts.",
                f"Watching {a1_tag} and {a2_tag} for continuation near {a1_px}, or waiting on {m_tag} first? NFA.",
            ),
            "dc_5": (
                f"{m_tag} closed {m_tone} ({m_pct_str}) near {m_px}, leaving {a1_tag} ({format_pct(a1_pct, 1)}) and {a2_tag} ({format_pct(a2_pct, 1)}) leading spot flow.",
                f"Across Binance Spot, {m_name} posted {m_vol} with {m_f8} funding{fg_and_clause}. In active alts, {a1_spot_s}, while {a2_spot_s}.",
                spot_mech_base,
                f"Real liquidity rotation into {a1_tag} and {a2_tag}, or brief dispersion while {m_tag} digests {m_px}? NFA.",
            ),
            "dc_6": (
                f"{a1_tag} {a1_move_0} and {a2_tag} {a2_move_1} as spot liquidity diverged at the daily close beside {m_tag} at {m_px}.",
                f"{m_name} traded {m_pct_str} on {m_vol} Binance Spot volume{fg_clause}. Meanwhile, {a1_spot_s} and {a2_spot_s}.",
                "When altcoins draw eight-figure spot turnover while majors keep a measured range, spot depth quickly separates durable bids from brief swings.",
                f"Do {a1_tag} and {a2_tag} hold attention after the close, or cool off with {m_tag}? NFA.",
            ),
        }
    elif slot == "futures_pulse":
        templates = {
            "fp_1": (
                f"{a1_tag} {crowd_side} are paying {a1_f8_str} in market perp funding while {m_tag} stays measured near {m_px}.",
                f"{m_name} carries {m_f8} across {m_oi} perp OI ({m_pct_str} on Binance Spot){fg_short_clause}. Down the curve, {a1_perp_s}, and {a2_perp_s}.",
                f"Skewed {funding_adj} carry in smaller contracts while majors stay balanced signals crowded {carry_side} positioning and two-way basis risk.",
                f"Crowded {unwind_verb} ahead for {a1_tag} and {a2_tag}, or do {stay_side} if {m_tag} drifts? NFA.",
            ),
            "fp_2": (
                f"Derivatives skew widened on {a1_tag} ({a1_f8_str}) even as {m_tag} anchors near {m_px} ({m_pct_str}).",
                f"{m_name} prints {m_f8} on {m_oi} perp OI{fg_clause}. Further out, {a1_perp_s}, while {a2_perp_s}.",
                f"Elevated {funding_adj} market perp funding {spot_validation_need} leaves crowded {crowd_side} exposed to sharp repricing around funding intervals.",
                f"Will {a1_tag} and {a2_tag} reset funding via a {unwind_verb}, or hold the skew with {m_tag}? NFA.",
            ),
            "fp_3": (
                f"{m_tag} perp funding sits calm at {m_f8}, yet {a1_tag} stretched to {a1_f8_str} alongside {a2_tag}.",
                f"{m_name} holds {m_oi} perp OI near {m_px} ({m_vol} Binance Spot vol){fg_short_clause}. In altcoin perps, {a1_perp_s} while {a2_perp_s}.",
                f"Concentrated {funding_adj} carry relative to flat majors highlights crowded {crowd_side} where modest spot flow can move basis fast.",
                f"Fading crowded {crowd_side} on {a1_tag} and {a2_tag}, or respecting momentum while {m_tag} holds {m_px}? NFA.",
            ),
            "fp_4": (
                f"Perp positioning is leaning hard on {a1_tag} ({a1_f8_str}) as {m_tag} trades {m_pct_str} near {m_px}.",
                f"{m_name} logs {m_oi} perp OI with {m_f8} carry{fg_clause}. On the funding board, {a1_perp_s}, and {a2_perp_s}.",
                f"When {funding_adj} market perp funding widens on thinner open interest, carry costs force crowded {crowd_side} to rely on spot follow-through.",
                f"Does spot flow validate {a1_tag} and {a2_tag}, or force a quick reset near {m_tag} levels? NFA.",
            ),
            "fp_5": (
                f"{a1_tag} opened a wide carry gap at {a1_f8_str} market perp funding while {m_tag} holds {m_f8} at {m_px}.",
                f"{m_name} carries {m_oi} perp OI ({m_vol} Binance Spot vol){fg_short_clause}. Meanwhile, {a1_perp_s} and {a2_perp_s}.",
                f"Steep {funding_adj} rates against steady major open interest point to crowded {carry_side} bets rather than calm spot-led price discovery.",
                f"Expecting a {unwind_verb} on {a1_tag} and {a2_tag}, or do {stay_side} alongside {m_tag}? NFA.",
            ),
            "fp_6": (
                f"{a1_tag} funding hit {a1_f8_str} while {a2_tag} also drew active perp flow against {m_tag} near {m_px}.",
                f"{m_name} stays balanced at {m_f8} on {m_oi} perp OI ({m_vol} Binance Spot vol){fg_short_clause}. Below majors, {a1_perp_s}; {a2_perp_s}.",
                f"Persistent {funding_adj} market perp funding against neutral major rates often compresses once spot bids or offers lean into the crowded side.",
                f"Are {a1_tag} and {a2_tag} due for funding mean-reversion, or staying skewed while {m_tag} chops? NFA.",
            ),
        }
    else:  # us_watchlist
        templates = {
            "us_1": (
                f"Ahead of the US open, {a1_tag} ({a1_vol}) and {a2_tag} ({a2_vol}) lead altcoin liquidity while {m_tag} trades {m_pct_str} near {m_px}.",
                f"{m_name} holds {m_vol} in Binance Spot volume and {m_oi} perp OI{fg_clause}. On the watchlist, {a1_spot_s} and {a2_spot_s}.",
                "Concentrated altcoin liquidity ahead of US hours points to selective capital rotation into deeper books rather than illiquid spikes.",
                f"Do {a1_tag} and {a2_tag} hold volume into US hours, or fade if {m_tag} slips below {m_px}? NFA.",
            ),
            "us_2": (
                f"{m_tag} enters US liquidity near {m_px} ({m_pct_str}), while {a1_tag} {a1_move_0} and {a2_tag} {a2_move_1} on top spot volume.",
                f"{m_name} carries {m_vol} Binance Spot turnover across {m_oi} perp OI{fg_short_clause}. Leading mid-caps show {a1_spot_s}; {a2_spot_s}.",
                spot_mech_base,
                f"Will US session flow extend moves in {a1_tag} and {a2_tag}, or rotate back into {m_tag}? NFA.",
            ),
            "us_3": (
                f"Into the US session, {a1_tag} ({format_pct(a1_pct, 1)}) and {a2_tag} ({format_pct(a2_pct, 1)}) hold the deepest altcoin books beside {m_tag}.",
                f"{m_name} sits near {m_px} on {m_vol} Binance Spot volume with {m_f8} funding{fg_and_clause}. In liquid alts, {a1_spot_s}; {a2_spot_s}.",
                "Pairing deep spot turnover with calm major funding highlights deliberate pre-US rotation into liquid tickers over crowded leverage.",
                f"Tracking {a1_tag} and {a2_tag} for US open follow-through, or waiting on {m_tag} direction? NFA.",
            ),
            "us_4": (
                f"Pre-US liquidity is clustering in {a1_tag} ({a1_vol}) and {a2_tag} ({a2_vol}) as {m_tag} holds {m_px}.",
                f"{m_name} printed {m_vol} in Binance Spot turnover and {m_oi} perp OI{fg_clause}. Watchlist leaders: {a1_spot_s}, while {a2_spot_s}.",
                "Deep eight-figure order books give US desks cleaner execution, testing whether earlier session moves attract fresh two-way demand.",
                f"Do US desks build on {a1_tag} and {a2_tag} liquidity, or fade them relative to {m_tag}? NFA.",
            ),
            "us_5": (
                f"{a1_tag} ({a1_vol} vol) and {a2_tag} ({a2_vol} vol) top the pre-US board while {m_tag} {m_move_0} at {m_px}.",
                f"{m_name} anchors at {m_vol} Binance Spot volume with {m_f8} perp funding{fg_and_clause}. Below majors, {a1_spot_s} and {a2_spot_s}.",
                "Active mid-cap turnover alongside measured major flows signals selective capital rotation ahead of peak Wall Street liquidity.",
                f"Which leads the US session: liquid alts like {a1_tag} and {a2_tag}, or a {m_tag} range break? NFA.",
            ),
            "us_6": (
                f"{m_tag} sits near {m_px} before the US bell, while {a1_tag} {a1_move_1} and {a2_tag} {a2_move_0} draw top spot depth.",
                f"{m_name} logged {m_vol} on Binance Spot and {m_oi} perp OI{fg_clause}. Top altcoin liquidity sits in {a1_spot_s}; {a2_spot_s}.",
                "High pre-US turnover in a narrow set of liquid altcoins often sets up sharp continuation or quick mean reversion once US desks open.",
                f"Sticking with {a1_tag} and {a2_tag} into the US open, or staying focused on {m_tag}? NFA.",
            ),
        }

    hook, body, mechanism, question = templates.get(
        template_id, next(iter(templates.values()))
    )
    post = f"{hook}\n\n{body}\n\n{mechanism}\n\n{question}"
    post = _enforce_length_bounds(post, hook, body, mechanism, question, macro)
    return post


def _enforce_length_bounds(
    post: str,
    hook: str,
    body: str,
    mechanism: str,
    question: str,
    macro: dict[str, str],
) -> str:
    """Keep post cleanly within [350, 600] chars without dropping cashtags or NFA."""
    if len(post) > MAX_POST_CHARS:
        # Step 1: Trim secondary clause in mechanism
        short_mech = mechanism.split(",")[0].rstrip(".") + "."
        candidate = f"{hook}\n\n{body}\n\n{short_mech}\n\n{question}"
        if len(candidate) <= MAX_POST_CHARS:
            post = candidate
        else:
            # Step 2: Trim Fear & Greed tail clause from body if needed
            compact_body = re.sub(
                r"\s+(?:while|with)\s+Fear & Greed[^.]*",
                "",
                body,
                flags=re.IGNORECASE,
            )
            candidate2 = f"{hook}\n\n{compact_body}\n\n{short_mech}\n\n{question}"
            post = candidate2

    if len(post) < MIN_POST_CHARS:
        if macro.get("fg") and "fear & greed" not in post.lower():
            extra = f" Sentiment stays guarded as {macro['fg']}."
        else:
            extra = " Two-way spot liquidity remains the key signal into the next session."
        post = f"{hook}\n\n{body}\n\n{mechanism}{extra}\n\n{question}"

    return post.strip()


def audit_post_logic(
    post_text: str,
    major: dict[str, Any],
    alt1: dict[str, Any],
    alt2: dict[str, Any],
) -> list[str]:
    """Audit generated post for 350-600 chars, competitor leaks, AI Fact-Check safety,
    anti-contradiction, cashtags, and A/B + NFA format."""
    issues: list[str] = []
    text = post_text.strip()
    lower = text.lower()

    if not (MIN_POST_CHARS <= len(text) <= MAX_POST_CHARS):
        issues.append(f"Length {len(text)} outside required {MIN_POST_CHARS}-{MAX_POST_CHARS} chars.")

    for term in FORBIDDEN_COMPETITOR_TERMS:
        if term in lower:
            issues.append(f"Competitor platform name leaked: '{term}'.")

    # AI Fact-Check safety: forbid internal / unverifiable micro-metrics in Square text
    for phrase in FORBIDDEN_FACTCHECK_PHRASES:
        if phrase in lower:
            issues.append(f"Unverifiable micro-metric phrase '{phrase}' present in Square caption.")
    if HOURLY_PACE_RE.search(text):
        issues.append("Unverifiable hourly pace multiple (e.g. '0.7x hourly') present in Square caption.")
    if OI_DELTA_RE.search(text):
        issues.append("Unverifiable internal 1h/4h OI delta percentage present in Square caption.")

    # Anti-contradiction check: never claim rising/surging volume unless vol_spike >= 1.2 & 24h > 0
    if not _can_use_volume_expansion(alt1):
        for phrase in VOLUME_SURGE_PHRASES:
            if phrase in lower:
                issues.append(
                    f"Contradictory volume phrase '{phrase}' used when alt1 vol_spike/24h is not expanding."
                )

    if lower.count("binance spot") > 1:
        issues.append("Repeated 'Binance Spot' more than once.")
    if lower.count("market perp funding") > 1:
        issues.append("Repeated 'market perp funding' more than once.")

    # Check primary cashtag in first 8 words of line 1
    first_line = text.splitlines()[0] if text.splitlines() else ""
    first_8 = " ".join(first_line.split()[:8])
    if not CASHTAG_IN_TEXT_RE.search(first_8):
        issues.append("No $cashtag found in first 8 words of hook.")

    # Check 3 unique cashtags (1 Major + 2 Altcoins)
    tags = set(CASHTAG_IN_TEXT_RE.findall(text))
    expected_tags = {f"${major['base']}", f"${alt1['base']}", f"${alt2['base']}"}
    if tags != expected_tags:
        issues.append(f"Cashtag mismatch: got {sorted(tags)}, expected {sorted(expected_tags)}.")

    # Check A/B closing question + NFA
    last_line = text.splitlines()[-1].strip() if text.splitlines() else ""
    if "?" not in last_line or not last_line.endswith(("NFA.", "NFA")):
        issues.append("Closing line must be a question ending with NFA.")

    return issues


def run_compliance_check(draft_md_path: str, repo_root: str = REPO_ROOT) -> tuple[bool, str]:
    proc = subprocess.run(
        [sys.executable, os.path.join(repo_root, "scripts", "compliance_check.py"), draft_md_path],
        cwd=repo_root,
        capture_output=True,
        text=True,
        timeout=30,
    )
    output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    return proc.returncode == 0, output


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


def execute_scheduled_publish(
    *,
    slot: str,
    date_vn: str,
    template_id: str,
    major: dict[str, Any],
    alt1: dict[str, Any],
    alt2: dict[str, Any],
    post_text: str,
    chart_png_path: str,
    state: dict[str, Any],
    state_path: str,
    published_dir: str,
    now_utc: datetime.datetime,
    publish_fn: Callable[..., dict[str, Any]] = publish_post,
    telegram_fn: Callable[[str], bool] | None = send_telegram_alert,
    breaker_path: str | None = None,
) -> dict[str, Any]:
    """Publish once via square_publish (circuit-breaker guarded, 0 retries on 504, clean stop on 20002/20022),
    archive .md + .png to queue/published/, update schedule_state.json, and alert Telegram."""
    cb = check_circuit_breaker(breaker_path=breaker_path, now_utc=now_utc)
    if not cb["allowed"]:
        print(
            f"[CIRCUIT BREAKER] Skipping {slot} publish until {cb['paused_until_utc']}: "
            f"{cb['reason']}. Exiting cleanly without calling API."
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

    result = publish_fn(post_text, image_path=chart_png_path)
    status = result.get("status")

    if result.get("alert_required") and telegram_fn is not None:
        paused_until = result.get("paused_until_utc")
        pause_note = f" until {paused_until}" if paused_until else " for 24h"
        urgent_msg = (
            f"🚨 URGENT: Binance Square Account Restricted ({SLOT_CONFIG[slot]['label']})\n"
            f"Error Code: {result.get('error_code')}\n"
            f"Action: Circuit breaker paused publishing{pause_note}.\n"
            f"Please check Binance Square account status before resuming."
        )
        telegram_fn(urgent_msg)

    if status == "circuit_breaker_open":
        print(
            f"[CIRCUIT BREAKER] Skipped {slot} publish until {result.get('paused_until_utc')}: "
            f"{result.get('reason') or result.get('raw_output', '')}"
        )
        return result

    if status == "sensitive_word_blocked":
        err_code = result.get("error_code")
        print(
            f"[BLOCKED] Binance Square rejected {slot} draft due to sensitive-word policy "
            f"(code {err_code}). Stopping cleanly without retry.",
            file=sys.stderr,
        )
        return result

    if status == "validation_blocked":
        print(
            f"[BLOCKED] Pre-publish shield blocked {slot} draft ({result.get('error_code')}): "
            f"{result.get('raw_output', '')}",
            file=sys.stderr,
        )
        return result

    if status == "account_restricted":
        print(
            f"[CIRCUIT BREAKER] Account restricted on {slot} (code {result.get('error_code')}) — "
            f"paused 24h until {result.get('paused_until_utc')}. Stopping cleanly.",
            file=sys.stderr,
        )
        return result

    if status == "daily_quota_exceeded":
        print(
            f"[CIRCUIT BREAKER] Daily quota exceeded on {slot} (code {result.get('error_code')}) — "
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

    if status == "published_without_id":
        print(
            "[WARN] HTTP 504 / ID unavailable on /content/add — treating as published_without_id "
            "(NOT retrying to prevent duplicate posts)."
        )
    else:
        print(f"[SUCCESS] Published {slot} post -> ID: {post_id} | Link: {post_url}")

    time_code = SLOT_CONFIG[slot]["time_code"]
    slug = f"{date_vn}_{time_code}_{slot}"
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
        f"Slot: {slot} ({template_id})\n"
    )
    with open(dest_md, "w", encoding="utf-8") as fh:
        fh.write(archive_md)
    if chart_png_path and os.path.isfile(chart_png_path):
        shutil.copy2(chart_png_path, dest_png)

    rel_dest = (
        os.path.relpath(dest_md, REPO_ROOT)
        if os.path.abspath(dest_md).startswith(os.path.abspath(REPO_ROOT))
        else dest_md
    )
    print(f"[SUCCESS] Archived to {rel_dest}")

    cashtags = [f"${major['base']}", f"${alt1['base']}", f"${alt2['base']}"]

    # Update template history (48h anti-repetition; prune older than 72h)
    tpl_cutoff = now_utc - datetime.timedelta(hours=72)
    tpl_hist = [
        entry
        for entry in (state.get("template_history") or [])
        if isinstance(entry, dict)
        and (parse_iso_utc(entry.get("used_at_utc")) or now_utc) >= tpl_cutoff
    ]
    tpl_hist.append({"id": template_id, "slot": slot, "used_at_utc": pub_utc})
    state["template_history"] = tpl_hist[-60:]

    # Update lead altcoin history (24h cooldown; prune older than 48h)
    lead_cutoff = now_utc - datetime.timedelta(hours=48)
    lead_hist = [
        entry
        for entry in (state.get("lead_history") or [])
        if isinstance(entry, dict)
        and (parse_iso_utc(entry.get("used_at_utc")) or now_utc) >= lead_cutoff
    ]
    lead_hist.append({"coin": alt1["base"], "slot": slot, "used_at_utc": pub_utc})
    state["lead_history"] = lead_hist[-60:]

    # Append publish history
    hist = state.get("history") or []
    hist.append(
        {
            "published_at_utc": pub_utc,
            "date_vn": date_vn,
            "slot": slot,
            "time_code": time_code,
            "template_id": template_id,
            "cashtags": cashtags,
            "lead_altcoin": alt1["base"],
            "publish_status": status,
            "post_id": post_id,
            "post_url": post_url,
            "archive_file": rel_dest,
        }
    )
    state["history"] = hist[-40:]
    state["updated_at_utc"] = pub_utc
    save_schedule_state(state_path, state)
    print(f"[SUCCESS] Updated schedule state: {state_path}")

    status_note = (
        " (HTTP 504: published_without_id, no retry)"
        if status == "published_without_id"
        else ""
    )
    tg_msg = (
        f"📣 Binance Square {SLOT_CONFIG[slot]['label']} Published{status_note}\n"
        f"Tags: {' '.join(cashtags)} | Template: {template_id}\n"
        f"Link: {post_url}"
    )
    if telegram_fn is not None:
        telegram_fn(tg_msg)

    return {
        **result,
        "archive_md": dest_md,
        "archive_png": dest_png,
        "template_id": template_id,
        "cashtags": cashtags,
    }


def sync_slot_chart(
    *,
    slot: str,
    market_data: dict[str, Any],
    target_png_path: str,
    featured_symbol: str,
    fallback_png_path: str,
    render_chart_fn: Callable[..., str] | None = None,
) -> str:
    """Re-render the slot's Minimal Swiss Card PNG with featured_symbol=alt1 so hero & text match 100%.

    Falls back safely to fallback_png_path if rendering raises any unexpected error.
    """
    try:
        if render_chart_fn is not None:
            rendered = render_chart_fn(
                slot=slot,
                data=market_data,
                out_path=target_png_path,
                featured_symbol=featured_symbol,
            )
            resolved = rendered or target_png_path
        else:
            from generate_chart import render_slot_chart

            resolved = render_slot_chart(
                slot=slot,
                data=market_data,
                out_path=target_png_path,
                featured_symbol=featured_symbol,
            )
        if os.path.isfile(resolved) and os.path.getsize(resolved) > 0:
            print(f"[INFO] Synced {slot} chart hero to ${featured_symbol} -> {resolved}")
            return resolved
        raise RuntimeError(f"Rendered chart file missing or empty: {resolved}")
    except Exception as exc:
        print(
            f"[WARN] Failed to re-render synced chart for {slot} (featured=${featured_symbol}): "
            f"{exc}. Falling back to existing chart: {fallback_png_path}",
            file=sys.stderr,
        )
        return fallback_png_path


def run_scheduled_post(
    *,
    slot_arg: str = "auto",
    dry_run: bool = False,
    data_path: str | None = None,
    state_path: str | None = None,
    published_dir: str | None = None,
    pending_dir: str | None = None,
    charts_dir: str | None = None,
    now_utc: datetime.datetime | None = None,
    publish_fn: Callable[..., dict[str, Any]] = publish_post,
    telegram_fn: Callable[[str], bool] | None = send_telegram_alert,
    binance_spot_bases: set[str] | None = None,
    render_chart_fn: Callable[..., str] | None = None,
    breaker_path: str | None = None,
) -> dict[str, Any]:
    """Orchestrate a complete fixed-slot run (safe duplicate check -> copy -> chart sync -> compliance -> publish)."""
    now = now_utc or utc_now()
    slot = resolve_slot(slot_arg, now)
    now_vn = now.astimezone(VN_TZ)
    date_vn = now_vn.strftime("%Y-%m-%d")

    data_file = data_path or os.path.join(REPO_ROOT, "data", "latest_market_data.json")
    state_file = state_path or os.path.join(REPO_ROOT, "data", "schedule_state.json")
    pub_dir = published_dir or os.path.join(REPO_ROOT, "queue", "published")
    pend_dir = pending_dir or os.path.join(REPO_ROOT, "queue", "pending")
    chart_dir = charts_dir or os.path.join(REPO_ROOT, "data")
    chart_png = os.path.join(chart_dir, SLOT_CONFIG[slot]["chart_file"])

    # 1. Duplicate same-slot guard for today (VN date)
    existing = find_existing_slot_post(pub_dir, date_vn, slot)
    if existing:
        if not dry_run:
            print(
                f"[SKIP] Slot '{slot}' for {date_vn} (VN) already published: {existing}. Exiting cleanly."
            )
            return {"action": "skipped_duplicate_slot", "existing": existing, "slot": slot}
        print(
            f"[DRY-RUN NOTE] Slot '{slot}' for {date_vn} already exists ({existing}); continuing preview."
        )

    # 1b. Circuit breaker pre-check before live work/publish
    if not dry_run:
        cb = check_circuit_breaker(breaker_path=breaker_path, now_utc=now)
        if not cb["allowed"]:
            print(
                f"[CIRCUIT BREAKER] Skipping slot '{slot}' until {cb['paused_until_utc']}: "
                f"{cb['reason']}. Exiting cleanly."
            )
            return {
                "action": "circuit_breaker_open",
                "slot": slot,
                "status": "circuit_breaker_open",
                "published": False,
                "paused_until_utc": cb["paused_until_utc"],
                "reason": cb["reason"],
            }

    # 2. Load market data & verify chart exists
    if not os.path.isfile(data_file):
        raise FileNotFoundError(f"Market data snapshot not found: {data_file}")
    with open(data_file, "r", encoding="utf-8") as fh:
        market_data = json.load(fh)

    if not os.path.isfile(chart_png) or os.path.getsize(chart_png) == 0:
        raise FileNotFoundError(f"Paired chart PNG missing or empty: {chart_png}")

    # 3. Scan recent posts & state for 24h lead cooldown, 12h duplicate set, and 48h template rotation
    state = load_schedule_state(state_file)
    recent_ctx = scan_recent_posts(
        now,
        published_dir=pub_dir,
        pending_dir=pend_dir,
        state=state,
    )

    major, alt1, alt2 = select_cashtag_trio(
        slot=slot,
        market_data=market_data,
        recent_24h_leads=recent_ctx["recent_24h_leads"],
        recent_12h_sets=recent_ctx["recent_12h_sets"],
        binance_spot_bases=binance_spot_bases,
    )

    # 3b. Re-render paired Swiss Card PNG synced to alt1 (safe fallback to existing chart_png on error)
    if dry_run:
        logs_dir = os.path.join(REPO_ROOT, "logs")
        os.makedirs(logs_dir, exist_ok=True)
        target_chart_png = os.path.join(logs_dir, f"scheduled_dry_run_{slot}.png")
    else:
        target_chart_png = chart_png

    active_chart_png = sync_slot_chart(
        slot=slot,
        market_data=market_data,
        target_png_path=target_chart_png,
        featured_symbol=alt1["base"],
        fallback_png_path=chart_png,
        render_chart_fn=render_chart_fn,
    )

    seed_str = f"{date_vn}:{slot}:{major['base']}:{alt1['base']}:{alt2['base']}"
    template_id = select_template_id(slot, state, now, seed_str)
    post_text = build_scheduled_post(slot, major, alt1, alt2, market_data, template_id)

    # 4. Internal logic / anti-contradiction / competitor leak audit
    audit_issues = audit_post_logic(post_text, major, alt1, alt2)
    if audit_issues:
        for issue in audit_issues:
            print(f"[AUDIT FAIL] {issue}", file=sys.stderr)
        return {
            "action": "audit_failed",
            "slot": slot,
            "template_id": template_id,
            "issues": audit_issues,
            "post_text": post_text,
        }

    # 5. Mandatory compliance_check.py validation
    if dry_run:
        logs_dir = os.path.join(REPO_ROOT, "logs")
        os.makedirs(logs_dir, exist_ok=True)
        draft_md = os.path.join(logs_dir, f"scheduled_dry_run_{slot}.md")
        cleanup_dir = None
    else:
        cleanup_dir = tempfile.mkdtemp(prefix=f"scheduled_{slot}_")
        draft_md = os.path.join(cleanup_dir, f"{date_vn}_{SLOT_CONFIG[slot]['time_code']}_{slot}.md")

    try:
        with open(draft_md, "w", encoding="utf-8") as fh:
            fh.write(post_text.strip() + "\n")

        passed, compliance_output = run_compliance_check(draft_md)
        print(compliance_output)
        if not passed:
            print(
                f"[ABORT] Compliance check failed for slot '{slot}' — stopping safely without publishing.",
                file=sys.stderr,
            )
            return {
                "action": "compliance_failed",
                "slot": slot,
                "template_id": template_id,
                "compliance_output": compliance_output,
                "post_text": post_text,
            }

        if dry_run:
            print(f"\n=== DRY-RUN SCHEDULED POST PREVIEW ({SLOT_CONFIG[slot]['label']}) ===")
            print(
                f"Date VN: {date_vn} | Slot: {slot} | Template: {template_id} | "
                f"Chars: {len(post_text)}"
            )
            print(
                f"Cashtags: ${major['base']}, ${alt1['base']}, ${alt2['base']} | "
                f"Chart: {active_chart_png} (Hero synced: ${alt1['base']})"
            )
            print(f"24h Lead Cooldown Detected: {sorted(recent_ctx['recent_24h_leads'])}")
            print(f"Preview saved: {draft_md}")
            print("--- POST TEXT ---")
            print(post_text)
            print("-----------------")
            print("[DRY-RUN COMPLETE] Skipped publish, archive, Telegram, and state update.")
            return {
                "action": "dry_run_passed",
                "slot": slot,
                "template_id": template_id,
                "cashtags": [f"${major['base']}", f"${alt1['base']}", f"${alt2['base']}"],
                "featured_symbol": alt1["base"],
                "chart_png": active_chart_png,
                "draft_md": draft_md,
                "post_text": post_text,
                "compliance_passed": True,
            }

        pub_res = execute_scheduled_publish(
            slot=slot,
            date_vn=date_vn,
            template_id=template_id,
            major=major,
            alt1=alt1,
            alt2=alt2,
            post_text=post_text,
            chart_png_path=active_chart_png,
            state=state,
            state_path=state_file,
            published_dir=pub_dir,
            now_utc=now,
            publish_fn=publish_fn,
            telegram_fn=telegram_fn,
            breaker_path=breaker_path,
        )
        return {
            "action": pub_res.get("status", "published"),
            "slot": slot,
            "template_id": template_id,
            "featured_symbol": alt1["base"],
            **pub_res,
        }
    finally:
        if cleanup_dir:
            shutil.rmtree(cleanup_dir, ignore_errors=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Fixed-schedule Binance Square publisher (07:30 / 14:30 / 20:30 VN)."
    )
    parser.add_argument(
        "--slot",
        default="auto",
        choices=("auto", "daily_close", "futures_pulse", "us_watchlist"),
        help="Target schedule slot (default: auto by Vietnam time UTC+7).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Generate post and run compliance check without publishing or mutating state.",
    )
    args = parser.parse_args()

    result = run_scheduled_post(slot_arg=args.slot, dry_run=args.dry_run)
    action = result.get("action")

    if action in (
        "dry_run_passed",
        "published",
        "published_without_id",
        "skipped_duplicate_slot",
        "sensitive_word_blocked",
        "circuit_breaker_open",
        "account_restricted",
        "daily_quota_exceeded",
        "validation_blocked",
    ):
        sys.exit(0)
    if action in ("audit_failed", "compliance_failed"):
        sys.exit(1 if args.dry_run else 0)
    sys.exit(1)


if __name__ == "__main__":
    main()
