#!/usr/bin/env python3
"""Fetch public Spot (Binance Vision) & Perpetual Futures (Hyperliquid) market data
and save structured output to data/latest_market_data.json.

Uses only Python 3 standard library modules. Exits with code 1 on any HTTP/network error
without fabricating placeholder data.
"""

import datetime
import http.client
import json
import os
import socket
import sys
import time
import urllib.error
import urllib.request

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

from macro_onchain import fetch_macro_onchain  # noqa: E402
from orderflow_engine import (  # noqa: E402
    build_asset_orderflow_block,
    fetch_spot_orderflow,
    load_market_history,
    update_market_history,
)

SPOT_24HR_URL = "https://data-api.binance.vision/api/v3/ticker/24hr"
HYPERLIQUID_INFO_URL = "https://api.hyperliquid.xyz/info"

SPOT_SOURCE_LABEL = "Binance Spot Public Data (data-api.binance.vision)"
FUTURES_SOURCE_LABEL = "Hyperliquid Perpetuals (api.hyperliquid.xyz, 1h funding)"

HTTP_TIMEOUT_SECONDS = 15
RETRY_DELAYS_SECONDS = (5, 10, 20, 30)
USER_AGENT = "binance-square-bot/1.0 (+https://github.com/tuandatdl/binance-square-bot)"

MAIN_SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT"]
EXCLUDED_STABLECOINS = {
    "USDCUSDT",
    "FDUSDUSDT",
    "TUSDUSDT",
    "USDPUSDT",
    "USDEUSDT",
    "EURUSDT",
    "BFUSDUSDT",
}
SPOT_MIN_QUOTE_VOLUME = 10_000_000.0


def is_retryable_http_status(status: int) -> bool:
    """Return True for transient HTTP status codes (429 Too Many Requests, 5xx)."""
    return status == 429 or 500 <= status < 600


def request_json(
    url: str,
    payload=None,
    retry_delays=RETRY_DELAYS_SECONDS,
    sleep_fn=time.sleep,
):
    """Perform an HTTP GET or JSON POST request with progressive backoff retries on transient errors.

    Retries up to len(retry_delays) times (default 4 retries: 5s, 10s, 20s, 30s) on
    network/DNS/timeout errors (URLError, socket.gaierror, TimeoutError, OSError,
    HTTPException) and HTTP 429/5xx responses. Exits with code 1 if all attempts fail.
    """
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
    }
    data_bytes = None
    method = "GET"
    if payload is not None:
        data_bytes = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
        method = "POST"

    max_retries = len(retry_delays)
    for attempt in range(max_retries + 1):
        req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method)
        retryable_error = None
        body_preview = ""

        try:
            with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_SECONDS) as resp:
                status = getattr(resp, "status", resp.getcode())
                if status != 200:
                    err_msg = f"Unexpected HTTP status {status} from {url}"
                    if is_retryable_http_status(status):
                        retryable_error = err_msg
                    else:
                        print(f"[ERROR] {err_msg}", file=sys.stderr)
                        sys.exit(1)
                else:
                    raw = resp.read().decode("utf-8")
                    return json.loads(raw)
        except urllib.error.HTTPError as exc:
            try:
                body_preview = exc.read().decode("utf-8", errors="replace").strip()[:300]
            except Exception:
                pass
            err_msg = f"HTTP Error {exc.code} ({exc.reason}) while requesting URL: {url}"
            if is_retryable_http_status(exc.code):
                retryable_error = err_msg
            else:
                print(f"[ERROR] {err_msg}", file=sys.stderr)
                if body_preview:
                    print(f"[ERROR] Response body: {body_preview}", file=sys.stderr)
                sys.exit(1)
        except urllib.error.URLError as exc:
            retryable_error = (
                f"Network/URL Error while requesting URL: {url} -> {exc.reason}"
            )
        except socket.gaierror as exc:
            retryable_error = (
                f"DNS resolution error while requesting URL: {url} -> {exc}"
            )
        except TimeoutError as exc:
            retryable_error = (
                f"Request timed out ({HTTP_TIMEOUT_SECONDS}s) for URL: {url} -> {exc}"
            )
        except http.client.HTTPException as exc:
            retryable_error = f"HTTP client error while requesting URL: {url} -> {exc}"
        except OSError as exc:
            retryable_error = f"OS/Socket error while requesting URL: {url} -> {exc}"
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as exc:
            print(
                f"[ERROR] Failed to decode JSON response from URL: {url} -> {exc}",
                file=sys.stderr,
            )
            sys.exit(1)

        if attempt < max_retries:
            delay = retry_delays[attempt]
            print(
                f"[WARN] {retryable_error} — retrying in {delay}s "
                f"(retry {attempt + 1}/{max_retries})...",
                file=sys.stderr,
            )
            sleep_fn(delay)
        else:
            print(
                f"[ERROR] {retryable_error} (exhausted {max_retries} retries)",
                file=sys.stderr,
            )
            if body_preview:
                print(f"[ERROR] Response body: {body_preview}", file=sys.stderr)
            sys.exit(1)



def to_float(value, default=None):
    """Safely convert a numeric string to float."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def format_signed_percent(value: float, decimals: int = 5, suffix: str = "%") -> str:
    """Format a percentage with an explicit + or - sign."""
    sign = "+" if value > 0 else ""
    return f"{sign}{value:.{decimals}f}{suffix}"


def parse_hyperliquid_perps(hl_payload) -> dict:
    """Parse Hyperliquid metaAndAssetCtxs payload into asset -> metrics dictionary."""
    if (
        not isinstance(hl_payload, list)
        or len(hl_payload) < 2
        or not isinstance(hl_payload[0], dict)
        or not isinstance(hl_payload[0].get("universe"), list)
        or not isinstance(hl_payload[1], list)
    ):
        print(
            "[ERROR] Unexpected Hyperliquid metaAndAssetCtxs payload structure.",
            file=sys.stderr,
        )
        sys.exit(1)

    universe = hl_payload[0]["universe"]
    asset_ctxs = hl_payload[1]
    if len(universe) != len(asset_ctxs):
        print(
            f"[ERROR] Hyperliquid universe/ctx length mismatch: {len(universe)} vs {len(asset_ctxs)}",
            file=sys.stderr,
        )
        sys.exit(1)

    perps = {}
    for meta, ctx in zip(universe, asset_ctxs):
        if not isinstance(meta, dict) or not isinstance(ctx, dict):
            continue
        if meta.get("isDelisted"):
            continue
        asset = meta.get("name", "")
        if not asset:
            continue

        funding_raw = to_float(ctx.get("funding"))
        mark_px = to_float(ctx.get("markPx"))
        oi_base = to_float(ctx.get("openInterest"))
        day_ntl_vlm = to_float(ctx.get("dayNtlVlm"))
        if funding_raw is None or mark_px is None:
            continue

        funding_1h_pct = round(funding_raw * 100.0, 6)
        funding_8h_equiv_pct = round(funding_raw * 8.0 * 100.0, 6)
        oi_usd = round(oi_base * mark_px, 2) if oi_base is not None else None
        direction = (
            "positive"
            if funding_1h_pct > 0
            else ("negative" if funding_1h_pct < 0 else "neutral")
        )

        perps[asset] = {
            "asset": asset,
            "symbol": f"{asset}-PERP",
            "markPrice": mark_px,
            "lastFundingRatePercent": funding_1h_pct,
            "lastFundingRateFormatted": format_signed_percent(funding_1h_pct, 5, "%/1h"),
            "fundingInterval": "1h",
            "fundingRate8hEquivPercent": funding_8h_equiv_pct,
            "fundingRate8hEquivFormatted": format_signed_percent(
                funding_8h_equiv_pct, 4, "%/8h-eq"
            ),
            "direction": direction,
            "quoteVolume": round(day_ntl_vlm, 2) if day_ntl_vlm is not None else 0.0,
            "openInterestUsd": oi_usd,
        }

    return perps


def build_market_snapshot(spot_24hr, hl_payload) -> dict:
    """Build the unified market snapshot from Binance Spot and Hyperliquid Perps."""
    if not isinstance(spot_24hr, list):
        print(
            "[ERROR] Unexpected Binance Spot 24h payload format (expected JSON list).",
            file=sys.stderr,
        )
        sys.exit(1)

    spot_map = {
        item.get("symbol"): item
        for item in spot_24hr
        if isinstance(item, dict) and item.get("symbol")
    }
    hl_perps = parse_hyperliquid_perps(hl_payload)

    # 1. Fixed 4 major pairs
    major_pairs = []
    for symbol in MAIN_SYMBOLS:
        spot = spot_map.get(symbol)
        if not spot:
            print(
                f"[ERROR] Missing required major symbol {symbol} in Binance Spot 24h response.",
                file=sys.stderr,
            )
            sys.exit(1)

        base_asset = symbol[:-4] if symbol.endswith("USDT") else symbol
        perp = hl_perps.get(base_asset)

        price = to_float(spot.get("lastPrice"))
        pct_change = to_float(spot.get("priceChangePercent"))
        quote_vol = to_float(spot.get("quoteVolume"))

        major_pairs.append(
            {
                "symbol": symbol,
                "price": price,
                "priceChangePercent": pct_change,
                "quoteVolume": round(quote_vol, 2) if quote_vol is not None else None,
                "lastFundingRatePercent": (
                    perp["lastFundingRatePercent"] if perp else None
                ),
                "lastFundingRateFormatted": (
                    perp["lastFundingRateFormatted"] if perp else None
                ),
                "fundingInterval": perp["fundingInterval"] if perp else None,
                "fundingRate8hEquivPercent": (
                    perp["fundingRate8hEquivPercent"] if perp else None
                ),
                "openInterestUsd": perp["openInterestUsd"] if perp else None,
                "futuresQuoteVolume": perp["quoteVolume"] if perp else None,
            }
        )

    # 2. Top 5 Spot USDT altcoin movers (quoteVolume > 10M USD, excluding stablecoins & major pairs)
    main_symbols_set = set(MAIN_SYMBOLS)
    spot_candidates = []
    for item in spot_24hr:
        if not isinstance(item, dict):
            continue
        symbol = item.get("symbol", "")
        if (
            not symbol.endswith("USDT")
            or symbol in EXCLUDED_STABLECOINS
            or symbol in main_symbols_set
        ):
            continue
        quote_vol = to_float(item.get("quoteVolume"))
        pct_change = to_float(item.get("priceChangePercent"))
        price = to_float(item.get("lastPrice"))
        if quote_vol is None or pct_change is None or price is None:
            continue
        if quote_vol <= SPOT_MIN_QUOTE_VOLUME:
            continue
        spot_candidates.append(
            {
                "symbol": symbol,
                "price": price,
                "priceChangePercent": pct_change,
                "quoteVolume": round(quote_vol, 2),
            }
        )

    spot_candidates.sort(key=lambda x: abs(x["priceChangePercent"]), reverse=True)
    top_spot_movers = spot_candidates[:5]

    # Active TRADING Binance Spot USDT base assets (strictly excludes coins not listed on Binance Spot like MNT)
    active_binance_spot_bases = {
        sym[:-4]
        for sym, item in spot_map.items()
        if sym.endswith("USDT")
        and (to_float(item.get("lastPrice"), 0.0) or 0.0) > 0.0
        and (to_float(item.get("quoteVolume"), 0.0) or 0.0) > 0.0
        and int(item.get("count") or 0) > 0
    }

    # 3. Top 5 Futures pairs with highest abs(lastFundingRate) — strictly listed & TRADING on Binance Spot
    funding_candidates = [
        item
        for item in hl_perps.values()
        if item["quoteVolume"] > 0 and item.get("asset") in active_binance_spot_bases
    ]
    funding_candidates.sort(
        key=lambda x: abs(x["lastFundingRatePercent"]), reverse=True
    )
    top_futures_funding = funding_candidates[:5]

    now_utc = datetime.datetime.now(datetime.timezone.utc)
    vn_tz = datetime.timezone(datetime.timedelta(hours=7))
    now_vn = now_utc.astimezone(vn_tz)

    # 4. Spot Orderflow (BTCUSDT, ETHUSDT + top 12 altcoin movers/funding spot pairs)
    #    & 1d 7-day breakout check for top 5 altcoin spot movers
    orderflow_symbols = ["BTCUSDT", "ETHUSDT"]
    for item in top_spot_movers:
        orderflow_symbols.append(item["symbol"])
    for item in top_futures_funding:
        sym = f"{item['asset']}USDT"
        if sym in spot_map:
            orderflow_symbols.append(sym)
    for item in spot_candidates[5:12]:
        orderflow_symbols.append(item["symbol"])

    daily_breakout_targets = [item["symbol"] for item in top_spot_movers[:5]]
    spot_orderflow_map = fetch_spot_orderflow(
        orderflow_symbols,
        daily_breakout_symbols=daily_breakout_targets,
        max_symbols=14,
        max_daily_symbols=5,
    )

    # Load prior 48h rolling snapshots BEFORE appending current snapshot
    prior_snapshots = load_market_history()

    for pair in major_pairs:
        base_asset = pair["symbol"][:-4] if pair["symbol"].endswith("USDT") else pair["symbol"]
        pair["orderflow"] = build_asset_orderflow_block(
            base_asset=base_asset,
            spot_symbol=pair["symbol"],
            spot_orderflow_map=spot_orderflow_map,
            snapshots=prior_snapshots,
            now_utc=now_utc,
            price_change_24h_pct=pair.get("priceChangePercent"),
            funding_8h_eq_pct=pair.get("fundingRate8hEquivPercent"),
            perp_oi_usd=pair.get("openInterestUsd"),
        )

    for mover in top_spot_movers:
        base_asset = mover["symbol"][:-4] if mover["symbol"].endswith("USDT") else mover["symbol"]
        perp = hl_perps.get(base_asset)
        mover["orderflow"] = build_asset_orderflow_block(
            base_asset=base_asset,
            spot_symbol=mover["symbol"],
            spot_orderflow_map=spot_orderflow_map,
            snapshots=prior_snapshots,
            now_utc=now_utc,
            price_change_24h_pct=mover.get("priceChangePercent"),
            funding_8h_eq_pct=perp.get("fundingRate8hEquivPercent") if perp else None,
            perp_oi_usd=perp.get("openInterestUsd") if perp else None,
        )

    for fund in top_futures_funding:
        asset = fund.get("asset", "")
        spot_sym = f"{asset}USDT" if f"{asset}USDT" in spot_map else None
        spot_pct_24h = (
            to_float(spot_map[spot_sym].get("priceChangePercent")) if spot_sym else None
        )
        fund["orderflow"] = build_asset_orderflow_block(
            base_asset=asset,
            spot_symbol=spot_sym,
            spot_orderflow_map=spot_orderflow_map,
            snapshots=prior_snapshots,
            now_utc=now_utc,
            price_change_24h_pct=spot_pct_24h,
            funding_8h_eq_pct=fund.get("fundingRate8hEquivPercent"),
            perp_oi_usd=fund.get("openInterestUsd"),
        )

    # 5. Update rolling 48h history (data/market_history.json)
    extra_history_assets = [
        m["symbol"][:-4] for m in top_spot_movers if m["symbol"].endswith("USDT")
    ] + [f.get("asset", "") for f in top_futures_funding]
    try:
        update_market_history(
            now_utc=now_utc,
            spot_map=spot_map,
            hl_perps=hl_perps,
            extra_assets=extra_history_assets,
            write=True,
        )
    except Exception as exc:
        print(f"[WARN] Failed to update market_history.json (non-fatal): {exc}", file=sys.stderr)

    # 6. Macro, On-chain, Options, Prediction & Institutional Signals (fault-isolated per source)
    try:
        macro_onchain = fetch_macro_onchain()
    except Exception as exc:
        print(f"[WARN] Failed to fetch macro_onchain (non-fatal): {exc}", file=sys.stderr)
        macro_onchain = {
            "fetched_at_utc": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "fear_greed": None,
            "stablecoins": None,
            "dex_volume": None,
            "deribit_options": None,
            "polymarket_odds": [],
            "btc_etf_flow": None,
            "btc_futures_positioning": None,
        }

    return {
        "timestamp_utc": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "timestamp_vn": now_vn.strftime("%Y-%m-%dT%H:%M:%S+07:00"),
        "spot_source": SPOT_SOURCE_LABEL,
        "futures_source": FUTURES_SOURCE_LABEL,
        "macro_onchain": macro_onchain,
        "btc_etf_flow": macro_onchain.get("btc_etf_flow"),
        "btc_futures_positioning": macro_onchain.get("btc_futures_positioning"),
        "major_pairs": major_pairs,
        "top_spot_movers": top_spot_movers,
        "top_futures_funding": top_futures_funding,
    }


def main() -> None:
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    data_dir = os.path.join(repo_root, "data")
    output_path = os.path.join(data_dir, "latest_market_data.json")

    print(f"Fetching Spot 24h data from {SPOT_24HR_URL} ...")
    spot_24hr = request_json(SPOT_24HR_URL)

    print(f"Fetching Perpetual Futures data from {HYPERLIQUID_INFO_URL} ...")
    hl_payload = request_json(
        HYPERLIQUID_INFO_URL, payload={"type": "metaAndAssetCtxs"}
    )

    snapshot = build_market_snapshot(spot_24hr, hl_payload)

    os.makedirs(data_dir, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as fh:
        json.dump(snapshot, fh, indent=2, ensure_ascii=False)
        fh.write("\n")

    print(f"[SUCCESS] Market data saved to {output_path}")
    print(
        f"Sources -> Spot: {snapshot['spot_source']} | Futures: {snapshot['futures_source']}"
    )
    print(
        f"Timestamp UTC: {snapshot['timestamp_utc']} | Timestamp VN: {snapshot['timestamp_vn']}"
    )
    macro = snapshot.get("macro_onchain") or {}
    fg = macro.get("fear_greed") or {}
    sc = macro.get("stablecoins") or {}
    opt = macro.get("deribit_options") or {}
    poly = macro.get("polymarket_odds") or []
    etf = snapshot.get("btc_etf_flow") or {}
    pos = snapshot.get("btc_futures_positioning") or {}
    print(
        f"Summary: {len(snapshot['major_pairs'])} major pairs, "
        f"{len(snapshot['top_spot_movers'])} top spot movers, "
        f"{len(snapshot['top_futures_funding'])} top futures funding pairs | "
        f"F&G={fg.get('value')} ({fg.get('classification')}), "
        f"Stablecoin 7d={sc.get('stablecoin_7d_change_usd')}, "
        f"BTC DVOL={opt.get('btc_dvol')}, MaxPain={opt.get('btc_max_pain_usd')} ({opt.get('btc_max_pain_expiry')}), "
        f"P/C OI={opt.get('btc_put_call_oi_ratio')}, Polymarket={len(poly)} events, "
        f"US Spot ETF={etf.get('total_net_flow_m')}M ({etf.get('date')}), "
        f"Top Trader L/S={pos.get('top_trader_pos_ls')} ({pos.get('date')})."
    )


if __name__ == "__main__":
    main()
