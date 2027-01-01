#!/usr/bin/env python3
"""Unit tests verifying:
  1. Directional verb accuracy in scripts/anomaly_radar.py (never 'broke away' / 'surged' / 'spiked' on 1h < 0).
  2. featured_symbol hero + table row highlight synchronization in scripts/generate_chart.py
     and scripts/scheduled_post.py (including safe fallback on chart render error).
"""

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
import generate_chart as gc  # noqa: E402
import scheduled_post as sched  # noqa: E402


def _make_cooldown_market_data() -> dict:
    """Snapshot where HOME is #1 Spot mover & #1 Vol, while BANANA is #2 and MINA is #3."""
    return {
        "timestamp_utc": "2027-01-01T00:25:00Z",
        "timestamp_vn": "2027-01-01T07:25:00+07:00",
        "spot_source": "Binance Spot Public Data (data-api.binance.vision)",
        "futures_source": "Hyperliquid Perpetuals (api.hyperliquid.xyz, 1h funding)",
        "macro_onchain": {
            "fetched_at_utc": "2027-01-01T00:25:00Z",
            "fear_greed": {"value": 21, "classification": "Extreme Fear", "delta_1d": 2},
            "stablecoins": {
                "total_mcap_usd": 281_500_000_000.0,
                "stablecoin_7d_change_usd": 120_000_000.0,
                "stablecoin_7d_change_pct": 0.04,
            },
        },
        "major_pairs": [
            {
                "symbol": "BTCUSDT",
                "price": 49100.0,
                "priceChangePercent": 0.65,
                "quoteVolume": 920_000_000.0,
                "lastFundingRatePercent": 0.00125,
                "fundingRate8hEquivPercent": 0.01,
                "openInterestUsd": 2_700_000_000.0,
                "orderflow": {"taker_buy_pct_24h": 50.4, "vol_spike_ratio": 0.8},
            },
            {
                "symbol": "ETHUSDT",
                "price": 1580.0,
                "priceChangePercent": 0.90,
                "quoteVolume": 380_000_000.0,
                "lastFundingRatePercent": 0.0010,
                "fundingRate8hEquivPercent": 0.008,
                "openInterestUsd": 1_050_000_000.0,
                "orderflow": {"taker_buy_pct_24h": 51.0, "vol_spike_ratio": 0.7},
            },
            {
                "symbol": "SOLUSDT",
                "price": 61.5,
                "priceChangePercent": 1.10,
                "quoteVolume": 95_000_000.0,
                "lastFundingRatePercent": 0.00125,
                "fundingRate8hEquivPercent": 0.01,
                "openInterestUsd": 300_000_000.0,
                "orderflow": {"taker_buy_pct_24h": 52.0, "vol_spike_ratio": 0.9},
            },
            {
                "symbol": "BNBUSDT",
                "price": 465.0,
                "priceChangePercent": 0.40,
                "quoteVolume": 45_000_000.0,
                "lastFundingRatePercent": 0.0005,
                "fundingRate8hEquivPercent": 0.004,
                "openInterestUsd": 90_000_000.0,
            },
        ],
        "top_spot_movers": [
            {
                "symbol": "HOMEUSDT",
                "price": 0.0184,
                "priceChangePercent": -25.37,
                "quoteVolume": 26_790_000.0,
                "orderflow": {"taker_buy_pct_24h": 45.2, "vol_spike_ratio": 1.4},
            },
            {
                "symbol": "BANANAUSDT",
                "price": 3.82,
                "priceChangePercent": 21.45,
                "quoteVolume": 16_360_000.0,
                "orderflow": {"taker_buy_pct_24h": 54.8, "vol_spike_ratio": 1.9},
            },
            {
                "symbol": "MINAUSDT",
                "price": 0.145,
                "priceChangePercent": 14.69,
                "quoteVolume": 14_790_000.0,
                "orderflow": {"taker_buy_pct_24h": 52.1, "vol_spike_ratio": 1.1},
            },
            {
                "symbol": "ENJUSDT",
                "price": 0.088,
                "priceChangePercent": -11.20,
                "quoteVolume": 12_500_000.0,
                "orderflow": {"taker_buy_pct_24h": 48.0, "vol_spike_ratio": 0.7},
            },
        ],
        "top_futures_funding": [
            {
                "asset": "PROVE",
                "symbol": "PROVE-PERP",
                "markPrice": 0.42,
                "lastFundingRatePercent": -0.1325,
                "fundingRate8hEquivPercent": -1.06,
                "quoteVolume": 2_400_000.0,
                "openInterestUsd": 1_350_000.0,
                "orderflow": {"taker_buy_pct_24h": 49.0, "vol_spike_ratio": 0.5},
            },
            {
                "asset": "MINA",
                "symbol": "MINA-PERP",
                "markPrice": 0.145,
                "lastFundingRatePercent": -0.1025,
                "fundingRate8hEquivPercent": -0.82,
                "quoteVolume": 3_100_000.0,
                "openInterestUsd": 1_070_000.0,
                "orderflow": {"taker_buy_pct_24h": 52.1, "vol_spike_ratio": 1.1},
            },
            {
                "asset": "TURBO",
                "symbol": "TURBO-PERP",
                "markPrice": 0.0021,
                "lastFundingRatePercent": -0.0775,
                "fundingRate8hEquivPercent": -0.62,
                "quoteVolume": 1_800_000.0,
                "openInterestUsd": 850_000.0,
                "orderflow": {"taker_buy_pct_24h": 50.5, "vol_spike_ratio": 0.8},
            },
        ],
    }


class TestDirectionalVerbsAndChartSync(unittest.TestCase):
    def test_1_anomaly_radar_negative_1h_never_uses_broke_away_or_upward_verbs(self):
        scan = {
            "timestamp_utc": "2026-12-31T13:01:00Z",
            "btc": {
                "symbol": "BTCUSDT",
                "price": 48_900.0,
                "change_24h_pct": -0.4,
                "quote_vol_24h": 910_000_000.0,
                "funding_8h_eq_pct": 0.008,
                "open_interest_usd": 2_650_000_000.0,
            },
            "macro_onchain": {
                "fear_greed": {"value": 19, "classification": "Extreme Fear"},
            },
        }
        # Exact regression case: $HOME -11.4% in 1h
        lead_down = {
            "base": "HOME",
            "price": 0.0184,
            "change_1h_pct": -11.4,
            "change_24h_pct": -25.37,
            "vol_spike_ratio": 2.4,
            "quote_vol_24h": 26_790_000.0,
            "funding_1h_pct": -0.02,
            "funding_8h_eq_pct": -0.16,
            "open_interest_usd": 2_100_000.0,
            "orderflow": {
                "taker_buy_pct_24h": 45.2,
                "vol_spike_ratio": 2.4,
                "change_1h_pct": -11.4,
                "regime": "ACTIVE_ROTATION",
            },
        }
        peer = {
            "base": "BANANA",
            "price": 3.82,
            "change_1h_pct": 2.3,
            "quote_vol_24h": 16_360_000.0,
            "funding_8h_eq_pct": 0.01,
            "open_interest_usd": 1_800_000.0,
        }

        banned_on_drop = (
            "broke away",
            "broke out",
            "surged",
            "spiked",
            "rallied",
            "squeezing higher",
            "pushed sharply higher",
            "spot buyers just took control",
        )
        # Audit ALL 14 templates when 1h % < 0
        for tids in ar.REGIME_TEMPLATE_IDS.values():
            for tid in tids:
                post = ar.build_discover_post(lead_down, peer, scan, "spot_1h", tid)
                lower = post.lower()
                for phrase in banned_on_drop:
                    self.assertNotIn(
                        phrase,
                        lower,
                        f"Negative 1h post ({tid}) leaked upward phrase {phrase!r}:\n{post}",
                    )
                hook_line = post.splitlines()[0].lower()
                self.assertTrue(
                    any(v in hook_line for v in ar.SPOT_DOWN_VERBS),
                    f"Negative 1h hook ({tid}) missing downward verb {ar.SPOT_DOWN_VERBS}:\n{hook_line}",
                )

        # Positive 1h shock: rot_1/rot_2 must use upward verbs and never 'broke away' or downward verbs
        lead_up = dict(lead_down)
        lead_up["change_1h_pct"] = 11.4
        lead_up["change_24h_pct"] = 18.5
        lead_up["orderflow"] = {
            "taker_buy_pct_24h": 54.0,
            "vol_spike_ratio": 2.4,
            "change_1h_pct": 11.4,
            "regime": "ACTIVE_ROTATION",
        }
        for tid in ("rot_1", "rot_2"):
            post_up = ar.build_discover_post(lead_up, peer, scan, "spot_1h", tid)
            hook_up = post_up.splitlines()[0].lower()
            self.assertNotIn("broke away", post_up.lower())
            for dv in ar.SPOT_DOWN_VERBS:
                self.assertNotIn(dv, hook_up)
            self.assertTrue(
                any(uv in hook_up for uv in ar.SPOT_UP_VERBS),
                f"Positive 1h hook ({tid}) missing upward verb {ar.SPOT_UP_VERBS}:\n{hook_up}",
            )

        # Direct helper check across seeds
        for i in range(6):
            self.assertIn(ar.pick_spot_move_verb(8.5, f"seed-{i}"), ar.SPOT_UP_VERBS)
            self.assertIn(ar.pick_spot_move_verb(0.0, f"seed-{i}"), ar.SPOT_UP_VERBS)
            self.assertIn(ar.pick_spot_move_verb(-8.5, f"seed-{i}"), ar.SPOT_DOWN_VERBS)

    def test_2_generate_chart_featured_symbol_syncs_hero_and_row_highlight_for_all_3_slots(self):
        data = _make_cooldown_market_data()

        # 2a. daily_close: featured_symbol="BANANA" overrides #1 HOME in hero and highlights row #02 BANANA
        dc_html = gc.build_daily_close_html(data, featured_symbol="BANANA")
        hero_match = re.search(r'<div class="hero-symbol">([A-Z]+)<span', dc_html)
        self.assertIsNotNone(hero_match)
        self.assertEqual(hero_match.group(1), "BANANA")

        dc_rows = re.findall(
            r'<div class="t-row daily-cols([^"]*)">.*?<span class="(rank(?:-top)?) num">(\d{2})</span>.*?<span class="asset-name">([A-Z]+)</span>',
            dc_html,
            flags=re.DOTALL,
        )
        self.assertEqual(dc_rows[0], ("", "rank", "01", "HOME"))
        self.assertEqual(dc_rows[1], (" is-top", "rank-top", "02", "BANANA"))
        self.assertEqual(dc_rows[2], ("", "rank", "03", "MINA"))

        # Default (featured_symbol=None) still renders #1 HOME in hero & highlights row 01
        dc_default = gc.build_daily_close_html(data)
        self.assertEqual(
            re.search(r'<div class="hero-symbol">([A-Z]+)<span', dc_default).group(1),
            "HOME",
        )

        # 2b. futures_pulse: featured_symbol="MINA" overrides #1 PROVE in hero and highlights row #02 MINA
        fp_html = gc.build_futures_pulse_html(data, featured_symbol="MINA")
        self.assertEqual(
            re.search(r'<div class="hero-symbol">([A-Z]+)<span', fp_html).group(1),
            "MINA",
        )
        fp_rows = re.findall(
            r'<div class="t-row futures-cols([^"]*)">.*?<span class="(rank(?:-top)?) num">(\d{2})</span>.*?<span class="asset-name">([A-Z]+)</span>',
            fp_html,
            flags=re.DOTALL,
        )
        self.assertEqual(fp_rows[0], ("", "rank", "01", "PROVE"))
        self.assertEqual(fp_rows[1], (" is-top", "rank-top", "02", "MINA"))
        self.assertEqual(fp_rows[2], ("", "rank", "03", "TURBO"))

        # 2c. us_watchlist: featured_symbol="BANANA" promotes BANANA into hero, keeps BTC in anchors,
        #     and highlights row #02 BANANA with gold bar
        us_html = gc.build_us_watchlist_html(data, featured_symbol="BANANA")
        self.assertEqual(
            re.search(r'<div class="hero-symbol">([A-Z]+)<span', us_html).group(1),
            "BANANA",
        )
        self.assertIn('<span class="major-sym">BTC</span>', us_html)
        us_rows = re.findall(
            r'<div class="t-row us-cols([^"]*)">.*?<span class="(rank(?:-top)?) num">(\d{2})</span>.*?<span class="asset-name">([A-Z]+)</span>.*?<div class="bar-fill (gold|ink)"',
            us_html,
            flags=re.DOTALL,
        )
        self.assertEqual(us_rows[0], ("", "rank", "01", "HOME", "ink"))
        self.assertEqual(us_rows[1], (" is-top", "rank-top", "02", "BANANA", "gold"))
        self.assertEqual(us_rows[2], ("", "rank", "03", "MINA", "ink"))

        # Default us_watchlist (featured_symbol=None) keeps BTC in hero
        us_default = gc.build_us_watchlist_html(data)
        self.assertEqual(
            re.search(r'<div class="hero-symbol">([A-Z]+)<span', us_default).group(1),
            "BTC",
        )

    def test_3_scheduled_post_syncs_chart_with_alt1_when_top1_in_cooldown_and_falls_back_safely(self):
        data = _make_cooldown_market_data()
        # Use distinct alt2/alt1 tickers so compliance_check.py's 12h scan of live queue/published/ never flakes
        data["top_spot_movers"] = [
            {
                "symbol": "HOMEUSDT",
                "price": 0.0184,
                "priceChangePercent": -25.37,
                "quoteVolume": 26_790_000.0,
                "orderflow": {"taker_buy_pct_24h": 45.2, "vol_spike_ratio": 1.4},
            },
            {
                "symbol": "ORCAUSDT",
                "price": 3.82,
                "priceChangePercent": 21.45,
                "quoteVolume": 16_360_000.0,
                "orderflow": {"taker_buy_pct_24h": 54.8, "vol_spike_ratio": 1.9},
            },
            {
                "symbol": "KAVAUSDT",
                "price": 0.45,
                "priceChangePercent": 14.69,
                "quoteVolume": 14_790_000.0,
                "orderflow": {"taker_buy_pct_24h": 52.1, "vol_spike_ratio": 1.1},
            },
        ]
        now_utc = datetime.datetime(2027, 1, 1, 0, 30, tzinfo=datetime.timezone.utc)

        with tempfile.TemporaryDirectory() as tmpdir:
            data_path = os.path.join(tmpdir, "latest_market_data.json")
            state_path = os.path.join(tmpdir, "schedule_state.json")
            pub_dir = os.path.join(tmpdir, "published")
            pend_dir = os.path.join(tmpdir, "pending")
            charts_dir = os.path.join(tmpdir, "charts")
            os.makedirs(pub_dir, exist_ok=True)
            os.makedirs(pend_dir, exist_ok=True)
            os.makedirs(charts_dir, exist_ok=True)

            with open(data_path, "w", encoding="utf-8") as fh:
                json.dump(data, fh)

            fallback_bytes = b"\x89PNG\r\n\x1a\nfallback-original-chart"
            chart_path = os.path.join(charts_dir, "chart_daily_close.png")
            with open(chart_path, "wb") as fh:
                fh.write(fallback_bytes)

            # Seed HOME in 12h/24h cooldown (published 4h earlier)
            with open(
                os.path.join(pub_dir, "anomaly_2026-12-31_2001_home.md"),
                "w",
                encoding="utf-8",
            ) as fh:
                fh.write(
                    "$HOME sold off (-11.4% in 1h) while $BTC held steady and $KAVA lagged.\n\n"
                    "---\nPublished-At-UTC: 2026-12-31T20:01:00Z\n"
                )

            render_calls: list[dict] = []
            published_images: list[bytes] = []

            def fake_render_slot_chart(*, slot, data, out_path, featured_symbol=None):
                render_calls.append(
                    {
                        "slot": slot,
                        "out_path": out_path,
                        "featured_symbol": featured_symbol,
                        "html": gc.build_slot_html(slot, data, featured_symbol=featured_symbol),
                    }
                )
                synced_bytes = f"\x89PNG\r\n\x1a\nsynced-{slot}-{featured_symbol}".encode("utf-8")
                with open(out_path, "wb") as fh:
                    fh.write(synced_bytes)
                return out_path

            def fake_publish(text, image_path=None):
                with open(image_path, "rb") as fh:
                    published_images.append(fh.read())
                return {
                    "status": "published",
                    "published": True,
                    "error_code": None,
                    "post_id": "123456789",
                    "post_url": "https://app.binance.com/uni-qr/cpos/123456789",
                    "retryable": False,
                    "raw_output": "Success",
                }

            res = sched.run_scheduled_post(
                slot_arg="daily_close",
                dry_run=False,
                data_path=data_path,
                state_path=state_path,
                published_dir=pub_dir,
                pending_dir=pend_dir,
                charts_dir=charts_dir,
                now_utc=now_utc,
                publish_fn=fake_publish,
                telegram_fn=None,
                render_chart_fn=fake_render_slot_chart,
            )

            self.assertEqual(res["action"], "published")
            # HOME was in cooldown -> alt1 must be ORCA, alt2 must be KAVA
            self.assertEqual(res["cashtags"], ["$BTC", "$ORCA", "$KAVA"])
            self.assertEqual(res["featured_symbol"], "ORCA")
            self.assertEqual(len(render_calls), 1)
            self.assertEqual(render_calls[0]["slot"], "daily_close")
            self.assertEqual(render_calls[0]["featured_symbol"], "ORCA")
            self.assertEqual(
                re.search(r'<div class="hero-symbol">([A-Z]+)<span', render_calls[0]["html"]).group(1),
                "ORCA",
            )
            # Published & archived PNG must be the freshly synced ORCA chart
            self.assertIn(b"synced-daily_close-ORCA", published_images[0])
            archived_png = os.path.join(pub_dir, "2027-01-01_0730_daily_close.png")
            with open(archived_png, "rb") as fh:
                self.assertIn(b"synced-daily_close-ORCA", fh.read())

        # 3b. Verify safe fallback when chart re-render raises an unexpected error
        with tempfile.TemporaryDirectory() as tmpdir:
            data_path = os.path.join(tmpdir, "latest_market_data.json")
            state_path = os.path.join(tmpdir, "schedule_state.json")
            pub_dir = os.path.join(tmpdir, "published")
            pend_dir = os.path.join(tmpdir, "pending")
            charts_dir = os.path.join(tmpdir, "charts")
            os.makedirs(pub_dir, exist_ok=True)
            os.makedirs(pend_dir, exist_ok=True)
            os.makedirs(charts_dir, exist_ok=True)

            with open(data_path, "w", encoding="utf-8") as fh:
                json.dump(data, fh)

            fallback_bytes = b"\x89PNG\r\n\x1a\nfallback-original-chart"
            chart_path = os.path.join(charts_dir, "chart_daily_close.png")
            with open(chart_path, "wb") as fh:
                fh.write(fallback_bytes)

            published_fallback: list[bytes] = []

            def broken_render(**kwargs):
                raise RuntimeError("Simulated Playwright failure")

            def fake_publish_fb(text, image_path=None):
                with open(image_path, "rb") as fh:
                    published_fallback.append(fh.read())
                return {
                    "status": "published",
                    "published": True,
                    "error_code": None,
                    "post_id": "987654321",
                    "post_url": "https://app.binance.com/uni-qr/cpos/987654321",
                    "retryable": False,
                    "raw_output": "Success",
                }

            res_fb = sched.run_scheduled_post(
                slot_arg="daily_close",
                dry_run=False,
                data_path=data_path,
                state_path=state_path,
                published_dir=pub_dir,
                pending_dir=pend_dir,
                charts_dir=charts_dir,
                now_utc=now_utc,
                publish_fn=fake_publish_fb,
                telegram_fn=None,
                render_chart_fn=broken_render,
            )
            self.assertEqual(res_fb["action"], "published")
            self.assertEqual(published_fallback[0], fallback_bytes)


if __name__ == "__main__":
    unittest.main()
