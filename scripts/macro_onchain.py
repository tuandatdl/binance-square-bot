#!/usr/bin/env python3
"""Free Public Macro, On-chain & Binance Opportunities Intelligence Module.

100% free ($0), zero API keys, pure Python stdlib. Every source has an 8s timeout
and independent try/except isolation — a failure in any source returns None (or []
for announcements) and NEVER crashes the pipeline.

Sources:
  1. DefiLlama Stablecoins (https://stablecoins.llama.fi/stablecoincharts/all)
  2. DefiLlama DEX Volume (https://api.llama.fi/overview/dexs)
  3. Alternative.me Fear & Greed Index (https://api.alternative.me/fng/?limit=2)
  4. Binance CMS Announcements (catalogId=48 & catalogId=93) for CreatorPad,
     Write to Earn, Launchpool, and Megadrop opportunities.
"""

from __future__ import annotations

import datetime
import json
import urllib.request
from typing import Any

STABLECOINS_URL = "https://stablecoins.llama.fi/stablecoincharts/all"
DEX_VOLUME_URL = (
    "https://api.llama.fi/overview/dexs"
    "?excludeTotalDataChart=true&excludeTotalDataChartBreakdown=true"
)
FEAR_GREED_URL = "https://api.alternative.me/fng/?limit=2"
BINANCE_CMS_URLS = (
    "https://www.binance.com/bapi/composite/v1/public/cms/article/list/query"
    "?type=1&catalogId=48&pageNo=1&pageSize=12",
    "https://www.binance.com/bapi/composite/v1/public/cms/article/list/query"
    "?type=1&catalogId=93&pageNo=1&pageSize=12",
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

        # Find point ~7 days ago (604,800 seconds)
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


def fetch_macro_onchain() -> dict[str, Any]:
    """Fetch all free public macro & on-chain indicators safely (isolated failures)."""
    now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    stablecoins = fetch_stablecoin_metrics()
    dex_volume = fetch_dex_metrics()
    fear_greed = fetch_fear_greed()

    return {
        "fetched_at_utc": now_utc,
        "fear_greed": fear_greed,
        "stablecoins": stablecoins,
        "dex_volume": dex_volume,
    }


if __name__ == "__main__":
    out = {
        "macro_onchain": fetch_macro_onchain(),
        "opportunities": fetch_binance_opportunities(),
    }
    print(json.dumps(out, indent=2, ensure_ascii=False))
