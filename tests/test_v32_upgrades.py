#!/usr/bin/env python3
"""Unit tests for Growth Engine v3.2 upgrades:
  1. HTTP 504 / 'ID: unavailable' -> published_without_id, zero retries, state & archive updated.
  2. Sensitive-word codes 20002 / 20022 -> sensitive_word_blocked, zero retries, clean stop.
  3. Deribit Options math: exact Max Pain, Put/Call OI ratio, 25d IV Skew proxy, DVOL deadband.
  4. Polymarket Gamma filter: drops thin markets (<$100K total & <$25K 24h) and non-crypto/macro topics.
  5. Daily Copilot v3.2: zero 'Deribit' / 'Polymarket' leakage inside any <pre>...</pre> copy block.
"""

import datetime
import json
import os
import re
import sys
import tempfile
import types
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS_DIR = os.path.join(REPO_ROOT, "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import anomaly_radar as ar  # noqa: E402
import daily_copilot as dc  # noqa: E402
import macro_onchain as mo  # noqa: E402
import square_publish as sp  # noqa: E402


class TestV32Upgrades(unittest.TestCase):
    def test_1_http_504_treated_as_published_without_id_no_retry_and_updates_state(self):
        # 1a. Both lib.mjs exit-0 'ID: unavailable' AND raw HTTP 504 error map to published_without_id
        res_exit0 = sp.classify_publish_result(
            0, "\nSuccess!\nID: unavailable\nLink: unavailable\n", ""
        )
        self.assertEqual(res_exit0["status"], "published_without_id")
        self.assertTrue(res_exit0["published"])
        self.assertFalse(res_exit0["retryable"])

        res_raw504 = sp.classify_publish_result(
            1, "Publishing...", "\nFailed: API returned non-JSON response: 504 Gateway Time-out\n"
        )
        self.assertEqual(res_raw504["status"], "published_without_id")
        self.assertTrue(res_raw504["published"])
        self.assertFalse(res_raw504["retryable"])

        # 1b. End-to-end anomaly publish on 504: strictly 1 call (zero retries), archives & saves state
        call_count = 0

        def fake_runner(cmd, **kwargs):
            nonlocal call_count
            call_count += 1
            return types.SimpleNamespace(
                returncode=1,
                stdout="Publishing...\n",
                stderr="Failed: HTTP 504 Gateway Timeout\n",
            )

        old_key = os.environ.get("BINANCE_SQUARE_OPENAPI_KEY")
        os.environ["BINANCE_SQUARE_OPENAPI_KEY"] = "test-placeholder-key"
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                chart_path = os.path.join(tmpdir, "chart.png")
                with open(chart_path, "wb") as fh:
                    fh.write(b"\x89PNG\r\n\x1a\nfake")

                state_path = os.path.join(tmpdir, "anomaly_state.json")
                pub_dir = os.path.join(tmpdir, "published")
                now = datetime.datetime(2026, 12, 29, 13, 0, tzinfo=datetime.timezone.utc)
                state = ar.load_state(state_path, "2026-12-29")
                tg_alerts = []

                def fake_publish_fn(text, image_path=None):
                    return sp.publish_post(text, image_path=image_path, runner=fake_runner)

                out = ar.execute_anomaly_publish(
                    lead={"base": "BANK", "change_1h_pct": 8.5, "quote_vol_24h": 35_000_000.0},
                    mode="spot_1h",
                    regime="SPOT_LED_BREAKOUT",
                    template_id="slb_1",
                    cashtags=["$BANK", "$BTC", "$HOME"],
                    post_text="$BANK broke out +8.5% while $BTC held flat and $HOME trailed. NFA.",
                    chart_png_path=chart_path,
                    state=state,
                    state_path=state_path,
                    published_dir=pub_dir,
                    now=now,
                    publish_fn=fake_publish_fn,
                    telegram_fn=tg_alerts.append,
                )

                self.assertEqual(call_count, 1, "HTTP 504 MUST NOT be retried!")
                self.assertEqual(out["status"], "published_without_id")
                self.assertTrue(os.path.isfile(out["archive_md"]))
                self.assertTrue(os.path.isfile(out["archive_png"]))
                with open(out["archive_md"], "r", encoding="utf-8") as fh:
                    archived_text = fh.read()
                self.assertIn("Publish-Status: published_without_id", archived_text)
                self.assertIn("Post-ID: unavailable", archived_text)

                with open(state_path, "r", encoding="utf-8") as fh:
                    saved = json.load(fh)
                self.assertEqual(saved["daily_count"], 1)
                self.assertIn("BANK", saved["coin_cooldowns"])
                self.assertEqual(saved["history"][-1]["publish_status"], "published_without_id")
                self.assertEqual(len(tg_alerts), 1)
                self.assertIn("published_without_id", tg_alerts[0])
        finally:
            if old_key is None:
                os.environ.pop("BINANCE_SQUARE_OPENAPI_KEY", None)
            else:
                os.environ["BINANCE_SQUARE_OPENAPI_KEY"] = old_key

    def test_2_sensitive_word_codes_20002_and_20022_stop_cleanly_without_retry(self):
        for code in ("20002", "20022"):
            call_count = 0

            def fake_runner(cmd, **kwargs):
                nonlocal call_count
                call_count += 1
                return types.SimpleNamespace(
                    returncode=1,
                    stdout="Publishing...\n",
                    stderr=f"\nFailed: API error [{code}]: Content contains sensitive words\n",
                )

            old_key = os.environ.get("BINANCE_SQUARE_OPENAPI_KEY")
            os.environ["BINANCE_SQUARE_OPENAPI_KEY"] = "test-placeholder-key"
            try:
                with tempfile.TemporaryDirectory() as tmpdir:
                    chart_path = os.path.join(tmpdir, "chart.png")
                    with open(chart_path, "wb") as fh:
                        fh.write(b"\x89PNG\r\n\x1a\nfake")

                    state_path = os.path.join(tmpdir, "anomaly_state.json")
                    pub_dir = os.path.join(tmpdir, "published")
                    now = datetime.datetime(2026, 12, 29, 13, 0, tzinfo=datetime.timezone.utc)
                    state = ar.load_state(state_path, "2026-12-29")

                    out = ar.execute_anomaly_publish(
                        lead={"base": "PUMP", "change_1h_pct": 9.0, "quote_vol_24h": 28_000_000.0},
                        mode="spot_1h",
                        regime="ACTIVE_ROTATION",
                        template_id="rot_1",
                        cashtags=["$PUMP", "$BTC", "$SOL"],
                        post_text="Draft body.",
                        chart_png_path=chart_path,
                        state=state,
                        state_path=state_path,
                        published_dir=pub_dir,
                        now=now,
                        publish_fn=lambda text, image_path=None: sp.publish_post(
                            text, image_path=image_path, runner=fake_runner
                        ),
                    )
                    self.assertEqual(call_count, 1, f"Error {code} MUST NOT be retried!")
                    self.assertEqual(out["status"], "sensitive_word_blocked")
                    self.assertEqual(out["error_code"], code)
                    self.assertFalse(out["published"])
                    self.assertFalse(os.path.exists(state_path))
                    self.assertFalse(os.path.exists(pub_dir))
            finally:
                if old_key is None:
                    os.environ.pop("BINANCE_SQUARE_OPENAPI_KEY", None)
                else:
                    os.environ["BINANCE_SQUARE_OPENAPI_KEY"] = old_key

    def test_3_deribit_max_pain_put_call_oi_iv_skew_and_dvol_deadband(self):
        # 3a. DVOL deadband: |delta| < 0.5 -> 'flat', >= 0.5 -> 'up', <= -0.5 -> 'down'
        t0 = 1_700_000_000_000
        t24 = t0 + 24 * 3600 * 1000
        flat_res = mo.compute_dvol_metrics([[t0, 54.0, 54.5, 53.8, 54.0], [t24, 54.2, 54.4, 54.0, 54.35]])
        self.assertEqual(flat_res["dvol"], 54.35)
        self.assertEqual(flat_res["change_24h"], 0.35)
        self.assertEqual(flat_res["direction"], "flat")

        down_res = mo.compute_dvol_metrics([[t0, 56.0, 56.2, 55.8, 56.0], [t24, 54.5, 54.6, 54.0, 54.2]])
        self.assertEqual(down_res["change_24h"], -1.8)
        self.assertEqual(down_res["direction"], "down")

        up_res = mo.compute_dvol_metrics([[t0, 50.0, 50.2, 49.8, 50.0], [t24, 50.9, 51.2, 50.8, 51.1]])
        self.assertEqual(up_res["change_24h"], 1.1)
        self.assertEqual(up_res["direction"], "up")

        # 3b. Max Pain, Put/Call OI ratio, and 25d OTM IV Skew proxy (spot = $50,000)
        # Primary expiry 3JAN27 (5 days out, highest near-term OI):
        #   Calls: 45K OI=10, 50K OI=200, 55K OI=100 (mark_iv=60)
        #   Puts:  45K OI=100 (mark_iv=72), 50K OI=150, 55K OI=10
        # Intrinsic buyer payout at each strike:
        #   At 45K: Call=0, Put=(50-45)*150 + (55-45)*10 = 750 + 100 = 850
        #   At 50K: Call=(50-45)*10 = 50, Put=(55-50)*10 = 50 -> total = 100 (MINIMUM -> Max Pain = 50,000!)
        #   At 55K: Call=(55-45)*10 + (55-50)*200 = 1100, Put=0 -> total = 1100
        # Put/Call OI ratio across book = (100+150+10+5) / (10+200+100+15) = 265 / 325 = 0.82
        # OTM 10-15% of $50,000: Puts in [$42,500..$45,000] -> 45K (iv=72); Calls in [$55,000..$57,500] -> 55K (iv=60)
        # Skew = 72 - 60 = +12.0
        now = datetime.datetime(2026, 12, 29, 12, 0, tzinfo=datetime.timezone.utc)
        sample_book = [
            {"instrument_name": "BTC-3JAN27-45000-C", "open_interest": 10.0, "mark_iv": 68.0},
            {"instrument_name": "BTC-3JAN27-50000-C", "open_interest": 200.0, "mark_iv": 62.0},
            {"instrument_name": "BTC-3JAN27-55000-C", "open_interest": 100.0, "mark_iv": 60.0},
            {"instrument_name": "BTC-3JAN27-45000-P", "open_interest": 100.0, "mark_iv": 72.0},
            {"instrument_name": "BTC-3JAN27-50000-P", "open_interest": 150.0, "mark_iv": 63.0},
            {"instrument_name": "BTC-3JAN27-55000-P", "open_interest": 10.0, "mark_iv": 59.0},
            # Smaller next-day expiry should NOT displace dominant weekly 3JAN27
            {"instrument_name": "BTC-30DEC26-50000-C", "open_interest": 15.0, "mark_iv": 55.0},
            {"instrument_name": "BTC-30DEC26-50000-P", "open_interest": 5.0, "mark_iv": 56.0},
        ]
        metrics = mo.compute_options_metrics(sample_book, spot_price=50_000.0, now_utc=now)
        self.assertEqual(metrics["btc_max_pain_usd"], 50_000.0)
        self.assertEqual(metrics["btc_max_pain_expiry"], "Jan 3")
        self.assertEqual(metrics["btc_max_pain_expiry_iso"], "2027-01-03")
        self.assertEqual(metrics["btc_put_call_oi_ratio"], 0.82)
        self.assertEqual(metrics["btc_iv_skew_25d_proxy"], 12.0)

    def test_4_polymarket_filter_drops_thin_and_offtopic_markets(self):
        sample_markets = [
            # Thin crypto market (< $100K total AND < $25K 24h) -> MUST BE DROPPED
            {
                "question": "Will Bitcoin hit $200K tomorrow?",
                "outcomes": '["Yes", "No"]',
                "outcomePrices": '["0.15", "0.85"]',
                "volumeNum": 45_000,
                "volume24hr": 8_000,
                "endDateIso": "2026-12-30",
                "active": True,
                "closed": False,
            },
            # Thin Fed market ($90K total, $18K 24h) -> MUST BE DROPPED
            {
                "question": "Will the Fed announce an emergency rate cut?",
                "outcomes": '["Yes", "No"]',
                "outcomePrices": '["0.20", "0.80"]',
                "volumeNum": 90_000,
                "volume24hr": 18_000,
                "endDateIso": "2027-01-15",
                "active": True,
                "closed": False,
            },
            # Off-topic sports market with huge volume -> MUST BE DROPPED
            {
                "question": "Will Leeds United FC win tonight?",
                "outcomes": '["Yes", "No"]',
                "outcomePrices": '["0.55", "0.45"]',
                "volumeNum": 5_000_000,
                "volume24hr": 800_000,
                "endDateIso": "2026-12-29",
                "active": True,
                "closed": False,
            },
            # Valid liquid Fed market -> KEEP
            {
                "question": "Will the Fed increase interest rates by 25 bps in January?",
                "outcomes": '["Yes", "No"]',
                "outcomePrices": '["0.865", "0.135"]',
                "volumeNum": 8_300_000,
                "volume24hr": 600_000,
                "endDateIso": "2027-01-28",
                "active": True,
                "closed": False,
            },
            # Valid liquid Solana ETF market -> KEEP
            {
                "question": "Will a Solana ETF see net inflows in Q1?",
                "outcomes": '["Yes", "No"]',
                "outcomePrices": '["0.62", "0.38"]',
                "volumeNum": 320_000,
                "volume24hr": 45_000,
                "endDateIso": "2027-03-31",
                "active": True,
                "closed": False,
            },
        ]
        filtered = mo.filter_polymarket_markets(sample_markets, max_items=3)
        self.assertEqual(len(filtered), 2)
        self.assertEqual(filtered[0]["yes_prob_pct"], 86.5)
        self.assertEqual(filtered[0]["end_date"], "2027-01-28")
        self.assertEqual(filtered[1]["yes_prob_pct"], 62.0)
        for item in filtered:
            self.assertNotIn("tomorrow", item["question"])
            self.assertNotIn("Leeds", item["question"])

    def test_5_daily_copilot_zero_third_party_names_inside_pre_copy_blocks(self):
        brief = {
            "timestamp_utc": "2026-12-29 12:30 UTC",
            "timestamp_vn": "2026-12-29 19:30 VN",
            "day_ordinal": 739979,
            "btc": {
                "base": "BTC",
                "price": 48_500.0,
                "change_24h_pct": 0.6,
                "quote_vol_24h": 920_000_000.0,
                "open_interest_usd": 2_530_000_000.0,
                "orderflow": {"taker_buy_pct_24h": 51.0, "vol_spike_ratio": 0.8, "regime": "ACTIVE_ROTATION"},
            },
            "top3": [
                {
                    "base": "HOME",
                    "symbol": "HOMEUSDT",
                    "has_spot": True,
                    "price": 0.0133,
                    "change_24h_pct": 35.0,
                    "quote_vol_24h": 73_000_000.0,
                    "high_24h": 0.0168,
                    "low_24h": 0.0096,
                    "funding_8h_eq_pct": None,
                    "open_interest_usd": None,
                    "orderflow": {"taker_buy_pct_24h": 48.0, "vol_spike_ratio": 0.6, "regime": "DISTRIBUTION_RISK"},
                },
                {
                    "base": "BANK",
                    "symbol": "BANKUSDT",
                    "has_spot": True,
                    "price": 0.022,
                    "change_24h_pct": 31.0,
                    "quote_vol_24h": 22_000_000.0,
                    "high_24h": 0.025,
                    "low_24h": 0.015,
                    "funding_8h_eq_pct": None,
                    "open_interest_usd": None,
                    "orderflow": {"taker_buy_pct_24h": 56.0, "vol_spike_ratio": 2.1, "is_7d_high_breakout": True, "regime": "SPOT_LED_BREAKOUT"},
                },
                {
                    "base": "INIT",
                    "symbol": "INITUSDT",
                    "has_spot": True,
                    "price": 0.25,
                    "change_24h_pct": -4.0,
                    "quote_vol_24h": 11_000_000.0,
                    "high_24h": 0.28,
                    "low_24h": 0.24,
                    "funding_8h_eq_pct": -1.65,
                    "open_interest_usd": 2_200_000.0,
                    "orderflow": {"taker_buy_pct_24h": 49.0, "vol_spike_ratio": 0.5, "regime": "CROWDED_SHORTS"},
                },
            ],
            "spotlight": {
                "base": "HOME",
                "symbol": "HOMEUSDT",
                "has_spot": True,
                "price": 0.0133,
                "change_24h_pct": 35.0,
                "quote_vol_24h": 73_000_000.0,
                "high_24h": 0.0168,
                "low_24h": 0.0096,
                "funding_8h_eq_pct": None,
                "open_interest_usd": None,
                "orderflow": {"taker_buy_pct_24h": 48.0, "vol_spike_ratio": 0.6, "regime": "DISTRIBUTION_RISK"},
            },
            "macro_onchain": {
                "fear_greed": {"value": 12, "classification": "Extreme Fear", "delta_1d": -1},
                "stablecoins": {"stablecoin_7d_change_usd": -150_000_000.0, "stablecoin_7d_change_pct": -0.05},
                "dex_volume": {"dex_vol_24h_usd": 6_200_000_000.0, "dex_vol_change_1d_pct": 42.0},
                "deribit_options": {
                    "btc_dvol": 60.7,
                    "btc_dvol_change_24h": -1.6,
                    "btc_dvol_direction": "down",
                    "btc_put_call_oi_ratio": 0.62,
                    "btc_max_pain_usd": 48_000.0,
                    "btc_max_pain_expiry": "Jan 1",
                    "btc_iv_skew_25d_proxy": 13.3,
                },
                "polymarket_odds": [
                    {
                        "question": "Will Polymarket show Fed hike 25 bps vs Deribit Bitcoin odds?",
                        "yes_prob_pct": 86.5,
                        "volume_24h_usd": 600_000.0,
                        "end_date": "2027-01-28",
                    }
                ],
            },
            "opportunities": [],
        }

        msg = dc.assemble_copilot_message(brief)
        chunks = dc.split_telegram_chunks(msg)
        for ch in chunks:
            dc.validate_telegram_html(ch, max_chars=4000)

        pre_blocks = re.findall(r"<pre>(.*?)</pre>", msg, flags=re.DOTALL)
        self.assertEqual(len(pre_blocks), 7, "Expected 6 comment <pre> blocks + 1 widget post <pre> block")
        for idx, block in enumerate(pre_blocks):
            lowered = block.lower()
            for forbidden in ("deribit", "polymarket", "hyperliquid"):
                self.assertNotIn(
                    forbidden,
                    lowered,
                    f"Forbidden third-party brand {forbidden!r} leaked into <pre> block #{idx + 1}",
                )

        # Also test prediction-markets fallback path (when deribit_options is None)
        brief["macro_onchain"]["deribit_options"] = None
        neutral_clause = dc._build_neutral_alpha_clause(brief["macro_onchain"]).lower()
        self.assertIn("prediction markets", neutral_clause)
        self.assertNotIn("polymarket", neutral_clause)
        self.assertNotIn("deribit", neutral_clause)
        msg_poly_only = dc.assemble_copilot_message(brief)
        pre_poly = re.findall(r"<pre>(.*?)</pre>", msg_poly_only, flags=re.DOTALL)
        for block in pre_poly:
            self.assertNotIn("polymarket", block.lower())
            self.assertNotIn("deribit", block.lower())


if __name__ == "__main__":
    unittest.main()
