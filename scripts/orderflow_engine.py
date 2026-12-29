#!/usr/bin/env python3
"""Spot Orderflow Engine, 48h Rolling OI/Funding History, and Regime Classifier.

100% free pure-Python stdlib module:
  - Fetches 1h klines (limit=24) from Binance Public API (data-api.binance.vision)
    to derive taker buy ratios (24h & 1h), 1h volume spike ratio, 1h price change,
    and 24h range position.
  - Fetches 1d klines (limit=8) for top symbols to detect 7-day high breakouts
    and distance from prior 7-day high.
  - Maintains a compact 48-hour rolling snapshot history in data/market_history.json
    (<150KB) to compute real oi_delta_1h_pct (>=45m) and oi_delta_4h_pct (>=3.5h)
    without ever fabricating missing deltas (returns None when history is short).
  - Classifies objective market regimes (SPOT_LED_BREAKOUT, SHORT_SQUEEZE,
    CROWDED_SHORTS, OVERHEATED_LONGS, DISTRIBUTION_RISK, ACTIVE_ROTATION).
"""

from __future__ import annotations

import concurrent.futures
import datetime
import json
import os
import urllib.parse
import urllib.request
from typing import Any

SPOT_KLINES_URL = "https://data-api.binance.vision/api/v3/klines"
USER_AGENT = "binance-square-bot/1.0 (+https://github.com/tuandatdl/binance-square-bot)"
KLINE_TIMEOUT_SECONDS = 8
MAX_HISTORY_HOURS = 48
MAX_HISTORY_FILE_BYTES = 145_000
MIN_SNAPSHOT_APPEND_MINUTES = 10

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(SCRIPTS_DIR)
DEFAULT_HISTORY_PATH = os.path.join(REPO_ROOT, "data", "market_history.json")


def _to_float(value: Any, default: float | None = None) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _parse_iso_utc(raw: str | None) -> datetime.datetime | None:
    if not raw or not isinstance(raw, str):
        return None
    try:
        dt = datetime.datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc)
    except ValueError:
        return None


def _iso_utc(dt: datetime.datetime) -> str:
    return dt.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fetch_klines(symbol: str, interval: str, limit: int) -> list[list[Any]] | None:
    """Fetch public Binance Vision klines safely; returns None on any transient error."""
    url = (
        f"{SPOT_KLINES_URL}?symbol={urllib.parse.quote(symbol)}"
        f"&interval={urllib.parse.quote(interval)}&limit={int(limit)}"
    )
    req = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=KLINE_TIMEOUT_SECONDS) as resp:
            if getattr(resp, "status", resp.getcode()) != 200:
                return None
            payload = json.loads(resp.read().decode("utf-8"))
        return payload if isinstance(payload, list) and payload else None
    except Exception:
        return None


def _analyze_1h_klines(
    symbol: str, klines: list[list[Any]], now_ms: int
) -> dict[str, Any] | None:
    """Compute taker buy %, volume spike ratio, 1h change, and 24h range position."""
    parsed = []
    for k in klines:
        if not isinstance(k, list) or len(k) < 11:
            continue
        open_ms = int(k[0])
        o = _to_float(k[1])
        h = _to_float(k[2])
        l = _to_float(k[3])
        c = _to_float(k[4])
        qvol = _to_float(k[7])
        tbvol = _to_float(k[10])
        if None in (o, h, l, c, qvol, tbvol) or o <= 0:
            continue
        parsed.append(
            {
                "open_ms": open_ms,
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "qvol": qvol,
                "tbvol": tbvol,
            }
        )
    if not parsed:
        return None

    total_qvol = sum(c["qvol"] for c in parsed)
    total_tbvol = sum(c["tbvol"] for c in parsed)
    avg_1h_qvol = total_qvol / len(parsed) if parsed else 0.0
    taker_buy_pct_24h = (
        round((total_tbvol / total_qvol) * 100.0, 2) if total_qvol > 0 else None
    )

    last_bar = parsed[-1]
    candle_age_min = (now_ms - last_bar["open_ms"]) / 60_000.0
    # Avoid artificially depressed 1h metrics in the first 15 minutes of a fresh hourly bar
    if (
        len(parsed) >= 2
        and candle_age_min < 15.0
        and last_bar["qvol"] < avg_1h_qvol
    ):
        ref_bar = parsed[-2]
    else:
        ref_bar = last_bar

    taker_buy_pct_1h = (
        round((ref_bar["tbvol"] / ref_bar["qvol"]) * 100.0, 2)
        if ref_bar["qvol"] > 0
        else None
    )
    vol_spike_ratio = (
        round(ref_bar["qvol"] / avg_1h_qvol, 2) if avg_1h_qvol > 0 else None
    )
    change_1h_pct = (
        round(((ref_bar["close"] - ref_bar["open"]) / ref_bar["open"]) * 100.0, 2)
        if ref_bar["open"] > 0
        else None
    )

    high_24h = max(c["high"] for c in parsed)
    low_24h = min(c["low"] for c in parsed)
    last_close = last_bar["close"]
    if high_24h > low_24h:
        raw_pos = ((last_close - low_24h) / (high_24h - low_24h)) * 100.0
        range_pos_24h_pct = round(max(0.0, min(100.0, raw_pos)), 1)
    else:
        range_pos_24h_pct = 50.0

    return {
        "symbol": symbol,
        "taker_buy_pct_24h": taker_buy_pct_24h,
        "taker_buy_pct_1h": taker_buy_pct_1h,
        "vol_spike_ratio": vol_spike_ratio,
        "change_1h_pct": change_1h_pct,
        "range_pos_24h_pct": range_pos_24h_pct,
        "is_7d_high_breakout": None,
        "dist_from_7d_high_pct": None,
    }


def _analyze_1d_klines(klines: list[list[Any]]) -> tuple[bool | None, float | None]:
    """Check whether current price broke above the prior 7-day daily high."""
    if not klines or len(klines) < 2:
        return None, None
    prior_highs = []
    for k in klines[:-1]:
        if isinstance(k, list) and len(k) >= 5:
            h = _to_float(k[2])
            if h is not None and h > 0:
                prior_highs.append(h)
    curr = klines[-1]
    if not prior_highs or not isinstance(curr, list) or len(curr) < 5:
        return None, None
    curr_close = _to_float(curr[4])
    if curr_close is None or curr_close <= 0:
        return None, None
    prev_7d_high = max(prior_highs)
    dist_pct = round(((curr_close - prev_7d_high) / prev_7d_high) * 100.0, 2)
    return bool(curr_close >= prev_7d_high), dist_pct


def fetch_spot_orderflow(
    symbols: list[str],
    daily_breakout_symbols: list[str] | None = None,
    max_symbols: int = 14,
    max_daily_symbols: int = 5,
    max_workers: int = 6,
) -> dict[str, dict[str, Any]]:
    """Fetch Spot 1h orderflow (up to max_symbols) and 1d 7-day breakout metrics (up to max_daily_symbols).

    Returns a dict keyed by exact USDT symbol (e.g., 'BTCUSDT' -> {...}).
    """
    dedup_symbols: list[str] = []
    seen: set[str] = set()
    for sym in symbols:
        if not sym or sym in seen:
            continue
        seen.add(sym)
        dedup_symbols.append(sym)
        if len(dedup_symbols) >= max_symbols:
            break

    daily_targets: list[str] = []
    daily_seen: set[str] = set()
    for sym in (daily_breakout_symbols or []):
        if not sym or sym in daily_seen or sym not in seen:
            continue
        daily_seen.add(sym)
        daily_targets.append(sym)
        if len(daily_targets) >= max_daily_symbols:
            break

    now_ms = int(datetime.datetime.now(datetime.timezone.utc).timestamp() * 1000)
    results: dict[str, dict[str, Any]] = {}

    def _job_1h(sym: str) -> tuple[str, dict[str, Any] | None]:
        kl = _fetch_klines(sym, "1h", 24)
        if not kl:
            return sym, None
        return sym, _analyze_1h_klines(sym, kl, now_ms)

    def _job_1d(sym: str) -> tuple[str, tuple[bool | None, float | None]]:
        kl = _fetch_klines(sym, "1d", 8)
        if not kl:
            return sym, (None, None)
        return sym, _analyze_1d_klines(kl)

    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs_1h = [pool.submit(_job_1h, sym) for sym in dedup_symbols]
        futs_1d = [pool.submit(_job_1d, sym) for sym in daily_targets]

        for fut in concurrent.futures.as_completed(futs_1h):
            try:
                sym, metrics = fut.result()
                if metrics:
                    results[sym] = metrics
            except Exception:
                pass

        for fut in concurrent.futures.as_completed(futs_1d):
            try:
                sym, (is_brk, dist_pct) = fut.result()
                if sym in results:
                    results[sym]["is_7d_high_breakout"] = is_brk
                    results[sym]["dist_from_7d_high_pct"] = dist_pct
            except Exception:
                pass

    return results


def load_market_history(history_path: str = DEFAULT_HISTORY_PATH) -> list[dict[str, Any]]:
    """Load rolling 48h snapshots safely; returns [] if missing or malformed."""
    if not os.path.isfile(history_path):
        return []
    try:
        with open(history_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict) and isinstance(data.get("snapshots"), list):
            return [s for s in data["snapshots"] if isinstance(s, dict) and s.get("t")]
    except (OSError, json.JSONDecodeError):
        pass
    return []


def compute_oi_deltas(
    asset: str,
    current_oi: float | None,
    snapshots: list[dict[str, Any]],
    now_utc: datetime.datetime | None = None,
) -> tuple[float | None, float | None]:
    """Compute (oi_delta_1h_pct, oi_delta_4h_pct) from rolling snapshots.

    Uses the most recent snapshot at least 45 minutes old (and <= 4h) for 1h delta,
    and at least 3.5 hours old (and <= 12h) for 4h delta.
    Returns None whenever history is insufficient — NEVER fabricates or zeroes.
    """
    if current_oi is None or current_oi <= 0 or not snapshots:
        return None, None
    now = now_utc or datetime.datetime.now(datetime.timezone.utc)

    best_1h_oi: float | None = None
    best_1h_age: float | None = None
    best_4h_oi: float | None = None
    best_4h_age: float | None = None

    for snap in snapshots:
        snap_dt = _parse_iso_utc(snap.get("t"))
        if snap_dt is None:
            continue
        age_min = (now - snap_dt).total_seconds() / 60.0
        if age_min < 45.0:
            continue
        pairs = snap.get("p")
        if not isinstance(pairs, dict):
            continue
        rec = pairs.get(asset)
        if not isinstance(rec, dict):
            continue
        prev_oi = _to_float(rec.get("oi"))
        if prev_oi is None or prev_oi <= 0:
            continue

        # Closest snapshot with age >= 45m (within 4h window)
        if 45.0 <= age_min <= 240.0:
            if best_1h_age is None or age_min < best_1h_age:
                best_1h_age = age_min
                best_1h_oi = prev_oi

        # Closest snapshot with age >= 3.5h (210m, within 12h window)
        if 210.0 <= age_min <= 720.0:
            if best_4h_age is None or age_min < best_4h_age:
                best_4h_age = age_min
                best_4h_oi = prev_oi

    delta_1h = (
        round(((current_oi - best_1h_oi) / best_1h_oi) * 100.0, 2)
        if best_1h_oi is not None
        else None
    )
    delta_4h = (
        round(((current_oi - best_4h_oi) / best_4h_oi) * 100.0, 2)
        if best_4h_oi is not None
        else None
    )
    return delta_1h, delta_4h


def build_compact_history_entry(
    now_utc: datetime.datetime,
    spot_map: dict[str, dict[str, Any]],
    hl_perps: dict[str, dict[str, Any]],
    extra_assets: list[str] | None = None,
    max_assets: int = 30,
) -> dict[str, Any]:
    """Build a compact snapshot entry (BTC, ETH, SOL, BNB + top Perp OI/funding assets)."""
    selected: list[str] = ["BTC", "ETH", "SOL", "BNB"]
    seen = set(selected)

    if extra_assets:
        for a in extra_assets:
            if a and a not in seen:
                selected.append(a)
                seen.add(a)

    # Top Perp assets by OI + top by |funding|
    perps_by_oi = sorted(
        hl_perps.values(),
        key=lambda x: float(x.get("openInterestUsd") or 0.0),
        reverse=True,
    )
    perps_by_fund = sorted(
        hl_perps.values(),
        key=lambda x: abs(float(x.get("fundingRate8hEquivPercent") or 0.0)),
        reverse=True,
    )
    for item in perps_by_oi[:18] + perps_by_fund[:12]:
        a = item.get("asset", "")
        if a and a not in seen and len(selected) < max_assets:
            selected.append(a)
            seen.add(a)

    pairs_payload: dict[str, dict[str, Any]] = {}
    for asset in selected:
        perp = hl_perps.get(asset)
        sp = spot_map.get(asset) or spot_map.get(f"{asset}USDT")
        px = None
        if isinstance(sp, dict):
            px = _to_float(sp.get("lastPrice", sp.get("price")))
        if px is None and perp:
            px = _to_float(perp.get("markPrice"))
        oi = _to_float(perp.get("openInterestUsd")) if perp else None
        f8 = _to_float(perp.get("fundingRate8hEquivPercent")) if perp else None
        if px is None and oi is None:
            continue
        entry: dict[str, Any] = {}
        if px is not None:
            entry["px"] = round(px, 6) if px < 1 else round(px, 2)
        if oi is not None:
            entry["oi"] = round(oi, 0)
        if f8 is not None:
            entry["f8"] = round(f8, 4)
        pairs_payload[asset] = entry

    return {"t": _iso_utc(now_utc), "p": pairs_payload}


def update_market_history(
    now_utc: datetime.datetime,
    spot_map: dict[str, dict[str, Any]],
    hl_perps: dict[str, dict[str, Any]],
    extra_assets: list[str] | None = None,
    history_path: str = DEFAULT_HISTORY_PATH,
    write: bool = True,
) -> list[dict[str, Any]]:
    """Append compact snapshot, prune entries older than 48h and enforce <150KB size cap."""
    snapshots = load_market_history(history_path)
    cutoff = now_utc - datetime.timedelta(hours=MAX_HISTORY_HOURS)

    pruned: list[dict[str, Any]] = []
    for snap in snapshots:
        dt = _parse_iso_utc(snap.get("t"))
        if dt is not None and dt >= cutoff:
            pruned.append(snap)

    new_entry = build_compact_history_entry(
        now_utc, spot_map, hl_perps, extra_assets=extra_assets
    )

    # Avoid adding duplicate snapshots within 10 minutes
    should_append = True
    if pruned:
        last_dt = _parse_iso_utc(pruned[-1].get("t"))
        if last_dt is not None:
            gap_min = (now_utc - last_dt).total_seconds() / 60.0
            if gap_min < MIN_SNAPSHOT_APPEND_MINUTES:
                pruned[-1] = new_entry
                should_append = False
    if should_append:
        pruned.append(new_entry)

    payload = {
        "updated_at_utc": _iso_utc(now_utc),
        "retention_hours": MAX_HISTORY_HOURS,
        "snapshots": pruned,
    }

    # Guarantee file stays strictly under 150KB
    serialized = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    while len(serialized.encode("utf-8")) > MAX_HISTORY_FILE_BYTES and len(pruned) > 2:
        pruned.pop(0)
        payload["snapshots"] = pruned
        serialized = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)

    if write:
        os.makedirs(os.path.dirname(history_path), exist_ok=True)
        with open(history_path, "w", encoding="utf-8") as fh:
            fh.write(serialized + "\n")

    return pruned


def classify_regime(
    price_change_24h_pct: float | None = None,
    change_1h_pct: float | None = None,
    taker_buy_pct_24h: float | None = None,
    vol_spike_ratio: float | None = None,
    funding_8h_eq_pct: float | None = None,
    perp_oi_usd: float | None = None,
    oi_delta_4h_pct: float | None = None,
) -> str:
    """Classify an asset's objective market regime strictly from live metrics.

    Labels:
      - DISTRIBUTION_RISK: 24h price >= +15% while 24h taker buy < 49%
      - SHORT_SQUEEZE: ALL required -> change_1h >= +2.5%, change_24h > 0,
        vol_spike_ratio >= 1.5, AND (funding_8h_eq <= -0.15% OR oi_delta_4h <= -5%)
      - SPOT_LED_BREAKOUT: change_24h > 0 AND taker_buy_24h >= 55% AND vol_spike_ratio >= 1.8
      - CROWDED_SHORTS: deep negative funding (<= -0.35% with OI >= $1M, OR <= -0.15%
        when price_24h <= 0 or vol_spike_ratio < 1.2) — never mislabeled as SHORT_SQUEEZE
      - OVERHEATED_LONGS: funding_8h_eq >= +0.15% AND perp_oi >= $1M
      - ACTIVE_ROTATION: default objective rotation label
    """
    if (
        price_change_24h_pct is not None
        and price_change_24h_pct >= 15.0
        and taker_buy_pct_24h is not None
        and taker_buy_pct_24h < 49.0
    ):
        return "DISTRIBUTION_RISK"

    is_squeeze_price_and_vol = (
        change_1h_pct is not None
        and change_1h_pct >= 2.5
        and price_change_24h_pct is not None
        and price_change_24h_pct > 0.0
        and vol_spike_ratio is not None
        and vol_spike_ratio >= 1.5
    )
    has_squeeze_catalyst = (
        (funding_8h_eq_pct is not None and funding_8h_eq_pct <= -0.15)
        or (oi_delta_4h_pct is not None and oi_delta_4h_pct <= -5.0)
    )
    if is_squeeze_price_and_vol and has_squeeze_catalyst:
        return "SHORT_SQUEEZE"

    if (
        price_change_24h_pct is not None
        and price_change_24h_pct > 0.0
        and taker_buy_pct_24h is not None
        and taker_buy_pct_24h >= 55.0
        and vol_spike_ratio is not None
        and vol_spike_ratio >= 1.8
    ):
        return "SPOT_LED_BREAKOUT"

    # Deep negative funding without confirmed squeeze momentum/volume -> CROWDED_SHORTS
    weak_or_negative_spot = (
        (price_change_24h_pct is not None and price_change_24h_pct <= 0.0)
        or (vol_spike_ratio is not None and vol_spike_ratio < 1.2)
    )
    if funding_8h_eq_pct is not None:
        if funding_8h_eq_pct <= -0.35 and (
            weak_or_negative_spot or (perp_oi_usd is not None and perp_oi_usd >= 1_000_000.0)
        ):
            return "CROWDED_SHORTS"
        if funding_8h_eq_pct <= -0.15 and weak_or_negative_spot and (
            perp_oi_usd is None or perp_oi_usd >= 1_000_000.0
        ):
            return "CROWDED_SHORTS"

    if (
        funding_8h_eq_pct is not None
        and funding_8h_eq_pct >= 0.15
        and perp_oi_usd is not None
        and perp_oi_usd >= 1_000_000.0
    ):
        return "OVERHEATED_LONGS"

    return "ACTIVE_ROTATION"


def build_asset_orderflow_block(
    base_asset: str,
    spot_symbol: str | None,
    spot_orderflow_map: dict[str, dict[str, Any]],
    snapshots: list[dict[str, Any]],
    now_utc: datetime.datetime,
    price_change_24h_pct: float | None = None,
    funding_8h_eq_pct: float | None = None,
    perp_oi_usd: float | None = None,
) -> dict[str, Any]:
    """Assemble the standardized orderflow block attached to a coin record."""
    of = spot_orderflow_map.get(spot_symbol) if spot_symbol else None
    of = of or {}
    oi_d1h, oi_d4h = compute_oi_deltas(base_asset, perp_oi_usd, snapshots, now_utc)

    taker_24h = of.get("taker_buy_pct_24h")
    taker_1h = of.get("taker_buy_pct_1h")
    vol_spike = of.get("vol_spike_ratio")
    chg_1h = of.get("change_1h_pct")
    range_pos = of.get("range_pos_24h_pct")
    is_brk = of.get("is_7d_high_breakout")
    dist_7d = of.get("dist_from_7d_high_pct")

    regime = classify_regime(
        price_change_24h_pct=price_change_24h_pct,
        change_1h_pct=chg_1h,
        taker_buy_pct_24h=taker_24h,
        vol_spike_ratio=vol_spike,
        funding_8h_eq_pct=funding_8h_eq_pct,
        perp_oi_usd=perp_oi_usd,
        oi_delta_4h_pct=oi_d4h,
    )

    return {
        "taker_buy_pct_24h": taker_24h,
        "taker_buy_pct_1h": taker_1h,
        "vol_spike_ratio": vol_spike,
        "change_1h_pct": chg_1h,
        "range_pos_24h_pct": range_pos,
        "is_7d_high_breakout": is_brk,
        "dist_from_7d_high_pct": dist_7d,
        "oi_delta_1h_pct": oi_d1h,
        "oi_delta_4h_pct": oi_d4h,
        "regime": regime,
    }
