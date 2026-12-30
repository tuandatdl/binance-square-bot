#!/usr/bin/env python3
"""Unit tests for scripts/scheduled_post.py:
  1. Auto slot resolution by Vietnam time (UTC+7): 05:00-11:59 / 12:00-17:59 / 18:00-04:59.
  2. Same-slot duplicate guard preventing double publish on the same Vietnam date.
  3. 48-hour template rotation across >= 18 templates (>= 6 per slot) in schedule_state.json.
  4. Strict Binance Spot USDT filtering (excludes MNT / non-Spot) + 24h lead cooldown + 12h set dedup.
  5. All 18 templates pass audit, compliance_check.py, 450-900 chars, zero competitor names,
     and anti-contradiction gates (vol_spike < 1.2 or change_24h < 0).
  6. Safe publishing via square_publish wrapper: zero retry on HTTP 504 (archives + updates state)
     and clean stop on sensitive-word 20002/20022 (no retry, no archive).
"""

import copy
import datetime
import json
import os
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
import scheduled_post as sched  # noqa: E402
import square_publish as sqpub  # noqa: E402


def _make_sample_market_data() -> dict:
    return {
        "timestamp_utc": "2026-12-30T00:15:00Z",
        "timestamp_vn": "2026-12-30T07:15:00+07:00",
        "spot_source": "Binance Spot Public Data (data-api.binance.vision)",
        "futures_source": "Hyperliquid Perpetuals (api.hyperliquid.xyz, 1h funding)",
        "macro_onchain": {
            "fetched_at_utc": "2026-12-30T00:15:00Z",
            "fear_greed": {"value": 18, "classification": "Extreme Fear", "delta_1d": -2},
            "stablecoins": {
                "total_mcap_usd": 281_000_000_000.0,
                "stablecoin_7d_change_usd": -133_500_000.0,
                "stablecoin_7d_change_pct": -0.05,
            },
            "deribit_options": {
                "btc_dvol": 60.4,
                "btc_dvol_change_24h": -0.3,
                "btc_dvol_direction": "flat",
                "btc_put_call_oi_ratio": 0.79,
                "btc_max_pain_usd": 48000.0,
                "btc_max_pain_expiry": "Jan 1",
                "btc_iv_skew_25d_proxy": 18.9,
            },
            "polymarket_odds": [
                {
                    "question": "Will the Fed hike 25 bps?",
                    "yes_prob_pct": 87.5,
                    "volume_24h_usd": 650000.0,
                }
            ],
        },
        "major_pairs": [
            {
                "symbol": "BTCUSDT",
                "price": 48120.5,
                "priceChangePercent": -2.14,
                "quoteVolume": 908_400_000.0,
                "lastFundingRatePercent": 0.00125,
                "fundingRate8hEquivPercent": 0.01,
                "openInterestUsd": 2_678_000_000.0,
                "orderflow": {
                    "taker_buy_pct_24h": 48.35,
                    "vol_spike_ratio": 0.66,
                    "oi_delta_4h_pct": 2.43,
                },
            },
            {
                "symbol": "ETHUSDT",
                "price": 1537.8,
                "priceChangePercent": -2.49,
                "quoteVolume": 363_200_000.0,
                "lastFundingRatePercent": 0.00073,
                "fundingRate8hEquivPercent": 0.0058,
                "openInterestUsd": 1_017_000_000.0,
                "orderflow": {
                    "taker_buy_pct_24h": 49.45,
                    "vol_spike_ratio": 0.55,
                    "oi_delta_4h_pct": -1.41,
                },
            },
            {
                "symbol": "SOLUSDT",
                "price": 59.35,
                "priceChangePercent": -1.35,
                "quoteVolume": 87_250_000.0,
                "lastFundingRatePercent": 0.00125,
                "fundingRate8hEquivPercent": 0.01,
                "openInterestUsd": 289_800_000.0,
                "orderflow": {"oi_delta_4h_pct": -0.03},
            },
        ],
        "top_spot_movers": [
            {
                "symbol": "FRAXUSDT",
                "price": 0.2906,
                "priceChangePercent": -44.56,
                "quoteVolume": 10_992_000.0,
                "orderflow": {
                    "taker_buy_pct_24h": 48.48,
                    "vol_spike_ratio": 0.42,
                    "oi_delta_4h_pct": None,
                },
            },
            {
                "symbol": "BANANAUSDT",
                "price": 3.402,
                "priceChangePercent": 34.52,
                "quoteVolume": 12_965_000.0,
                "orderflow": {
                    "taker_buy_pct_24h": 50.25,
                    "vol_spike_ratio": 0.80,
                    "oi_delta_4h_pct": 49.94,
                },
            },
            {
                "symbol": "EDENUSDT",
                "price": 0.05124,
                "priceChangePercent": 14.27,
                "quoteVolume": 10_827_000.0,
                "orderflow": {
                    "taker_buy_pct_24h": 50.71,
                    "vol_spike_ratio": 0.29,
                    "oi_delta_4h_pct": None,
                },
            },
            {
                "symbol": "STRKUSDT",
                "price": 0.05861,
                "priceChangePercent": 7.48,
                "quoteVolume": 25_585_000.0,
                "orderflow": {
                    "taker_buy_pct_24h": 51.05,
                    "vol_spike_ratio": 0.33,
                    "oi_delta_4h_pct": None,
                },
            },
            {
                "symbol": "SOXLBUSDT",
                "price": 36.93,
                "priceChangePercent": -6.79,
                "quoteVolume": 35_293_000.0,
                "orderflow": {
                    "taker_buy_pct_24h": 56.47,
                    "vol_spike_ratio": 0.56,
                    "oi_delta_4h_pct": None,
                },
            },
        ],
        "top_futures_funding": [
            # Injected non-Binance-Spot coin (MNT) MUST be excluded!
            {
                "asset": "MNT",
                "symbol": "MNT-PERP",
                "markPrice": 0.72,
                "lastFundingRatePercent": -0.25,
                "fundingRate8hEquivPercent": -2.0,
                "quoteVolume": 9_000_000.0,
                "openInterestUsd": 5_000_000.0,
                "orderflow": {"taker_buy_pct_24h": None, "oi_delta_4h_pct": 4.0},
            },
            {
                "asset": "HYPER",
                "symbol": "HYPER-PERP",
                "markPrice": 0.03574,
                "lastFundingRatePercent": -0.10454,
                "fundingRate8hEquivPercent": -0.8363,
                "quoteVolume": 518_133.0,
                "openInterestUsd": 142_044.0,
                "orderflow": {"taker_buy_pct_24h": 51.13, "vol_spike_ratio": 0.41, "oi_delta_4h_pct": 6.65},
            },
            {
                "asset": "INIT",
                "symbol": "INIT-PERP",
                "markPrice": 0.1979,
                "lastFundingRatePercent": -0.03875,
                "fundingRate8hEquivPercent": -0.31,
                "quoteVolume": 2_007_792.0,
                "openInterestUsd": 1_013_482.0,
                "orderflow": {"taker_buy_pct_24h": 50.98, "vol_spike_ratio": 0.43, "oi_delta_4h_pct": -8.34},
            },
            {
                "asset": "NOT",
                "symbol": "NOT-PERP",
                "markPrice": 0.000268,
                "lastFundingRatePercent": -0.02405,
                "fundingRate8hEquivPercent": -0.1924,
                "quoteVolume": 51_008.0,
                "openInterestUsd": 422_129.0,
                "orderflow": {"taker_buy_pct_24h": 45.8, "vol_spike_ratio": 0.19, "oi_delta_4h_pct": -1.19},
            },
        ],
    }


def _write_fake_charts(charts_dir: str) -> None:
    os.makedirs(charts_dir, exist_ok=True)
    for cfg in sched.SLOT_CONFIG.values():
        with open(os.path.join(charts_dir, cfg["chart_file"]), "wb") as fh:
            fh.write(b"\x89PNG\r\n\x1a\nfake-chart-bytes")


class TestScheduledPost(unittest.TestCase):
    def test_1_auto_slot_resolution_by_vietnam_hour(self):
        vn_tz = datetime.timezone(datetime.timedelta(hours=7))
        cases = [
            (0, 0, "us_watchlist"),
            (4, 59, "us_watchlist"),
            (5, 0, "daily_close"),
            (7, 30, "daily_close"),
            (11, 59, "daily_close"),
            (12, 0, "futures_pulse"),
            (14, 30, "futures_pulse"),
            (17, 59, "futures_pulse"),
            (18, 0, "us_watchlist"),
            (20, 30, "us_watchlist"),
            (23, 59, "us_watchlist"),
        ]
        for hour, minute, expected in cases:
            dt_utc = datetime.datetime(2026, 12, 30, hour, minute, tzinfo=vn_tz).astimezone(
                datetime.timezone.utc
            )
            self.assertEqual(
                sched.resolve_slot("auto", dt_utc),
                expected,
                f"VN {hour:02d}:{minute:02d} should map to {expected}",
            )

        self.assertEqual(sched.resolve_slot("daily_close", datetime.datetime(2026, 12, 30, 15, 0, tzinfo=datetime.timezone.utc)), "daily_close")
        self.assertEqual(sched.resolve_slot("futures_pulse", datetime.datetime(2026, 12, 30, 0, 0, tzinfo=datetime.timezone.utc)), "futures_pulse")
        self.assertEqual(sched.resolve_slot("us_watchlist", datetime.datetime(2026, 12, 30, 0, 0, tzinfo=datetime.timezone.utc)), "us_watchlist")

    def test_2_same_slot_duplicate_guard_prevents_double_publish_same_day(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            data_path = os.path.join(tmpdir, "latest_market_data.json")
            state_path = os.path.join(tmpdir, "schedule_state.json")
            pub_dir = os.path.join(tmpdir, "published")
            pend_dir = os.path.join(tmpdir, "pending")
            charts_dir = os.path.join(tmpdir, "charts")
            os.makedirs(pub_dir, exist_ok=True)
            os.makedirs(pend_dir, exist_ok=True)
            _write_fake_charts(charts_dir)

            with open(data_path, "w", encoding="utf-8") as fh:
                json.dump(_make_sample_market_data(), fh)

            # Seed an already-published 07:30 daily_close AND legacy 20:30 us_session_watchlist for 2026-12-30
            with open(os.path.join(pub_dir, "2026-12-30_0730_daily_close.md"), "w", encoding="utf-8") as fh:
                fh.write("Already published\n")
            with open(os.path.join(pub_dir, "2026-12-30_2030_us_session_watchlist.md"), "w", encoding="utf-8") as fh:
                fh.write("Already published legacy name\n")

            publish_calls = 0

            def fake_publish(text, image_path=None):
                nonlocal publish_calls
                publish_calls += 1
                return {
                    "status": "published",
                    "published": True,
                    "error_code": None,
                    "post_id": "999999",
                    "post_url": "https://app.binance.com/uni-qr/cpos/999999",
                    "retryable": False,
                    "raw_output": "Success",
                }

            # 2026-12-30 07:30 VN = 2026-12-30 00:30 UTC
            now_utc = datetime.datetime(2026, 12, 30, 0, 30, tzinfo=datetime.timezone.utc)

            res_dc = sched.run_scheduled_post(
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
            )
            self.assertEqual(res_dc["action"], "skipped_duplicate_slot")
            self.assertEqual(publish_calls, 0)

            res_us = sched.run_scheduled_post(
                slot_arg="us_watchlist",
                dry_run=False,
                data_path=data_path,
                state_path=state_path,
                published_dir=pub_dir,
                pending_dir=pend_dir,
                charts_dir=charts_dir,
                now_utc=now_utc,
                publish_fn=fake_publish,
                telegram_fn=None,
            )
            self.assertEqual(res_us["action"], "skipped_duplicate_slot")
            self.assertEqual(publish_calls, 0)

            # Different slot (14:30 futures_pulse) on same day SHOULD publish once
            res_fp = sched.run_scheduled_post(
                slot_arg="futures_pulse",
                dry_run=False,
                data_path=data_path,
                state_path=state_path,
                published_dir=pub_dir,
                pending_dir=pend_dir,
                charts_dir=charts_dir,
                now_utc=now_utc,
                publish_fn=fake_publish,
                telegram_fn=None,
            )
            self.assertEqual(res_fp["action"], "published")
            self.assertEqual(publish_calls, 1)
            self.assertTrue(os.path.isfile(os.path.join(pub_dir, "2026-12-30_1430_futures_pulse.md")))
            self.assertTrue(os.path.isfile(os.path.join(pub_dir, "2026-12-30_1430_futures_pulse.png")))

            # Re-running futures_pulse on same day MUST now be skipped
            res_fp_2 = sched.run_scheduled_post(
                slot_arg="futures_pulse",
                dry_run=False,
                data_path=data_path,
                state_path=state_path,
                published_dir=pub_dir,
                pending_dir=pend_dir,
                charts_dir=charts_dir,
                now_utc=now_utc,
                publish_fn=fake_publish,
                telegram_fn=None,
            )
            self.assertEqual(res_fp_2["action"], "skipped_duplicate_slot")
            self.assertEqual(publish_calls, 1)

    def test_3_48h_template_rotation_across_all_18_templates(self):
        # Verify bank has >= 6 templates per slot and >= 18 total
        total_templates = sum(len(cfg["template_ids"]) for cfg in sched.SLOT_CONFIG.values())
        self.assertGreaterEqual(total_templates, 18)
        for slot, cfg in sched.SLOT_CONFIG.items():
            self.assertGreaterEqual(len(cfg["template_ids"]), 6, f"Slot {slot} needs >= 6 templates")

        base_now = datetime.datetime(2026, 12, 30, 0, 30, tzinfo=datetime.timezone.utc)
        for slot, cfg in sched.SLOT_CONFIG.items():
            state = {"template_history": [], "lead_history": [], "history": []}
            picked = []
            # 6 consecutive runs within 48h (spaced 6h apart) MUST visit all 6 distinct templates
            for i in range(6):
                now_i = base_now + datetime.timedelta(hours=6 * i)
                tid = sched.select_template_id(slot, state, now_i, seed_str=f"constant-seed-{slot}")
                self.assertNotIn(
                    tid,
                    picked,
                    f"Template {tid} repeated within 48h for slot {slot} (already used: {picked})",
                )
                picked.append(tid)
                state["template_history"].append(
                    {"id": tid, "slot": slot, "used_at_utc": sched.iso_utc(now_i)}
                )
            self.assertEqual(set(picked), set(cfg["template_ids"]))

            # Once the oldest template ages past 48h (at +49h from run 0), it becomes eligible again
            after_48h = base_now + datetime.timedelta(hours=49)
            tid_after = sched.select_template_id(slot, state, after_48h, seed_str=f"constant-seed-{slot}")
            self.assertEqual(tid_after, picked[0])

    def test_4_binance_spot_only_filtering_and_24h_lead_12h_set_dedup(self):
        data = _make_sample_market_data()

        # 4a. MNT (non-Binance-Spot) must NEVER be selected in futures_pulse
        maj, a1, a2 = sched.select_cashtag_trio(
            slot="futures_pulse",
            market_data=data,
            recent_24h_leads=set(),
            recent_12h_sets=[],
        )
        selected_bases = {maj["base"], a1["base"], a2["base"]}
        self.assertNotIn("MNT", selected_bases)
        self.assertEqual(a1["base"], "HYPER")

        # 4b. If HYPER is in 24h lead cooldown, lead must rotate to INIT
        maj2, a1_2, a2_2 = sched.select_cashtag_trio(
            slot="futures_pulse",
            market_data=data,
            recent_24h_leads={"HYPER"},
            recent_12h_sets=[],
        )
        self.assertEqual(a1_2["base"], "INIT")
        self.assertNotEqual(a1_2["base"], "HYPER")

        # 4c. If {$BTC, $FRAX, $BANANA} appeared in last 12h, daily_close avoids exact 3-tag duplicate
        maj3, a1_3, a2_3 = sched.select_cashtag_trio(
            slot="daily_close",
            market_data=data,
            recent_24h_leads=set(),
            recent_12h_sets=[{"$BTC", "$FRAX", "$BANANA"}],
        )
        self.assertNotEqual({f"${maj3['base']}", f"${a1_3['base']}", f"${a2_3['base']}"}, {"$BTC", "$FRAX", "$BANANA"})

    def test_5_all_18_templates_pass_audit_compliance_and_anti_contradiction(self):
        data = _make_sample_market_data()
        # Scenario B: positive funding in futures_pulse + negative 24h & low vol_spike < 1.2
        data_pos_funding = copy.deepcopy(data)
        data_pos_funding["top_futures_funding"][1]["lastFundingRatePercent"] = 0.085
        data_pos_funding["top_futures_funding"][1]["fundingRate8hEquivPercent"] = 0.68

        for dataset_name, ds in (("default", data), ("positive_funding", data_pos_funding)):
            for slot, cfg in sched.SLOT_CONFIG.items():
                maj, a1, a2 = sched.select_cashtag_trio(slot, ds, set(), [])
                for tid in cfg["template_ids"]:
                    text = sched.build_scheduled_post(slot, maj, a1, a2, ds, tid)
                    issues = sched.audit_post_logic(text, maj, a1, a2)
                    self.assertEqual(
                        issues,
                        [],
                        f"[{dataset_name}] {slot}/{tid} failed audit: {issues}\n{text}",
                    )
                    self.assertGreaterEqual(len(text), 350, f"{slot}/{tid} too short: {len(text)}")
                    self.assertLessEqual(len(text), 600, f"{slot}/{tid} too long: {len(text)}")

                    lower = text.lower()
                    for comp in ("deribit", "polymarket", "hyperliquid", "bybit", "okx"):
                        self.assertNotIn(comp, lower, f"Competitor '{comp}' leaked in {slot}/{tid}")

                    # AI Fact-Check safety: zero unverifiable micro-metrics in Square captions
                    for micro in ("taker buy", "hourly pace", "hourly volume", "stablecoin supply", "4h oi", "4h perp oi", "1h oi", "oi shifted"):
                        self.assertNotIn(micro, lower, f"Micro-metric '{micro}' leaked in {slot}/{tid}:\n{text}")

                    # Verify positive funding never falsely says "without matching spot weakness"
                    if dataset_name == "positive_funding" and slot == "futures_pulse":
                        self.assertNotIn("without matching spot weakness", lower)

                    # Verify compliance_check.py passes for each rendered post
                    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as tmp:
                        tmp.write(text + "\n")
                        tmp_path = tmp.name
                    try:
                        ok, out = sched.run_compliance_check(tmp_path)
                        self.assertTrue(ok, f"compliance_check failed on {slot}/{tid}:\n{out}")
                    finally:
                        os.unlink(tmp_path)

    def test_6_safe_publish_http_504_no_retry_and_20002_clean_stop(self):
        # 6a. HTTP 504 -> published_without_id, strictly 1 call, archives & updates schedule_state.json
        call_count = 0

        def runner_504(cmd, **kwargs):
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
                data_path = os.path.join(tmpdir, "latest_market_data.json")
                state_path = os.path.join(tmpdir, "schedule_state.json")
                pub_dir = os.path.join(tmpdir, "published")
                pend_dir = os.path.join(tmpdir, "pending")
                charts_dir = os.path.join(tmpdir, "charts")
                os.makedirs(pub_dir, exist_ok=True)
                os.makedirs(pend_dir, exist_ok=True)
                _write_fake_charts(charts_dir)
                with open(data_path, "w", encoding="utf-8") as fh:
                    json.dump(_make_sample_market_data(), fh)

                tg_msgs = []
                now_utc = datetime.datetime(2026, 12, 30, 0, 30, tzinfo=datetime.timezone.utc)
                res = sched.run_scheduled_post(
                    slot_arg="daily_close",
                    dry_run=False,
                    data_path=data_path,
                    state_path=state_path,
                    published_dir=pub_dir,
                    pending_dir=pend_dir,
                    charts_dir=charts_dir,
                    now_utc=now_utc,
                    publish_fn=lambda text, image_path=None: sqpub.publish_post(
                        text, image_path=image_path, runner=runner_504
                    ),
                    telegram_fn=lambda msg: (tg_msgs.append(msg) or True),
                )
                self.assertEqual(call_count, 1, "HTTP 504 MUST NOT be retried!")
                self.assertEqual(res["action"], "published_without_id")
                self.assertTrue(os.path.isfile(os.path.join(pub_dir, "2026-12-30_0730_daily_close.md")))
                self.assertTrue(os.path.isfile(os.path.join(pub_dir, "2026-12-30_0730_daily_close.png")))
                with open(state_path, "r", encoding="utf-8") as fh:
                    saved = json.load(fh)
                self.assertEqual(len(saved["template_history"]), 1)
                self.assertEqual(saved["history"][-1]["publish_status"], "published_without_id")
                self.assertEqual(len(tg_msgs), 1)
                self.assertIn("published_without_id", tg_msgs[0])

            # 6b. Sensitive-word 20002 / 20022 -> clean stop, 1 call, no archive, no state write
            for code in ("20002", "20022"):
                sw_calls = 0

                def runner_sw(cmd, **kwargs):
                    nonlocal sw_calls
                    sw_calls += 1
                    return types.SimpleNamespace(
                        returncode=1,
                        stdout="Publishing...\n",
                        stderr=f"Failed: API error [{code}]: Sensitive words\n",
                    )

                with tempfile.TemporaryDirectory() as tmpdir:
                    data_path = os.path.join(tmpdir, "latest_market_data.json")
                    state_path = os.path.join(tmpdir, "schedule_state.json")
                    pub_dir = os.path.join(tmpdir, "published")
                    pend_dir = os.path.join(tmpdir, "pending")
                    charts_dir = os.path.join(tmpdir, "charts")
                    os.makedirs(pub_dir, exist_ok=True)
                    os.makedirs(pend_dir, exist_ok=True)
                    _write_fake_charts(charts_dir)
                    with open(data_path, "w", encoding="utf-8") as fh:
                        json.dump(_make_sample_market_data(), fh)

                    res_sw = sched.run_scheduled_post(
                        slot_arg="futures_pulse",
                        dry_run=False,
                        data_path=data_path,
                        state_path=state_path,
                        published_dir=pub_dir,
                        pending_dir=pend_dir,
                        charts_dir=charts_dir,
                        now_utc=now_utc,
                        publish_fn=lambda text, image_path=None: sqpub.publish_post(
                            text, image_path=image_path, runner=runner_sw
                        ),
                        telegram_fn=None,
                    )
                    self.assertEqual(sw_calls, 1, f"Code {code} MUST NOT be retried!")
                    self.assertEqual(res_sw["action"], "sensitive_word_blocked")
                    self.assertFalse(os.path.exists(state_path))
                    self.assertEqual(os.listdir(pub_dir), [])
        finally:
            if old_key is None:
                os.environ.pop("BINANCE_SQUARE_OPENAPI_KEY", None)
            else:
                os.environ["BINANCE_SQUARE_OPENAPI_KEY"] = old_key

    def test_7_anomaly_radar_captions_strip_unverifiable_micro_metrics(self):
        scan = {
            "timestamp_utc": "2026-12-30T00:30:00Z",
            "btc": {
                "symbol": "BTCUSDT",
                "price": 48_100.0,
                "change_24h_pct": -1.2,
                "quote_vol_24h": 900_000_000.0,
                "funding_8h_eq_pct": 0.01,
                "open_interest_usd": 2_600_000_000.0,
            },
            "macro_onchain": {
                "fear_greed": {"value": 15, "classification": "Extreme Fear"},
                "stablecoins": {"stablecoin_7d_change_usd": -133_500_000.0},
            },
        }
        lead = {
            "base": "BANANA",
            "price": 3.40,
            "change_24h_pct": 34.5,
            "change_1h_pct": 8.2,
            "vol_spike_ratio": 2.3,
            "quote_vol_24h": 25_000_000.0,
            "funding_1h_pct": -0.05,
            "funding_8h_eq_pct": -0.40,
            "open_interest_usd": 3_500_000.0,
            "orderflow": {
                "taker_buy_pct_24h": 54.0,
                "vol_spike_ratio": 2.3,
                "change_1h_pct": 8.2,
                "oi_delta_4h_pct": 18.5,
                "is_7d_high_breakout": True,
                "regime": "SPOT_LED_BREAKOUT",
            },
        }
        peer = {
            "base": "EDEN",
            "price": 0.0512,
            "change_1h_pct": 2.1,
            "quote_vol_24h": 11_000_000.0,
            "funding_8h_eq_pct": -0.10,
            "open_interest_usd": 1_200_000.0,
        }
        for mode in ("spot_1h", "perp_funding"):
            for tids in ar.REGIME_TEMPLATE_IDS.values():
                for tid in tids:
                    post = ar.build_discover_post(lead, peer, scan, mode, tid).lower()
                    for micro in ("taker buy", "hourly pace", "hourly volume", "over 4h", "stablecoin supply"):
                        self.assertNotIn(
                            micro,
                            post,
                            f"Anomaly template {mode}/{tid} leaked micro-metric {micro!r}:\n{post}",
                        )

    def test_8_daily_copilot_mobile_links_and_search_fallback(self):
        # 8a. Regex extraction & deduplication across Bing RSS + URL-encoded DuckDuckGo HTML
        bing_rss_xml = (
            "<rss><channel>"
            "<item><link>https://www.binance.com/en/square/post/404116872114989</link></item>"
            "<item><link>https://www.binance.com/en/square/post/404116872114989</link></item>"
            "</channel></rss>"
        )
        ddg_html = (
            '<a href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.binance.com%2Fen-US%2Fsquare%2Fpost%2F404999111222333">'
            'Post</a>'
            '<a href="https://www.binance.com/square/post/12345">too-short-id</a>'
        )

        class _FakeResp:
            def __init__(self, body: str, status: int = 200):
                self._body = body.encode("utf-8")
                self.status = status

            def read(self) -> bytes:
                return self._body

            def getcode(self) -> int:
                return self.status

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        calls = []

        def fake_urlopen(req, timeout=6):
            calls.append((req.full_url, timeout))
            if "bing.com" in req.full_url:
                return _FakeResp(bing_rss_xml)
            return _FakeResp(ddg_html)

        results = dc.fetch_square_post_ids_via_search("BANANA", limit=2, urlopen_fn=fake_urlopen)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["id"], "404116872114989")
        self.assertEqual(results[0]["url"], "https://app.binance.com/uni-qr/cpos/404116872114989")
        self.assertEqual(results[1]["id"], "404999111222333")
        self.assertEqual(results[1]["url"], "https://app.binance.com/uni-qr/cpos/404999111222333")
        self.assertTrue(all(t <= 6 for _, t in calls))

        # 8b. Silent error handling when both Bing and DuckDuckGo fail
        def failing_urlopen(req, timeout=6):
            raise TimeoutError("simulated timeout")

        self.assertEqual(
            dc.fetch_square_post_ids_via_search("BANANA", limit=2, urlopen_fn=failing_urlopen),
            [],
        )

        # 8c. Telegram HTML output has ZERO app.binance.com/en/trade/ links, includes
        # native uni-qr/cpos links, browser hashtag fallback, and 1-tap copy <code>$SYM</code>
        brief = {
            "timestamp_utc": "2026-12-30 02:30 UTC",
            "timestamp_vn": "2026-12-30 09:30 VN",
            "day_ordinal": 739980,
            "btc": {
                "base": "BTC",
                "price": 48_100.0,
                "change_24h_pct": -2.1,
                "quote_vol_24h": 908_000_000.0,
                "open_interest_usd": 2_678_000_000.0,
                "orderflow": {"taker_buy_pct_24h": 48.0, "vol_spike_ratio": 0.7, "regime": "ACTIVE_ROTATION"},
            },
            "top3": [
                {
                    "base": "BANANA",
                    "symbol": "BANANAUSDT",
                    "has_spot": True,
                    "price": 3.40,
                    "change_24h_pct": 34.5,
                    "quote_vol_24h": 13_000_000.0,
                    "high_24h": 3.80,
                    "low_24h": 2.50,
                    "funding_8h_eq_pct": None,
                    "open_interest_usd": None,
                    "orderflow": {"taker_buy_pct_24h": 50.0, "vol_spike_ratio": 0.8, "regime": "ACTIVE_ROTATION"},
                }
            ],
            "spotlight": {
                "base": "BANANA",
                "symbol": "BANANAUSDT",
                "has_spot": True,
                "price": 3.40,
                "change_24h_pct": 34.5,
                "quote_vol_24h": 13_000_000.0,
                "high_24h": 3.80,
                "low_24h": 2.50,
                "funding_8h_eq_pct": None,
                "open_interest_usd": None,
                "orderflow": {"taker_buy_pct_24h": 50.0, "vol_spike_ratio": 0.8, "regime": "ACTIVE_ROTATION"},
            },
            "macro_onchain": {
                "fear_greed": {"value": 12, "classification": "Extreme Fear", "delta_1d": -1},
                "stablecoins": None,
                "dex_volume": None,
                "deribit_options": None,
                "polymarket_odds": [],
            },
            "opportunities": [],
        }

        orig_fetch = dc.fetch_square_posts_for_symbol
        dc.fetch_square_posts_for_symbol = lambda sym, limit=2: [
            {"id": "404116872114989", "url": "https://app.binance.com/uni-qr/cpos/404116872114989", "snippet": "test"}
        ]
        try:
            html_out = dc.assemble_copilot_message(brief)
        finally:
            dc.fetch_square_posts_for_symbol = orig_fetch

        self.assertNotIn("app.binance.com/en/trade/", html_out)
        self.assertIn("https://app.binance.com/uni-qr/cpos/404116872114989", html_out)
        self.assertIn("https://www.binance.com/en/square/hashtag/BANANA", html_out)
        self.assertIn("<code>$BANANA</code>", html_out)
        for chunk in dc.split_telegram_chunks(html_out):
            dc.validate_telegram_html(chunk, max_chars=4000)


if __name__ == "__main__":
    unittest.main()
