#!/usr/bin/env python3
"""Unit tests for Growth Engine v4.0 Step 3 — Institutional & Whale Signals ($0):
  1. Farside Investors BTC ETF HTML table parser:
     - Positive flows, negative flows in parentheses e.g. (8.7), comma-formatted totals
     - Skips Total / Average / Maximum / Minimum summary rows and incomplete '-' rows
     - Returns None silently on network / Cloudflare / parse errors
  2. Binance Futures S3 daily metrics zip parser (BTCUSDT-metrics-YYYY-MM-DD.zip):
     - In-memory zip + CSV parsing, selects latest timestamp (e.g. 23:55 UTC even if unsorted)
     - Automatic fallback T-1 -> T-2 when T-1 returns HTTP 404
     - Returns None silently on network / corrupt zip errors
  3. Rendering in generate_chart.py (build_daily_close_html) and daily_copilot.py
     (assemble_copilot_message): renders cleanly when data is present, hides cleanly when None,
     and preserves exact 3 total $cashtags in Section 2 Manual Widget Post.
"""

import datetime
import html
import io
import os
import re
import sys
import unittest
import urllib.error
import zipfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS_DIR = os.path.join(REPO_ROOT, "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import daily_copilot as dc  # noqa: E402
import generate_chart as gc  # noqa: E402
import macro_onchain as mo  # noqa: E402

CASHTAG_RE = re.compile(r"(?<![A-Za-z0-9])\$[A-Z]{2,10}\b")

SAMPLE_FARSIDE_HTML = """
<!doctype html>
<html>
<body>
<table class="etf">
  <thead>
    <tr><th></th><th></th><th></th><th></th><th>Total</th></tr>
    <tr><th></th><th>&nbsp;IBIT</th><th>&nbsp;FBTC</th><th>BITB</th><th></th></tr>
    <tr><th>Fee</th><th>0.25%</th><th>0.25%</th><th>0.20%</th><th></th></tr>
  </thead>
  <tbody>
    <tr><td>29 Dec 2026</td><td>(14.1)</td><td>13.5</td><td>0.0</td><td>(12.7)</td></tr>
    <tr><td>30 Dec 2026</td><td>(8.7)</td><td>56.7</td><td>5.2</td><td>53.2</td></tr>
    <tr><td>31 Dec 2026</td><td>-</td><td>-</td><td>-</td><td>-</td></tr>
    <tr><td>Total</td><td>59,706</td><td>10,072</td><td>1,788</td><td>49,301</td></tr>
    <tr><td>Average</td><td>80.0</td><td>13.5</td><td>2.4</td><td>66.1</td></tr>
    <tr><td>Maximum</td><td>1,119.9</td><td>473.4</td><td>237.9</td><td>1,373.8</td></tr>
    <tr><td>Minimum</td><td>(544.7)</td><td>(356.6)</td><td>(280.7)</td><td>(1,113.7)</td></tr>
  </tbody>
</table>
</body>
</html>
"""

SAMPLE_FARSIDE_NEGATIVE_HTML = """
<table class="etf">
  <tr><th></th><th></th><th></th><th>Total</th></tr>
  <tr><th></th><th>IBIT</th><th>FBTC</th><th></th></tr>
  <tr><td>31 Dec 2026</td><td>(6.7)</td><td>(25.7)</td><td>(32.4)</td></tr>
  <tr><td>Total</td><td>59,706</td><td>10,072</td><td>49,301</td></tr>
  <tr><td>Average</td><td>80.0</td><td>13.5</td><td>66.1</td></tr>
</table>
"""


def _make_metrics_zip_bytes(rows: list[dict[str, str]]) -> bytes:
    buf = io.BytesIO()
    cols = [
        "create_time",
        "symbol",
        "sum_open_interest",
        "sum_open_interest_value",
        "count_toptrader_long_short_ratio",
        "sum_toptrader_long_short_ratio",
        "count_long_short_ratio",
        "sum_taker_long_short_vol_ratio",
    ]
    lines = [",".join(cols)]
    for r in rows:
        lines.append(",".join(r[c] for c in cols))
    csv_bytes = ("\n".join(lines) + "\n").encode("utf-8")
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("BTCUSDT-metrics-sample.csv", csv_bytes)
    return buf.getvalue()


class _FakeHTTPResponse:
    def __init__(self, body: bytes, status: int = 200):
        self._body = body
        self.status = status
        self.headers = {}

    def getcode(self) -> int:
        return self.status

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class TestInstitutionalSignals(unittest.TestCase):
    def test_1_farside_btc_etf_html_parsing_and_error_handling(self):
        # 1a. Positive Total (53.2), negative IBIT (8.7), skips '-' incomplete row and Total/Average/Max/Min
        parsed = mo.parse_farside_btc_etf_html(SAMPLE_FARSIDE_HTML)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["date"], "30 Dec 2026")
        self.assertEqual(parsed["total_net_flow_m"], 53.2)
        self.assertEqual(parsed["ibit_m"], -8.7)
        self.assertEqual(parsed["fbtc_m"], 56.7)
        self.assertEqual(parsed["source"], "Farside Investors")

        # 1b. Negative Total in parentheses: (32.4) -> -32.4
        parsed_neg = mo.parse_farside_btc_etf_html(SAMPLE_FARSIDE_NEGATIVE_HTML)
        self.assertIsNotNone(parsed_neg)
        self.assertEqual(parsed_neg["date"], "31 Dec 2026")
        self.assertEqual(parsed_neg["total_net_flow_m"], -32.4)
        self.assertEqual(parsed_neg["ibit_m"], -6.7)
        self.assertEqual(parsed_neg["fbtc_m"], -25.7)

        # 1c. Live fetcher wrapper returns parsed dict on 200 and None silently on network/Cloudflare error
        ok_res = mo.fetch_farside_btc_etf_flow(
            timeout=8,
            urlopen_fn=lambda req, timeout=8: _FakeHTTPResponse(SAMPLE_FARSIDE_HTML.encode("utf-8"), 200),
        )
        self.assertEqual(ok_res["total_net_flow_m"], 53.2)

        def fail_urlopen(req, timeout=8):
            raise urllib.error.HTTPError(req.full_url, 403, "Cloudflare Forbidden", {}, None)

        self.assertIsNone(mo.fetch_farside_btc_etf_flow(timeout=8, urlopen_fn=fail_urlopen))
        self.assertIsNone(mo.parse_farside_btc_etf_html("<html><body>no table here</body></html>"))

    def test_2_binance_s3_metrics_zip_parsing_and_t1_to_t2_fallback(self):
        # Include unsorted rows (00:00:00 placed after 23:55:00) to ensure max create_time is picked
        zip_bytes = _make_metrics_zip_bytes(
            [
                {
                    "create_time": "2026-12-31 00:05:00",
                    "symbol": "BTCUSDT",
                    "sum_open_interest": "100000",
                    "sum_open_interest_value": "5000000000",
                    "count_toptrader_long_short_ratio": "1.1000",
                    "sum_toptrader_long_short_ratio": "1.1500",
                    "count_long_short_ratio": "1.0500",
                    "sum_taker_long_short_vol_ratio": "0.9500",
                },
                {
                    "create_time": "2026-12-31 23:55:00",
                    "symbol": "BTCUSDT",
                    "sum_open_interest": "116000",
                    "sum_open_interest_value": "5700000000",
                    "count_toptrader_long_short_ratio": "1.5521",
                    "sum_toptrader_long_short_ratio": "1.4234",
                    "count_long_short_ratio": "1.3189",
                    "sum_taker_long_short_vol_ratio": "1.1200",
                },
                {
                    "create_time": "2026-12-31 00:00:00",
                    "symbol": "BTCUSDT",
                    "sum_open_interest": "101000",
                    "sum_open_interest_value": "5050000000",
                    "count_toptrader_long_short_ratio": "1.0100",
                    "sum_toptrader_long_short_ratio": "1.0200",
                    "count_long_short_ratio": "1.0000",
                    "sum_taker_long_short_vol_ratio": "0.9900",
                },
            ]
        )

        requested_urls = []
        now = datetime.datetime(2027, 1, 2, 1, 0, 0, tzinfo=datetime.timezone.utc)

        # T-1 (2027-01-01) returns HTTP 404 -> MUST fallback automatically to T-2 (2026-12-31)
        def fallback_urlopen(req, timeout=8):
            requested_urls.append(req.full_url)
            if "2027-01-01" in req.full_url:
                raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)
            if "2026-12-31" in req.full_url:
                return _FakeHTTPResponse(zip_bytes, 200)
            raise AssertionError(f"Unexpected URL: {req.full_url}")

        res = mo.fetch_binance_btc_top_trader_metrics(
            timeout=8,
            now_utc=now,
            urlopen_fn=fallback_urlopen,
        )
        self.assertIsNotNone(res)
        self.assertEqual(len(requested_urls), 2)
        self.assertIn("BTCUSDT-metrics-2027-01-01.zip", requested_urls[0])
        self.assertIn("BTCUSDT-metrics-2026-12-31.zip", requested_urls[1])
        self.assertEqual(res["date"], "2026-12-31")
        self.assertAlmostEqual(res["top_trader_pos_ls"], 1.4234, places=4)
        self.assertAlmostEqual(res["top_trader_acc_ls"], 1.5521, places=4)
        self.assertAlmostEqual(res["global_acc_ls"], 1.3189, places=4)
        self.assertEqual(res["source"], "Binance Futures Metrics")

        # Corrupt zip / network failure returns None silently
        self.assertIsNone(
            mo.fetch_binance_btc_top_trader_metrics(
                timeout=8,
                now_utc=now,
                urlopen_fn=lambda req, timeout=8: _FakeHTTPResponse(b"not-a-zip", 200),
            )
        )

    def test_3_daily_close_chart_and_daily_copilot_render_and_fallback_cleanly(self):
        etf_sample = {
            "date": "30 Dec 2026",
            "total_net_flow_m": 53.2,
            "ibit_m": -8.7,
            "fbtc_m": 56.7,
            "source": "Farside Investors",
        }
        pos_sample = {
            "date": "2027-01-01",
            "top_trader_pos_ls": 1.4234,
            "top_trader_acc_ls": 1.5521,
            "global_acc_ls": 1.3189,
            "source": "Binance Futures Metrics",
        }

        # 3a. generate_chart.py (build_daily_close_html) with institutional signals vs None
        market_data = {
            "timestamp_utc": "2027-01-02T00:30:00Z",
            "major_pairs": [
                {
                    "symbol": "BTCUSDT",
                    "price": 50_900.0,
                    "priceChangePercent": 1.25,
                    "quoteVolume": 1_380_000_000.0,
                    "openInterestUsd": 2_760_000_000.0,
                },
                {"symbol": "ETHUSDT", "price": 2_820.0, "priceChangePercent": 2.1, "quoteVolume": 810_000_000.0},
                {"symbol": "SOLUSDT", "price": 142.5, "priceChangePercent": 3.4, "quoteVolume": 420_000_000.0},
                {"symbol": "BNBUSDT", "price": 625.0, "priceChangePercent": 0.8, "quoteVolume": 210_000_000.0},
            ],
            "top_spot_movers": [
                {"symbol": "NEARUSDT", "price": 3.42, "priceChangePercent": 14.8, "quoteVolume": 64_200_000.0},
                {"symbol": "ARBUSDT", "price": 0.812, "priceChangePercent": 9.4, "quoteVolume": 48_500_000.0},
            ],
            "macro_onchain": {
                "fear_greed": {"value": 24, "classification": "Extreme Fear"},
                "stablecoins": {"stablecoin_7d_change_usd": 450_000_000.0},
                "btc_etf_flow": etf_sample,
                "btc_futures_positioning": pos_sample,
            },
            "btc_etf_flow": etf_sample,
            "btc_futures_positioning": pos_sample,
        }

        html_with = gc.build_daily_close_html(market_data)
        self.assertIn("US Spot ETF:", html_with)
        self.assertIn("+$53.2M", html_with)
        self.assertIn("Top Trader L/S:", html_with)
        self.assertIn("1.42", html_with)

        market_data_none = dict(market_data)
        market_data_none["btc_etf_flow"] = None
        market_data_none["btc_futures_positioning"] = None
        market_data_none["macro_onchain"] = {
            "fear_greed": {"value": 24, "classification": "Extreme Fear"},
            "stablecoins": {"stablecoin_7d_change_usd": 450_000_000.0},
            "btc_etf_flow": None,
            "btc_futures_positioning": None,
        }
        html_without = gc.build_daily_close_html(market_data_none)
        self.assertNotIn("US Spot ETF:", html_without)
        self.assertNotIn("Top Trader L/S:", html_without)

        # 3b. daily_copilot.py (assemble_copilot_message) with institutional signals vs None
        alt1 = {
            "base": "NEAR",
            "symbol": "NEARUSDT",
            "has_spot": True,
            "price": 3.42,
            "change_24h_pct": 14.8,
            "quote_vol_24h": 64_200_000.0,
            "low_24h": 2.95,
            "high_24h": 3.58,
            "funding_8h_eq_pct": 0.01,
            "open_interest_usd": 22_000_000.0,
            "orderflow": {"regime": "ACTIVE_ROTATION"},
        }
        alt2 = {
            "base": "ARB",
            "symbol": "ARBUSDT",
            "has_spot": True,
            "price": 0.812,
            "change_24h_pct": 9.4,
            "quote_vol_24h": 48_500_000.0,
            "low_24h": 0.74,
            "high_24h": 0.85,
            "funding_8h_eq_pct": 0.01,
            "open_interest_usd": 18_000_000.0,
            "orderflow": {"regime": "ACTIVE_ROTATION"},
        }
        btc = {
            "base": "BTC",
            "symbol": "BTCUSDT",
            "has_spot": True,
            "price": 50_900.0,
            "change_24h_pct": 1.2,
            "quote_vol_24h": 1_380_000_000.0,
            "open_interest_usd": 2_760_000_000.0,
            "orderflow": {"regime": "ACTIVE_ROTATION"},
        }

        brief_with = {
            "timestamp_utc": "2027-01-02 11:30 UTC",
            "timestamp_vn": "2027-01-02 18:30 VN",
            "day_ordinal": 739983,
            "btc": btc,
            "top3": [alt1, alt2],
            "spotlight": alt1,
            "widget_peer": alt2,
            "macro_onchain": {
                "fear_greed": {"value": 24, "classification": "Extreme Fear", "delta_1d": 2},
                "btc_etf_flow": etf_sample,
                "btc_futures_positioning": pos_sample,
            },
            "opportunities": [],
        }

        orig_fetch = dc.fetch_square_posts_for_symbol
        dc.fetch_square_posts_for_symbol = lambda sym, limit=2: []
        try:
            msg_with = dc.assemble_copilot_message(brief_with)
            for chunk in dc.split_telegram_chunks(msg_with):
                dc.validate_telegram_html(chunk, max_chars=4000)

            unescaped = html.unescape(msg_with)
            self.assertIn("DÒNG TIỀN TỔ CHỨC & CÁ VOI ($BTC)", unescaped)
            self.assertIn("+$53.2M", unescaped)
            self.assertIn("IBIT -$8.7M", unescaped)
            self.assertIn("FBTC +$56.7M", unescaped)
            self.assertIn("1.42", unescaped)

            # Section 2 widget post MUST still have strictly 3 total $cashtags and zero Farside leak
            pre_blocks = re.findall(r"<pre>(.*?)</pre>", msg_with, flags=re.DOTALL)
            widget_text = html.unescape(pre_blocks[-1])
            self.assertEqual(len(CASHTAG_RE.findall(widget_text)), 3)
            self.assertNotIn("farside", widget_text.lower())

            # When both signals are None, institutional block is omitted cleanly
            brief_none = dict(brief_with)
            brief_none["macro_onchain"] = {
                "fear_greed": {"value": 24, "classification": "Extreme Fear", "delta_1d": 2},
                "btc_etf_flow": None,
                "btc_futures_positioning": None,
            }
            msg_none = dc.assemble_copilot_message(brief_none)
            self.assertNotIn("DÒNG TIỀN TỔ CHỨC", html.unescape(msg_none))
        finally:
            dc.fetch_square_posts_for_symbol = orig_fetch


if __name__ == "__main__":
    unittest.main()
