#!/usr/bin/env python3
"""Free Public Macro, On-chain, Options, Prediction Markets & Binance Opportunities Module.

100% free ($0), zero API keys, pure Python stdlib. Every source has an 8s timeout
and independent try/except isolation — a failure in any source returns None (or []
for list endpoints) and NEVER crashes the pipeline.

Sources:
  1. DefiLlama Stablecoins (https://stablecoins.llama.fi/stablecoincharts/all)
  2. DefiLlama DEX Volume (https://api.llama.fi/overview/dexs)
  3. Alternative.me Fear & Greed Index (https://api.alternative.me/fng/?limit=2)
  4. Deribit Public Options REST (DVOL, Put/Call OI, Max Pain, 25d IV Skew proxy)
  5. Polymarket Public Gamma API (active high-liquidity Crypto/Fed/Macro/ETF odds)
  6. Binance CMS Announcements (catalogId=48 & catalogId=93) for CreatorPad,
     Write to Earn, Launchpool, and Megadrop opportunities.
"""

from __future__ import annotations

import collections
import csv
import datetime
from html.parser import HTMLParser
import io
import json
import re
import urllib.request
import zipfile
from typing import Any

STABLECOINS_URL = "https://stablecoins.llama.fi/stablecoincharts/all"
DEX_VOLUME_URL = (
    "https://api.llama.fi/overview/dexs"
    "?excludeTotalDataChart=true&excludeTotalDataChartBreakdown=true"
)
FEAR_GREED_URL = "https://api.alternative.me/fng/?limit=2"

DERIBIT_API_BASE = "https://www.deribit.com/api/v2/public"
DERIBIT_DVOL_DEADBAND = 0.5

POLYMARKET_GAMMA_URL = (
    "https://gamma-api.polymarket.com/markets"
    "?active=true&closed=false&order=volume24hr&ascending=false&limit=30"
)
POLYMARKET_MIN_TOTAL_VOL_USD = 100_000.0
POLYMARKET_MIN_24H_VOL_USD = 25_000.0
POLYMARKET_TOPIC_RE = re.compile(
    r"\b(?:bitcoin|btc|ethereum|eth|solana|sol|fed|fomc|interest\s+rates?|rate\s+cuts?|etfs?|crypto)\b",
    re.IGNORECASE,
)

BINANCE_CMS_URLS = (
    "https://www.binance.com/bapi/composite/v1/public/cms/article/list/query"
    "?type=1&catalogId=48&pageNo=1&pageSize=12",
    "https://www.binance.com/bapi/composite/v1/public/cms/article/list/query"
    "?type=1&catalogId=93&pageNo=1&pageSize=12",
)

FARSIDE_BTC_ETF_URL = "https://farside.co.uk/btc/"
BINANCE_S3_METRICS_URL_TEMPLATE = (
    "https://data.binance.vision/data/futures/um/daily/metrics/BTCUSDT/"
    "BTCUSDT-metrics-{date_str}.zip"
)

OPPORTUNITY_KEYWORDS = (
    "creatorpad",
    "write to earn",
    "launchpool",
    "megadrop",
)

HTTP_TIMEOUT_SECONDS = 8
USER_AGENT = "binance-square-bot/1.0 (+https://github.com/tuandatdl/binance-square-bot)"


def _get_json(url: str, extra_headers: dict[str, str] | None = None) -> Any | None:
    """Perform a single safe HTTP GET returning parsed JSON or None on any failure."""
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
    }
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_SECONDS) as resp:
            if getattr(resp, "status", resp.getcode()) != 200:
                return None
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def _to_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _sum_usd_map(entry: dict[str, Any]) -> float | None:
    """Extract total circulating stablecoin market cap in USD from a DefiLlama row."""
    usd_map = entry.get("totalCirculatingUSD")
    if isinstance(usd_map, dict) and usd_map:
        vals = [float(v) for v in usd_map.values() if isinstance(v, (int, float))]
        if vals:
            return sum(vals)
    circ = entry.get("totalCirculating")
    if isinstance(circ, dict):
        pegged_usd = _to_float(circ.get("peggedUSD"))
        if pegged_usd is not None:
            return pegged_usd
    return None


def fetch_stablecoin_metrics() -> dict[str, Any] | None:
    """Fetch total stablecoin market cap and 7-day USD / % change from DefiLlama."""
    try:
        rows = _get_json(STABLECOINS_URL)
        if not isinstance(rows, list) or len(rows) < 2:
            return None

        latest = rows[-1]
        if not isinstance(latest, dict):
            return None
        latest_mcap = _sum_usd_map(latest)
        latest_ts = _to_float(latest.get("date"))
        if latest_mcap is None or latest_mcap <= 0:
            return None

        prev_row = None
        if latest_ts is not None:
            target_ts = latest_ts - (7 * 86400)
            best_diff = None
            for row in reversed(rows[:-1]):
                if not isinstance(row, dict):
                    continue
                ts = _to_float(row.get("date"))
                if ts is None:
                    continue
                diff = abs(ts - target_ts)
                if best_diff is None or diff < best_diff:
                    best_diff = diff
                    prev_row = row
                elif ts < target_ts - 2 * 86400:
                    break
        elif len(rows) >= 8:
            prev_row = rows[-8]

        change_usd = None
        change_pct = None
        if isinstance(prev_row, dict):
            prev_mcap = _sum_usd_map(prev_row)
            if prev_mcap is not None and prev_mcap > 0:
                change_usd = round(latest_mcap - prev_mcap, 2)
                change_pct = round(((latest_mcap - prev_mcap) / prev_mcap) * 100.0, 2)

        return {
            "total_mcap_usd": round(latest_mcap, 2),
            "stablecoin_7d_change_usd": change_usd,
            "stablecoin_7d_change_pct": change_pct,
        }
    except Exception:
        return None


def fetch_dex_metrics() -> dict[str, Any] | None:
    """Fetch 24h global DEX volume and 1d % change from DefiLlama."""
    try:
        data = _get_json(DEX_VOLUME_URL)
        if not isinstance(data, dict):
            return None
        vol_24h = _to_float(data.get("total24h"))
        if vol_24h is None or vol_24h <= 0:
            return None
        chg_1d = _to_float(data.get("change_1d"))
        if chg_1d is None:
            prev_24h = _to_float(data.get("total48hto24h"))
            if prev_24h is not None and prev_24h > 0:
                chg_1d = ((vol_24h - prev_24h) / prev_24h) * 100.0
        return {
            "dex_vol_24h_usd": round(vol_24h, 2),
            "dex_vol_change_1d_pct": round(chg_1d, 2) if chg_1d is not None else None,
        }
    except Exception:
        return None


def fetch_fear_greed() -> dict[str, Any] | None:
    """Fetch Crypto Fear & Greed Index (0-100), classification, and 1d delta."""
    try:
        payload = _get_json(FEAR_GREED_URL)
        if not isinstance(payload, dict):
            return None
        entries = payload.get("data")
        if not isinstance(entries, list) or not entries:
            return None
        latest = entries[0]
        if not isinstance(latest, dict):
            return None
        val = int(float(latest["value"]))
        classification = str(latest.get("value_classification") or "").strip() or None
        delta_1d = None
        if len(entries) >= 2 and isinstance(entries[1], dict) and entries[1].get("value") is not None:
            prev_val = int(float(entries[1]["value"]))
            delta_1d = val - prev_val
        return {
            "value": val,
            "classification": classification,
            "delta_1d": delta_1d,
        }
    except Exception:
        return None


def compute_dvol_metrics(
    dvol_rows: list[list[Any]] | None,
    deadband: float = DERIBIT_DVOL_DEADBAND,
) -> dict[str, Any]:
    """Compute DVOL value, 24h delta, and deadband-classified direction from Deribit OHLC rows.

    Each row is [timestamp_ms, open, high, low, close].
    If |delta| < deadband (default 0.5), direction is strictly 'flat'.
    """
    if not isinstance(dvol_rows, list) or not dvol_rows:
        return {"dvol": None, "change_24h": None, "direction": None}

    valid = []
    for row in dvol_rows:
        if not isinstance(row, list) or len(row) < 5:
            continue
        ts_ms = _to_float(row[0])
        close_val = _to_float(row[4])
        if ts_ms is not None and close_val is not None:
            valid.append((int(ts_ms), close_val))

    if not valid:
        return {"dvol": None, "change_24h": None, "direction": None}

    valid.sort(key=lambda x: x[0])
    latest_ts, latest_val = valid[-1]
    target_24h_ms = latest_ts - 24 * 3600 * 1000

    # Locate closest point to 24h ago (requiring at least 18h separation to avoid noise)
    best_prev = None
    best_diff = None
    for ts, val in valid[:-1]:
        if latest_ts - ts < 18 * 3600 * 1000:
            continue
        diff = abs(ts - target_24h_ms)
        if best_diff is None or diff < best_diff:
            best_diff = diff
            best_prev = val

    delta = round(latest_val - best_prev, 2) if best_prev is not None else None
    direction = None
    if delta is not None:
        if abs(delta) < deadband:
            direction = "flat"
        elif delta > 0:
            direction = "up"
        else:
            direction = "down"

    return {
        "dvol": round(latest_val, 2),
        "change_24h": delta,
        "direction": direction,
    }


def _parse_deribit_expiry(exp_str: str) -> datetime.date | None:
    try:
        return datetime.datetime.strptime(exp_str.upper(), "%d%b%y").date()
    except ValueError:
        return None


def compute_options_metrics(
    book_summary: list[dict[str, Any]] | None,
    spot_price: float | None = None,
    now_utc: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Compute Put/Call OI ratio, primary expiry Max Pain, and 25d OTM IV skew proxy
    from Deribit get_book_summary_by_currency option rows."""
    empty = {
        "btc_put_call_oi_ratio": None,
        "btc_max_pain_usd": None,
        "btc_max_pain_expiry": None,
        "btc_max_pain_expiry_iso": None,
        "btc_iv_skew_25d_proxy": None,
    }
    if not isinstance(book_summary, list) or not book_summary:
        return empty

    now_date = (now_utc or datetime.datetime.now(datetime.timezone.utc)).date()

    total_put_oi = 0.0
    total_call_oi = 0.0
    by_expiry: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    expiry_oi: dict[str, float] = collections.defaultdict(float)
    inferred_spot: float | None = spot_price

    for row in book_summary:
        if not isinstance(row, dict):
            continue
        inst = str(row.get("instrument_name") or "")
        parts = inst.split("-")
        if len(parts) != 4:
            continue
        _, exp_raw, strike_raw, opt_type = parts
        opt_type = opt_type.upper()
        if opt_type not in ("C", "P"):
            continue
        strike = _to_float(strike_raw)
        oi = _to_float(row.get("open_interest"))
        if strike is None or strike <= 0:
            continue
        oi_val = max(0.0, oi) if oi is not None else 0.0
        mark_iv = _to_float(row.get("mark_iv"))

        if inferred_spot is None:
            cand_px = _to_float(row.get("estimated_delivery_price")) or _to_float(
                row.get("underlying_price")
            )
            if cand_px is not None and cand_px > 0:
                inferred_spot = cand_px

        if opt_type == "P":
            total_put_oi += oi_val
        else:
            total_call_oi += oi_val

        by_expiry[exp_raw].append(
            {
                "strike": strike,
                "type": opt_type,
                "oi": oi_val,
                "mark_iv": mark_iv,
            }
        )
        expiry_oi[exp_raw] += oi_val

    pc_ratio = round(total_put_oi / total_call_oi, 2) if total_call_oi > 0 else None

    # Choose nearest liquid expiry with largest OI:
    # 1) Expiries within 0..14 days with OI > 0 -> pick largest OI (e.g., weekly Friday)
    # 2) Fallback: expiries within 0..45 days with OI > 0 -> pick largest OI
    # 3) Fallback: all expiries with OI > 0 -> pick largest OI
    parsed_expiries: list[tuple[str, datetime.date, float, int]] = []
    for exp_raw, tot_oi in expiry_oi.items():
        if tot_oi <= 0:
            continue
        exp_date = _parse_deribit_expiry(exp_raw)
        if exp_date is None:
            continue
        dte = (exp_date - now_date).days
        parsed_expiries.append((exp_raw, exp_date, tot_oi, dte))

    if not parsed_expiries:
        return {**empty, "btc_put_call_oi_ratio": pc_ratio}

    near_14d = [e for e in parsed_expiries if 0 <= e[3] <= 14]
    near_45d = [e for e in parsed_expiries if 0 <= e[3] <= 45]
    pool = near_14d or near_45d or parsed_expiries
    primary_exp_raw, primary_exp_date, _, _ = max(pool, key=lambda e: (e[2], -abs(e[3])))
    primary_rows = by_expiry[primary_exp_raw]

    # Exact Max Pain: strike minimizing sum of option buyers' intrinsic payout
    strikes = sorted({r["strike"] for r in primary_rows if r["oi"] > 0})
    max_pain_strike: float | None = None
    if strikes:
        best_payout: float | None = None
        for settle_px in strikes:
            payout = 0.0
            for r in primary_rows:
                oi_v = r["oi"]
                if oi_v <= 0:
                    continue
                if r["type"] == "C" and settle_px > r["strike"]:
                    payout += (settle_px - r["strike"]) * oi_v
                elif r["type"] == "P" and r["strike"] > settle_px:
                    payout += (r["strike"] - settle_px) * oi_v
            if best_payout is None or payout < best_payout:
                best_payout = payout
                max_pain_strike = settle_px

    # 25d IV Skew proxy: avg mark_iv of 10-15% OTM Puts minus avg mark_iv of 10-15% OTM Calls
    iv_skew_proxy: float | None = None
    if inferred_spot is not None and inferred_spot > 0:
        put_ivs = [
            r["mark_iv"]
            for r in primary_rows
            if r["type"] == "P"
            and r["mark_iv"] is not None
            and r["mark_iv"] > 0
            and 0.85 <= round(r["strike"] / inferred_spot, 6) <= 0.90
        ]
        call_ivs = [
            r["mark_iv"]
            for r in primary_rows
            if r["type"] == "C"
            and r["mark_iv"] is not None
            and r["mark_iv"] > 0
            and 1.10 <= round(r["strike"] / inferred_spot, 6) <= 1.15
        ]
        if put_ivs and call_ivs:
            avg_put_iv = sum(put_ivs) / len(put_ivs)
            avg_call_iv = sum(call_ivs) / len(call_ivs)
            iv_skew_proxy = round(avg_put_iv - avg_call_iv, 2)

    expiry_label = f"{primary_exp_date.strftime('%b')} {primary_exp_date.day}"
    return {
        "btc_put_call_oi_ratio": pc_ratio,
        "btc_max_pain_usd": round(max_pain_strike, 2) if max_pain_strike is not None else None,
        "btc_max_pain_expiry": expiry_label,
        "btc_max_pain_expiry_iso": primary_exp_date.isoformat(),
        "btc_iv_skew_25d_proxy": iv_skew_proxy,
    }


def fetch_deribit_options(now_utc: datetime.datetime | None = None) -> dict[str, Any] | None:
    """Fetch public Deribit BTC (and ETH DVOL) options metrics safely; returns None if all fail."""
    now = now_utc or datetime.datetime.now(datetime.timezone.utc)
    now_ms = int(now.timestamp() * 1000)
    start_ms = now_ms - 36 * 3600 * 1000

    btc_dvol_info = {"dvol": None, "change_24h": None, "direction": None}
    eth_dvol_info = {"dvol": None, "change_24h": None, "direction": None}
    spot_price: float | None = None
    opt_metrics = {
        "btc_put_call_oi_ratio": None,
        "btc_max_pain_usd": None,
        "btc_max_pain_expiry": None,
        "btc_max_pain_expiry_iso": None,
        "btc_iv_skew_25d_proxy": None,
    }

    try:
        dvol_url = (
            f"{DERIBIT_API_BASE}/get_volatility_index_data"
            f"?currency=BTC&start_timestamp={start_ms}&end_timestamp={now_ms}&resolution=3600"
        )
        resp = _get_json(dvol_url)
        rows = (resp.get("result") or {}).get("data") if isinstance(resp, dict) else None
        btc_dvol_info = compute_dvol_metrics(rows)
    except Exception:
        pass

    try:
        eth_url = (
            f"{DERIBIT_API_BASE}/get_volatility_index_data"
            f"?currency=ETH&start_timestamp={start_ms}&end_timestamp={now_ms}&resolution=3600"
        )
        resp = _get_json(eth_url)
        rows = (resp.get("result") or {}).get("data") if isinstance(resp, dict) else None
        eth_dvol_info = compute_dvol_metrics(rows)
    except Exception:
        pass

    try:
        idx_resp = _get_json(f"{DERIBIT_API_BASE}/get_index_price?index_name=btc_usd")
        if isinstance(idx_resp, dict) and isinstance(idx_resp.get("result"), dict):
            spot_price = _to_float(idx_resp["result"].get("index_price"))
    except Exception:
        pass

    try:
        book_resp = _get_json(
            f"{DERIBIT_API_BASE}/get_book_summary_by_currency?currency=BTC&kind=option"
        )
        book_rows = book_resp.get("result") if isinstance(book_resp, dict) else None
        opt_metrics = compute_options_metrics(book_rows, spot_price=spot_price, now_utc=now)
    except Exception:
        pass

    result = {
        "btc_dvol": btc_dvol_info["dvol"],
        "btc_dvol_change_24h": btc_dvol_info["change_24h"],
        "btc_dvol_direction": btc_dvol_info["direction"],
        "eth_dvol": eth_dvol_info["dvol"],
        "eth_dvol_change_24h": eth_dvol_info["change_24h"],
        "eth_dvol_direction": eth_dvol_info["direction"],
        **opt_metrics,
    }
    if all(v is None for v in result.values()):
        return None
    return result


def _parse_json_list_field(raw: Any) -> list[Any]:
    if isinstance(raw, list):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return parsed
        except json.JSONDecodeError:
            return []
    return []


def filter_polymarket_markets(
    markets: list[Any] | None,
    max_items: int = 3,
) -> list[dict[str, Any]]:
    """Filter active Polymarket Gamma markets for high-liquidity Crypto/Fed/Macro/ETF odds."""
    if not isinstance(markets, list) or not markets:
        return []

    matched: list[dict[str, Any]] = []
    seen_questions: set[str] = set()

    for m in markets:
        if not isinstance(m, dict):
            continue
        if m.get("closed") is True or m.get("active") is False:
            continue
        question = str(m.get("question") or "").strip()
        if not question or question in seen_questions:
            continue
        if not POLYMARKET_TOPIC_RE.search(question):
            continue

        vol_num = _to_float(m.get("volumeNum")) or 0.0
        vol_24h = _to_float(m.get("volume24hr")) or 0.0
        if vol_num < POLYMARKET_MIN_TOTAL_VOL_USD and vol_24h < POLYMARKET_MIN_24H_VOL_USD:
            continue

        outcomes = [str(o).strip().lower() for o in _parse_json_list_field(m.get("outcomes"))]
        prices = [_to_float(p) for p in _parse_json_list_field(m.get("outcomePrices"))]
        yes_prob: float | None = None
        if outcomes and len(outcomes) == len(prices) and "yes" in outcomes:
            yes_idx = outcomes.index("yes")
            if prices[yes_idx] is not None:
                yes_prob = round(prices[yes_idx] * 100.0, 1)
        elif prices and prices[0] is not None:
            yes_prob = round(prices[0] * 100.0, 1)

        if yes_prob is None:
            continue

        end_date = str(m.get("endDateIso") or "").strip()
        if not end_date:
            raw_end = str(m.get("endDate") or "").strip()
            end_date = raw_end[:10] if len(raw_end) >= 10 else None

        seen_questions.add(question)
        matched.append(
            {
                "question": question,
                "yes_prob_pct": yes_prob,
                "volume_24h_usd": round(vol_24h, 2),
                "end_date": end_date,
            }
        )

    # Prioritize live competitive markets (1%..99%) over near-settled markets, then by 24h volume
    matched.sort(
        key=lambda x: (
            1 if 1.0 <= x["yes_prob_pct"] <= 99.0 else 0,
            x["volume_24h_usd"],
        ),
        reverse=True,
    )
    return matched[:max_items]


def fetch_polymarket_odds(max_items: int = 3) -> list[dict[str, Any]]:
    """Fetch top active Crypto/Fed/Macro/ETF prediction markets from Polymarket Gamma API."""
    try:
        payload = _get_json(POLYMARKET_GAMMA_URL)
        return filter_polymarket_markets(payload, max_items=max_items)
    except Exception:
        return []


def fetch_binance_opportunities(max_items: int = 3) -> list[dict[str, Any]]:
    """Scan Binance public CMS announcements (catalogId 48 & 93) for CreatorPad,
    Write to Earn, Launchpool, and Megadrop opportunities.

    Silently returns [] on WAF/403/timeout/network errors.
    """
    seen_codes: set[str] = set()
    matches: list[tuple[int, dict[str, Any]]] = []
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json",
        "Accept-Language": "en-US,en;q=0.9",
    }

    for url in BINANCE_CMS_URLS:
        try:
            payload = _get_json(url, extra_headers=headers)
            if not isinstance(payload, dict):
                continue
            catalogs = (payload.get("data") or {}).get("catalogs")
            if not isinstance(catalogs, list):
                continue
            for cat in catalogs:
                if not isinstance(cat, dict):
                    continue
                articles = cat.get("articles")
                if not isinstance(articles, list):
                    continue
                for art in articles:
                    if not isinstance(art, dict):
                        continue
                    code = str(art.get("code") or "").strip()
                    title = str(art.get("title") or "").strip()
                    if not code or not title or code in seen_codes:
                        continue
                    lowered = title.lower()
                    hit_kw = next((kw for kw in OPPORTUNITY_KEYWORDS if kw in lowered), None)
                    if not hit_kw:
                        continue
                    seen_codes.add(code)
                    rel_ms = int(art.get("releaseDate") or 0)
                    rel_iso = (
                        datetime.datetime.fromtimestamp(
                            rel_ms / 1000.0, tz=datetime.timezone.utc
                        ).strftime("%Y-%m-%d")
                        if rel_ms > 0
                        else None
                    )
                    matches.append(
                        (
                            rel_ms,
                            {
                                "title": title,
                                "url": f"https://www.binance.com/en/support/announcement/detail/{code}",
                                "keyword": hit_kw,
                                "release_date": rel_iso,
                            },
                        )
                    )
        except Exception:
            continue

    matches.sort(key=lambda x: x[0], reverse=True)
    return [item for _, item in matches[:max_items]]


FARSIDE_SUMMARY_LABELS = frozenset(
    {"", "total", "average", "avg", "maximum", "max", "minimum", "min", "fee", "date"}
)


class _FarsideTableParser(HTMLParser):
    """Lightweight stdlib HTML table extractor for Farside Investors ETF flow tables."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[str]]] = []
        self._in_table = False
        self._cur_table: list[list[str]] = []
        self._cur_row: list[str] | None = None
        self._cur_cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t == "table":
            self._in_table = True
            self._cur_table = []
        elif self._in_table and t == "tr":
            self._cur_row = []
        elif self._cur_row is not None and t in ("td", "th"):
            self._cur_cell = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "table" and self._in_table:
            if self._cur_table:
                self.tables.append(self._cur_table)
            self._in_table = False
            self._cur_table = []
            self._cur_row = None
            self._cur_cell = None
        elif t == "tr" and self._cur_row is not None:
            if self._cur_row:
                self._cur_table.append(self._cur_row)
            self._cur_row = None
            self._cur_cell = None
        elif t in ("td", "th") and self._cur_cell is not None:
            cell_txt = "".join(self._cur_cell).replace("\xa0", " ").strip()
            cell_txt = re.sub(r"\s+", " ", cell_txt)
            self._cur_row.append(cell_txt)
            self._cur_cell = None

    def handle_data(self, data: str) -> None:
        if self._cur_cell is not None:
            self._cur_cell.append(data)


def _parse_farside_number(raw: Any) -> float | None:
    """Parse Farside USD-millions cell: '53.2' -> 53.2, '(8.7)' -> -8.7, '-' -> None."""
    if raw is None:
        return None
    s = str(raw).replace("\xa0", " ").strip().replace(",", "")
    if not s or s.lower() in ("-", "–", "—", "n/a", "na"):
        return None
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg = True
        s = s[1:-1].strip()
    try:
        val = float(s)
    except ValueError:
        return None
    return -abs(val) if neg else val


def parse_farside_btc_etf_html(html_text: str) -> dict[str, Any] | None:
    """Parse latest complete US Spot BTC ETF daily net-flow row from Farside Investors HTML."""
    if not html_text or not isinstance(html_text, str):
        return None
    try:
        parser = _FarsideTableParser()
        parser.feed(html_text)
        parser.close()
    except Exception:
        return None

    etf_table: list[list[str]] | None = None
    for tbl in parser.tables:
        header_probe = " ".join(" ".join(r) for r in tbl[:5]).upper()
        if "IBIT" in header_probe and "FBTC" in header_probe:
            etf_table = tbl
            break
    if not etf_table:
        return None

    ibit_idx: int | None = None
    fbtc_idx: int | None = None
    total_idx: int | None = None

    for row in etf_table[:5]:
        for idx, cell in enumerate(row):
            upper = cell.strip().upper()
            if upper == "IBIT" and ibit_idx is None:
                ibit_idx = idx
            elif upper == "FBTC" and fbtc_idx is None:
                fbtc_idx = idx
            elif upper == "TOTAL" and total_idx is None:
                total_idx = idx

    for row in reversed(etf_table):
        if not row or len(row) < 2:
            continue
        date_cell = row[0].strip()
        if date_cell.lower() in FARSIDE_SUMMARY_LABELS:
            continue
        # Must look like a date (contains at least one digit, e.g., '30 Dec 2026' or '2026-12-30')
        if not any(ch.isdigit() for ch in date_cell):
            continue

        t_idx = total_idx if (total_idx is not None and total_idx < len(row)) else (len(row) - 1)
        total_val = _parse_farside_number(row[t_idx])
        if total_val is None:
            continue

        ibit_val = (
            _parse_farside_number(row[ibit_idx])
            if ibit_idx is not None and ibit_idx < len(row)
            else None
        )
        fbtc_val = (
            _parse_farside_number(row[fbtc_idx])
            if fbtc_idx is not None and fbtc_idx < len(row)
            else None
        )
        return {
            "date": date_cell,
            "total_net_flow_m": round(total_val, 2),
            "ibit_m": round(ibit_val, 2) if ibit_val is not None else None,
            "fbtc_m": round(fbtc_val, 2) if fbtc_val is not None else None,
            "source": "Farside Investors",
        }
    return None


def fetch_farside_btc_etf_flow(
    timeout: int = 8,
    urlopen_fn=urllib.request.urlopen,
) -> dict[str, Any] | None:
    """Fetch latest US Spot Bitcoin ETF daily net flow from farside.co.uk/btc/ ($0, fault-isolated)."""
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    req = urllib.request.Request(FARSIDE_BTC_ETF_URL, headers=headers, method="GET")
    try:
        with urlopen_fn(req, timeout=min(int(timeout), 8)) as resp:
            if getattr(resp, "status", resp.getcode()) != 200:
                return None
            body = resp.read().decode("utf-8", errors="replace")
        return parse_farside_btc_etf_html(body)
    except Exception:
        return None


def parse_binance_metrics_zip(zip_bytes: bytes, date_str: str) -> dict[str, Any] | None:
    """Decompress Binance S3 daily BTCUSDT futures metrics zip in memory and parse latest snapshot."""
    if not zip_bytes:
        return None
    try:
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            csv_names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
            if not csv_names:
                return None
            with zf.open(csv_names[0]) as fh:
                rows = [
                    r
                    for r in csv.DictReader(io.TextIOWrapper(fh, encoding="utf-8", errors="replace"))
                    if isinstance(r, dict) and r.get("create_time")
                ]
    except Exception:
        return None

    if not rows:
        return None

    # Binance S3 CSVs may place 00:00:00 at the end; pick strictly max(create_time) (23:55 UTC)
    latest = max(rows, key=lambda r: str(r.get("create_time") or ""))
    pos_ls = _to_float(latest.get("sum_toptrader_long_short_ratio"))
    acc_ls = _to_float(latest.get("count_toptrader_long_short_ratio"))
    global_ls = _to_float(latest.get("count_long_short_ratio"))
    if pos_ls is None and acc_ls is None and global_ls is None:
        return None

    return {
        "date": date_str,
        "top_trader_pos_ls": round(pos_ls, 4) if pos_ls is not None else None,
        "top_trader_acc_ls": round(acc_ls, 4) if acc_ls is not None else None,
        "global_acc_ls": round(global_ls, 4) if global_ls is not None else None,
        "source": "Binance Futures Metrics",
    }


def fetch_binance_btc_top_trader_metrics(
    timeout: int = 8,
    now_utc: datetime.datetime | None = None,
    urlopen_fn=urllib.request.urlopen,
) -> dict[str, Any] | None:
    """Fetch T-1 (fallback T-2 on 404) BTCUSDT Top Trader L/S metrics from Binance Vision S3."""
    now = now_utc or datetime.datetime.now(datetime.timezone.utc)
    headers = {"User-Agent": USER_AGENT}
    eff_timeout = min(int(timeout), 8)

    for delta_days in (1, 2):
        date_str = (now - datetime.timedelta(days=delta_days)).strftime("%Y-%m-%d")
        url = BINANCE_S3_METRICS_URL_TEMPLATE.format(date_str=date_str)
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urlopen_fn(req, timeout=eff_timeout) as resp:
                if getattr(resp, "status", resp.getcode()) != 200:
                    continue
                zbytes = resp.read()
            parsed = parse_binance_metrics_zip(zbytes, date_str)
            if parsed is not None:
                return parsed
        except Exception:
            continue
    return None


def fetch_macro_onchain() -> dict[str, Any]:
    """Fetch all free public macro, on-chain, options, prediction & institutional signals safely."""
    now_dt = datetime.datetime.now(datetime.timezone.utc)
    now_utc = now_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    stablecoins = fetch_stablecoin_metrics()
    dex_volume = fetch_dex_metrics()
    fear_greed = fetch_fear_greed()
    deribit_options = fetch_deribit_options(now_utc=now_dt)
    polymarket_odds = fetch_polymarket_odds(max_items=3)
    btc_etf_flow = fetch_farside_btc_etf_flow(timeout=HTTP_TIMEOUT_SECONDS)
    btc_futures_positioning = fetch_binance_btc_top_trader_metrics(
        timeout=HTTP_TIMEOUT_SECONDS, now_utc=now_dt
    )

    return {
        "fetched_at_utc": now_utc,
        "fear_greed": fear_greed,
        "stablecoins": stablecoins,
        "dex_volume": dex_volume,
        "deribit_options": deribit_options,
        "polymarket_odds": polymarket_odds,
        "btc_etf_flow": btc_etf_flow,
        "btc_futures_positioning": btc_futures_positioning,
    }


if __name__ == "__main__":
    out = {
        "macro_onchain": fetch_macro_onchain(),
        "opportunities": fetch_binance_opportunities(),
    }
    print(json.dumps(out, indent=2, ensure_ascii=False))
