#!/usr/bin/env python3
"""Unit tests verifying all 5 production fixes in Growth Engine v3.1."""

import datetime
import json
import os
import re
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS_DIR = os.path.join(REPO_ROOT, "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import anomaly_radar as ar  # noqa: E402
import fetch_market_data as fmd  # noqa: E402
import orderflow_engine as of  # noqa: E402


class TestGrowthEngineV31Fixes(unittest.TestCase):
    def test_1_classify_regime_init_regression_and_short_squeeze_gates(self):
        # Exact live regression: INIT 24h -5.53%, vol_spike 0.2x, funding -0.73%, tiny positive 1h tick
        regime = of.classify_regime(
            price_change_24h_pct=-5.53,
            change_1h_pct=0.05,
            taker_buy_pct_24h=50.0,
            vol_spike_ratio=0.2,
            funding_8h_eq_pct=-0.73,
            perp_oi_usd=1_070_000.0,
        )
        self.assertEqual(regime, "CROWDED_SHORTS")

        # Low vol_spike (<1.2) even with slight positive 24h + negative funding must be CROWDED_SHORTS
        regime_low_vol = of.classify_regime(
            price_change_24h_pct=1.2,
            change_1h_pct=2.8,
            vol_spike_ratio=0.9,
            funding_8h_eq_pct=-0.45,
            perp_oi_usd=1_500_000.0,
        )
        self.assertEqual(regime_low_vol, "CROWDED_SHORTS")

        # Negative 24h even with big 1h bounce & high vol must NOT be SHORT_SQUEEZE
        regime_neg_24h = of.classify_regime(
            price_change_24h_pct=-1.0,
            change_1h_pct=3.5,
            vol_spike_ratio=2.2,
            funding_8h_eq_pct=-0.50,
            perp_oi_usd=2_000_000.0,
        )
        self.assertEqual(regime_neg_24h, "CROWDED_SHORTS")

        # True SHORT_SQUEEZE requires ALL 4 conditions simultaneously
        regime_true_sq = of.classify_regime(
            price_change_24h_pct=4.5,
            change_1h_pct=2.8,
            vol_spike_ratio=1.6,
            funding_8h_eq_pct=-0.20,
            perp_oi_usd=2_000_000.0,
        )
        self.assertEqual(regime_true_sq, "SHORT_SQUEEZE")

        # True SHORT_SQUEEZE via OI drop catalyst
        regime_oi_sq = of.classify_regime(
            price_change_24h_pct=3.1,
            change_1h_pct=2.5,
            vol_spike_ratio=1.5,
            funding_8h_eq_pct=-0.02,
            oi_delta_4h_pct=-6.0,
        )
        self.assertEqual(regime_oi_sq, "SHORT_SQUEEZE")

    def test_1b_templates_forbid_squeeze_or_surging_when_unverified(self):
        scan = {
            "timestamp_utc": "2026-12-29T12:00:00Z",
            "btc": {
                "symbol": "BTCUSDT",
                "price": 48500.0,
                "change_24h_pct": 0.4,
                "quote_vol_24h": 900_000_000.0,
                "funding_8h_eq_pct": 0.005,
                "open_interest_usd": 2_500_000_000.0,
            },
            "macro_onchain": None,
        }
        lead = {
            "base": "INIT",
            "price": 0.2554,
            "change_24h_pct": -5.53,
            "change_1h_pct": 0.05,
            "vol_spike_ratio": 0.2,
            "quote_vol_24h": 3_050_000.0,
            "funding_1h_pct": -0.091,
            "funding_8h_eq_pct": -0.73,
            "open_interest_usd": 1_070_000.0,
            "orderflow": {
                "taker_buy_pct_24h": 50.0,
                "vol_spike_ratio": 0.2,
                "change_1h_pct": 0.05,
                "regime": "SHORT_SQUEEZE",  # deliberately stale/wrong to test runtime guard
            },
        }
        peer = {
            "base": "RUNE",
            "price": 0.48,
            "quote_vol_24h": 15_000_000.0,
            "funding_8h_eq_pct": -0.06,
            "open_interest_usd": 2_400_000.0,
        }
        # Even if ssq_1 is passed, runtime guard must downgrade to CROWDED_SHORTS
        post = ar.build_discover_post(lead, peer, scan, "perp_funding", "ssq_1").lower()
        for banned in ("squeezing higher", "rising spot volume", "surging", "just surged"):
            self.assertNotIn(banned, post)

        # Audit all non-breakout/non-squeeze templates directly
        for reg in ("CROWDED_SHORTS", "OVERHEATED_LONGS", "DISTRIBUTION_RISK", "ACTIVE_ROTATION"):
            for tid in ar.REGIME_TEMPLATE_IDS[reg]:
                txt = ar.build_discover_post(lead, peer, scan, "perp_funding", tid).lower()
                for banned in ("squeezing higher", "rising spot volume", "surging", "just surged"):
                    self.assertNotIn(banned, txt, f"Template {tid} leaked banned phrase {banned!r}")

    def test_2_strict_binance_spot_only_filtering_excludes_mnt(self):
        spot_24hr = [
            {"symbol": "BTCUSDT", "lastPrice": "48500", "priceChangePercent": "0.5", "quoteVolume": "900000000", "count": 500000},
            {"symbol": "ETHUSDT", "lastPrice": "1550", "priceChangePercent": "1.0", "quoteVolume": "350000000", "count": 200000},
            {"symbol": "SOLUSDT", "lastPrice": "60", "priceChangePercent": "1.2", "quoteVolume": "90000000", "count": 100000},
            {"symbol": "BNBUSDT", "lastPrice": "460", "priceChangePercent": "0.8", "quoteVolume": "30000000", "count": 50000},
            {"symbol": "RUNEUSDT", "lastPrice": "0.48", "priceChangePercent": "-2.0", "quoteVolume": "18000000", "count": 20000},
            {"symbol": "INITUSDT", "lastPrice": "0.25", "priceChangePercent": "-5.5", "quoteVolume": "12000000", "count": 15000},
            # Halted/zero-trade symbol must also be excluded
            {"symbol": "HALTUSDT", "lastPrice": "1.0", "priceChangePercent": "0.0", "quoteVolume": "0", "count": 0},
        ]
        spot_map = ar.build_active_binance_spot_map(spot_24hr)
        self.assertIn("RUNE", spot_map)
        self.assertIn("INIT", spot_map)
        self.assertNotIn("MNT", spot_map)
        self.assertNotIn("HALT", spot_map)

        # Verify choose_secondary_peer refuses MNT when binance_spot_symbols is set
        lead = {"base": "INIT", "trigger_type": "perp_funding"}
        scan = {
            "binance_spot_symbols": set(spot_map.keys()),
            "funding_ranked": [
                {"base": "MNT", "funding_8h_eq_pct": -0.9, "open_interest_usd": 5_000_000.0},
                {"base": "RUNE", "funding_8h_eq_pct": -0.08, "open_interest_usd": 2_400_000.0},
            ],
            "spot_1h_ranked": [],
            "all_candidates": {},
        }
        peer, tags = ar.choose_secondary_peer(lead, scan, [])
        self.assertEqual(peer["base"], "RUNE")
        self.assertNotIn("$MNT", tags)

        # Verify fetch_market_data's active Binance Spot filter drops MNT from top_futures_funding
        hl_payload = [
            {"universe": [{"name": "BTC"}, {"name": "MNT"}, {"name": "INIT"}, {"name": "HALT"}]},
            [
                {"funding": "0.00001", "markPx": "48500", "openInterest": "50000", "dayNtlVlm": "2000000000"},
                {"funding": "-0.0050", "markPx": "0.80", "openInterest": "5000000", "dayNtlVlm": "9000000"},
                {"funding": "-0.0020", "markPx": "0.25", "openInterest": "5000000", "dayNtlVlm": "3000000"},
                {"funding": "-0.0090", "markPx": "1.00", "openInterest": "5000000", "dayNtlVlm": "3000000"},
            ],
        ]
        perps = fmd.parse_hyperliquid_perps(hl_payload)
        active_bases = set(spot_map.keys())
        filtered = [p["asset"] for p in perps.values() if p["quoteVolume"] > 0 and p["asset"] in active_bases]
        self.assertIn("INIT", filtered)
        self.assertNotIn("MNT", filtered)
        self.assertNotIn("HALT", filtered)

    def test_3_cooldown_24h_scans_both_anomaly_state_and_all_published_posts(self):
        now = datetime.datetime(2026, 12, 29, 12, 0, 0, tzinfo=datetime.timezone.utc)
        with tempfile.TemporaryDirectory() as tmpdir:
            # Fixed-slot 14:30 post featuring $INIT published 4 hours ago
            with open(os.path.join(tmpdir, "2026-12-29_1430_futures_pulse.md"), "w", encoding="utf-8") as fh:
                fh.write(
                    "$INIT shorts are paying -2.04%/8h-eq while $BTC holds steady and $MEME lags.\n\n"
                    "---\nPublished-At-UTC: 2026-12-29T07:54:16Z\n"
                )
            # Fixed-slot 07:30 post starting with $BTC flat, featuring $HOME as lead altcoin 11 hours ago
            with open(os.path.join(tmpdir, "2026-12-29_0730_daily_close.md"), "w", encoding="utf-8") as fh:
                fh.write(
                    "$BTC barely moved (+0.01%), while $HOME jumped +48% and $BANK gained +37%.\n\n"
                    "---\nPublished-At-UTC: 2026-12-29T01:16:45Z\n"
                )
            # Expired post (>24h ago) featuring $OLDCOIN must NOT be in cooldown
            with open(os.path.join(tmpdir, "2026-12-27_1430_futures_pulse.md"), "w", encoding="utf-8") as fh:
                fh.write(
                    "$OLDCOIN funding spiked while $BTC held steady and $SOL trailed.\n\n"
                    "---\nPublished-At-UTC: 2026-12-27T07:54:16Z\n"
                )

            pub_ctx = ar.scan_published_context(now, published_dir=tmpdir, pending_dir=tmpdir)
            recent_24h = pub_ctx["recent_24h_published_coins"]
            self.assertIn("INIT", recent_24h)
            self.assertIn("HOME", recent_24h)
            self.assertNotIn("OLDCOIN", recent_24h)

            empty_state = {"coin_cooldowns": {}}
            self.assertTrue(ar.is_coin_in_cooldown("INIT", now, empty_state, recent_24h))
            self.assertTrue(ar.is_coin_in_cooldown("HOME", now, empty_state, recent_24h))
            self.assertFalse(ar.is_coin_in_cooldown("OLDCOIN", now, empty_state, recent_24h))
            self.assertFalse(ar.is_coin_in_cooldown("RUNE", now, empty_state, recent_24h))

    def test_4_hardened_thresholds_spacing_and_funding_daily_cap(self):
        self.assertEqual(ar.MIN_SPACING_MINUTES, 180)
        self.assertEqual(ar.MAX_DAILY_FUNDING_ANOMALIES, 1)
        self.assertEqual(ar.FUNDING_8H_THRESHOLD_PCT, 1.50)
        self.assertEqual(ar.PERP_MIN_OI_USD, 2_000_000.0)
        self.assertEqual(ar.PERP_ALT_SPOT_VOL_USD, 10_000_000.0)
        self.assertEqual(ar.SPOT_1H_MOVE_THRESHOLD_PCT, 7.0)
        self.assertEqual(ar.SPOT_MIN_VOL_SPIKE_RATIO, 1.8)
        self.assertEqual(ar.SPOT_MIN_24H_VOL_USD, 20_000_000.0)

        with tempfile.TemporaryDirectory() as tmpdir:
            st_path = os.path.join(tmpdir, "anomaly_state.json")
            with open(st_path, "w", encoding="utf-8") as fh:
                json.dump(
                    {
                        "date_utc": "2026-12-29",
                        "daily_count": 1,
                        "history": [
                            {"published_at_utc": "2026-12-29T09:26:47Z", "coin": "MEME", "mode": "perp_funding"}
                        ],
                    },
                    fh,
                )
            loaded = ar.load_state(st_path, "2026-12-29")
            self.assertEqual(loaded["daily_funding_count"], 1)

    def test_5_chart_table_ranking_never_inverted_highlights_true_rank_row(self):
        # #01 MEME (-2.40%) is larger than lead #02 INIT (-1.80%); table MUST stay MEME #01, INIT #02 (highlighted)
        lead_init = {
            "base": "INIT",
            "price": 0.25,
            "funding_8h_eq_pct": -1.80,
            "funding_1h_pct": -0.225,
            "open_interest_usd": 2_100_000.0,
            "quote_vol_24h": 12_000_000.0,
            "orderflow": {"taker_buy_pct_24h": 48.0, "vol_spike_ratio": 0.6},
        }
        peers = [
            {"base": "MEME", "price": 0.0004, "funding_8h_eq_pct": -2.40, "funding_1h_pct": -0.300, "open_interest_usd": 2_500_000.0},
            lead_init,
            {"base": "RUNE", "price": 0.48, "funding_8h_eq_pct": 0.12, "funding_1h_pct": 0.015, "open_interest_usd": 2_400_000.0},
            {"base": "ADA", "price": 0.12, "funding_8h_eq_pct": -0.04, "funding_1h_pct": -0.005, "open_interest_usd": 17_000_000.0},
        ]
        ranked = ar.build_ranked_table_items(lead_init, peers, is_funding=True)
        self.assertEqual([r["base"] for r in ranked], ["MEME", "INIT", "RUNE", "ADA"])

        scan = {
            "timestamp_utc": "2026-12-29T12:00:00Z",
            "btc": {"price": 48500.0, "change_24h_pct": 0.5, "quote_vol_24h": 900_000_000.0, "open_interest_usd": 2_500_000_000.0},
            "funding_ranked": peers,
            "spot_1h_ranked": [],
            "macro_onchain": None,
        }
        html_doc = ar.build_anomaly_chart_html(lead_init, scan, mode="perp_funding")
        # Extract rendered rows in order
        row_matches = re.findall(
            r'<div class="t-row radar-fund-cols([^"]*)">.*?<span class="(rank(?:-top)?) num">(\d{2})</span>.*?<span class="asset-name">([A-Z]+)</span>',
            html_doc,
            flags=re.DOTALL,
        )
        self.assertEqual(len(row_matches), 4)
        # Row 1 = MEME (01, NOT highlighted)
        self.assertEqual(row_matches[0], ("", "rank", "01", "MEME"))
        # Row 2 = INIT (02, highlighted with is-top and rank-top)
        self.assertEqual(row_matches[1], (" is-top", "rank-top", "02", "INIT"))
        # Row 3 = RUNE (03, NOT highlighted)
        self.assertEqual(row_matches[2], ("", "rank", "03", "RUNE"))


if __name__ == "__main__":
    unittest.main()
