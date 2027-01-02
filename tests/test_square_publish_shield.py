#!/usr/bin/env python3
"""Unit tests for Growth Engine v4.0 Step 1 — Account Protection Shield & Circuit Breaker:
  1. sanitize_and_validate_post: strips leading Markdown headings (##, ###) and caps #hashtags at 3.
  2. Competitor exchange filter: blocks all 9 competitor names case-insensitively without false
     positives on ordinary market words (e.g. $HYPER, liquidity, gateway, bitcoin, altcoin, base).
  3. API key redaction: never exposes raw BINANCE_SQUARE_OPENAPI_KEY (masks to first 5...last 4).
  4. OpenAPI error classification & Circuit Breaker (data/publish_circuit_breaker.json):
     - >= 3 consecutive errors -> pauses 2 hours
     - 30008 / 2000001 / 2000002 -> account_restricted, pauses 24 hours, sets alert_required=True
     - 220009 -> daily_quota_exceeded, pauses until 00:00 UTC next day
     - 10002 -> image_upload_error (non-retryable); 220094 -> format_error (non-retryable)
     - Success or HTTP 504 (published_without_id) resets consecutive error counter to 0 and never retries
  5. Integration in scheduled_post.py and anomaly_radar.py: check_circuit_breaker() exits cleanly
     without calling publish API when paused, and sends urgent Telegram alert on account restriction.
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
import scheduled_post as sched  # noqa: E402
import square_publish as sp  # noqa: E402

HASHTAG_RE = re.compile(r"(?<![A-Za-z0-9_])#(?=[A-Za-z0-9_]*[A-Za-z])[A-Za-z0-9_]+")


class TestSquarePublishShield(unittest.TestCase):
    def test_1_strip_markdown_headings_and_cap_three_hashtags(self):
        raw = (
            "## Market Recap\n"
            "### Intraday Movers\n"
            "$BTC held $50K while $NEAR climbed +9.4% and $ARB lagged.\n"
            "Rank #1 volume leader today.\n\n"
            "#Bitcoin #Crypto #Altcoins #BinanceSquare #DeFi #Trading"
        )
        res = sp.sanitize_and_validate_post(raw)
        self.assertTrue(res["ok"], f"Expected ok=True, got {res}")
        cleaned = res["text"]

        # Markdown headings at line start must be stripped
        self.assertNotIn("## ", cleaned)
        self.assertNotIn("### ", cleaned)
        self.assertIn("Market Recap", cleaned)
        self.assertIn("Intraday Movers", cleaned)

        # Numeric rank #1 must be preserved without counting as a hashtag
        self.assertIn("Rank #1 volume leader today.", cleaned)

        # Hashtags capped at exactly 3 (keeps first 3, drops extras)
        tags = HASHTAG_RE.findall(cleaned)
        self.assertEqual(tags, ["#Bitcoin", "#Crypto", "#Altcoins"])
        self.assertNotIn("#BinanceSquare", cleaned)
        self.assertNotIn("#DeFi", cleaned)
        self.assertNotIn("#Trading", cleaned)
        self.assertEqual(res["stripped_headings"], 2)
        self.assertEqual(res["dropped_hashtags"], ["#BinanceSquare", "#DeFi", "#Trading"])

        # Posts with <= 3 hashtags remain untouched
        ok_post = "$BTC held flat while $SOL and $NEAR rotated. NFA. #BTC #SOL #NEAR"
        res2 = sp.sanitize_and_validate_post(ok_post)
        self.assertTrue(res2["ok"])
        self.assertEqual(res2["text"], ok_post)
        self.assertEqual(res2["dropped_hashtags"], [])

    def test_2_competitor_filter_blocks_exchanges_without_false_positives(self):
        competitors = (
            "OKX",
            "okx",
            "Bybit",
            "BYBIT",
            "Bitget",
            "Gate.io",
            "gate.io",
            "Kraken",
            "KuCoin",
            "MEXC",
            "Hyperliquid",
            "HYPERLIQUID",
            "Coinbase",
            "coinbase",
        )
        for comp in competitors:
            text = f"$BTC moved +2.1% with heavy perp volume on {comp} today. NFA."
            res = sp.sanitize_and_validate_post(text)
            self.assertFalse(res["ok"], f"Competitor '{comp}' MUST be blocked!")
            self.assertTrue(res["blocked_competitors"], f"Expected blocked_competitors for '{comp}'")

        # Ordinary market/crypto words MUST NOT trigger false positives
        safe_texts = (
            "$HYPER climbed +14.2% on $42M Binance Spot liquidity while $BTC held steady. NFA.",
            "Altcoin base building near the gateway level as bitcoin turnover stabilizes. NFA.",
            "Spot exchange flows and memecoin rotation remain selective around key support. NFA.",
            "Navigating market volatility at the gate of US open while $SOL holds mid-range. NFA.",
        )
        for safe in safe_texts:
            res = sp.sanitize_and_validate_post(safe)
            self.assertTrue(res["ok"], f"False positive block on safe text: {safe} -> {res}")
            self.assertEqual(res["blocked_competitors"], [])

        # publish_post MUST block competitor text BEFORE invoking runner (0 API calls)
        called = 0

        def should_not_run(cmd, **kwargs):
            nonlocal called
            called += 1
            return types.SimpleNamespace(returncode=0, stdout="ID: 1\nLink: x\n", stderr="")

        old_key = os.environ.get("BINANCE_SQUARE_OPENAPI_KEY")
        os.environ["BINANCE_SQUARE_OPENAPI_KEY"] = "bsq_secret_1234567890abcd"
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                breaker_path = os.path.join(tmpdir, "publish_circuit_breaker.json")
                out = sp.publish_post(
                    "$BTC funding spiked on Bybit today. NFA.",
                    runner=should_not_run,
                    breaker_path=breaker_path,
                )
                self.assertEqual(called, 0, "Runner must NOT be called when competitor is detected!")
                self.assertEqual(out["status"], "validation_blocked")
                self.assertFalse(out["published"])
        finally:
            if old_key is None:
                os.environ.pop("BINANCE_SQUARE_OPENAPI_KEY", None)
            else:
                os.environ["BINANCE_SQUARE_OPENAPI_KEY"] = old_key

    def test_3_api_key_masking_and_redaction(self):
        secret = "bsq_live_9876543210wxyz"
        self.assertEqual(sp.mask_api_key(secret), "bsq_l...wxyz")
        self.assertEqual(sp.mask_api_key("short"), "***")
        self.assertEqual(sp.mask_api_key(""), "")

        old_key = os.environ.get("BINANCE_SQUARE_OPENAPI_KEY")
        os.environ["BINANCE_SQUARE_OPENAPI_KEY"] = secret
        try:
            classified = sp.classify_publish_result(
                1,
                "",
                f"Failed request using key {secret} -> API error [220094]: Invalid format",
            )
            self.assertEqual(classified["status"], "format_error")
            self.assertEqual(classified["error_code"], "220094")
            self.assertFalse(classified["retryable"])
            self.assertNotIn(secret, classified["raw_output"])
            self.assertIn("bsq_l...wxyz", classified["raw_output"])
        finally:
            if old_key is None:
                os.environ.pop("BINANCE_SQUARE_OPENAPI_KEY", None)
            else:
                os.environ["BINANCE_SQUARE_OPENAPI_KEY"] = old_key

    def test_4_classify_all_openapi_error_codes(self):
        # 10002 -> image_upload_error
        r_img = sp.classify_publish_result(1, "", "Failed: API error [10002]: Image upload failed")
        self.assertEqual(r_img["status"], "image_upload_error")
        self.assertEqual(r_img["error_code"], "10002")
        self.assertFalse(r_img["published"])
        self.assertFalse(r_img["retryable"])

        # 220094 -> format_error
        r_fmt = sp.classify_publish_result(1, "", "Failed: API error [220094]: Too many hashtags")
        self.assertEqual(r_fmt["status"], "format_error")
        self.assertEqual(r_fmt["error_code"], "220094")
        self.assertFalse(r_fmt["published"])
        self.assertFalse(r_fmt["retryable"])

        # 220009 -> daily_quota_exceeded
        r_quota = sp.classify_publish_result(1, "", "Failed: API error [220009]: Daily post limit exceeded")
        self.assertEqual(r_quota["status"], "daily_quota_exceeded")
        self.assertEqual(r_quota["error_code"], "220009")
        self.assertFalse(r_quota["published"])
        self.assertFalse(r_quota["retryable"])

        # 30008 / 2000001 / 2000002 -> account_restricted + alert_required=True
        for code in ("30008", "2000001", "2000002"):
            r_acct = sp.classify_publish_result(1, "", f"Failed: API error [{code}]: Account restricted")
            self.assertEqual(r_acct["status"], "account_restricted")
            self.assertEqual(r_acct["error_code"], code)
            self.assertFalse(r_acct["published"])
            self.assertFalse(r_acct["retryable"])
            self.assertTrue(r_acct["alert_required"], f"Code {code} must set alert_required=True")

        # 20002 / 20022 -> sensitive_word_blocked
        for code in ("20002", "20022"):
            r_sw = sp.classify_publish_result(1, "", f"Failed: API error [{code}]: Sensitive words")
            self.assertEqual(r_sw["status"], "sensitive_word_blocked")
            self.assertEqual(r_sw["error_code"], code)
            self.assertFalse(r_sw["published"])
            self.assertFalse(r_sw["retryable"])

        # HTTP 504 -> published_without_id
        r_504 = sp.classify_publish_result(1, "Publishing...", "Failed: HTTP 504 Gateway Timeout")
        self.assertEqual(r_504["status"], "published_without_id")
        self.assertTrue(r_504["published"])
        self.assertFalse(r_504["retryable"])

    def test_5_circuit_breaker_consecutive_errors_2h_pause_and_reset_on_success_or_504(self):
        t0 = datetime.datetime(2027, 1, 2, 10, 0, 0, tzinfo=datetime.timezone.utc)
        old_key = os.environ.get("BINANCE_SQUARE_OPENAPI_KEY")
        os.environ["BINANCE_SQUARE_OPENAPI_KEY"] = "bsq_test_1234567890abcd"
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                bp = os.path.join(tmpdir, "publish_circuit_breaker.json")
                calls = 0

                def fail_runner(cmd, **kwargs):
                    nonlocal calls
                    calls += 1
                    return types.SimpleNamespace(
                        returncode=1,
                        stdout="",
                        stderr="Failed: API error [10002]: Image upload failed\n",
                    )

                # Errors 1 and 2: breaker stays closed (allowed=True)
                for expected_err in (1, 2):
                    r = sp.publish_post(
                        "$BTC held flat while $NEAR and $ARB moved. NFA.",
                        runner=fail_runner,
                        breaker_path=bp,
                        now_utc=t0,
                    )
                    self.assertEqual(r["status"], "image_upload_error")
                    cb = sp.check_circuit_breaker(breaker_path=bp, now_utc=t0)
                    self.assertTrue(cb["allowed"])
                    self.assertEqual(cb["consecutive_errors"], expected_err)

                # Error 3: opens breaker for 2 hours!
                r3 = sp.publish_post(
                    "$BTC held flat while $NEAR and $ARB moved. NFA.",
                    runner=fail_runner,
                    breaker_path=bp,
                    now_utc=t0,
                )
                self.assertEqual(r3["status"], "image_upload_error")
                self.assertEqual(calls, 3)

                cb_open = sp.check_circuit_breaker(
                    breaker_path=bp,
                    now_utc=t0 + datetime.timedelta(minutes=30),
                )
                self.assertFalse(cb_open["allowed"])
                self.assertTrue(cb_open["open"])
                self.assertEqual(cb_open["paused_until_utc"], "2027-01-02T12:00:00Z")

                # Calling publish_post while paused MUST NOT call runner
                r_blocked = sp.publish_post(
                    "$BTC held flat while $NEAR and $ARB moved. NFA.",
                    runner=fail_runner,
                    breaker_path=bp,
                    now_utc=t0 + datetime.timedelta(hours=1),
                )
                self.assertEqual(r_blocked["status"], "circuit_breaker_open")
                self.assertEqual(calls, 3, "Runner must NOT be invoked while circuit breaker is open!")

                # After 2h expires, breaker allows again; a clean success resets counter to 0
                t_after = t0 + datetime.timedelta(hours=2, seconds=1)
                self.assertTrue(sp.check_circuit_breaker(breaker_path=bp, now_utc=t_after)["allowed"])

                def ok_runner(cmd, **kwargs):
                    nonlocal calls
                    calls += 1
                    return types.SimpleNamespace(
                        returncode=0,
                        stdout="ID: 999888777\nLink: https://app.binance.com/uni-qr/cpos/999888777\n",
                        stderr="",
                    )

                r_ok = sp.publish_post(
                    "$BTC held flat while $NEAR and $ARB moved. NFA.",
                    runner=ok_runner,
                    breaker_path=bp,
                    now_utc=t_after,
                )
                self.assertEqual(r_ok["status"], "published")
                cb_reset = sp.check_circuit_breaker(breaker_path=bp, now_utc=t_after)
                self.assertTrue(cb_reset["allowed"])
                self.assertEqual(cb_reset["consecutive_errors"], 0)
                self.assertIsNone(cb_reset["paused_until_utc"])

                # Accumulate 2 errors, then HTTP 504 -> must NOT retry, must NOT increment, must reset to 0!
                sp.publish_post("$BTC $NEAR $ARB test. NFA.", runner=fail_runner, breaker_path=bp, now_utc=t_after)
                sp.publish_post("$BTC $NEAR $ARB test. NFA.", runner=fail_runner, breaker_path=bp, now_utc=t_after)
                self.assertEqual(sp.check_circuit_breaker(breaker_path=bp, now_utc=t_after)["consecutive_errors"], 2)

                calls_504 = 0

                def runner_504(cmd, **kwargs):
                    nonlocal calls_504
                    calls_504 += 1
                    return types.SimpleNamespace(
                        returncode=1,
                        stdout="Publishing...\n",
                        stderr="Failed: HTTP 504 Gateway Timeout\n",
                    )

                r_504 = sp.publish_post(
                    "$BTC $NEAR $ARB test. NFA.",
                    runner=runner_504,
                    breaker_path=bp,
                    now_utc=t_after,
                )
                self.assertEqual(calls_504, 1, "HTTP 504 MUST NOT be retried!")
                self.assertEqual(r_504["status"], "published_without_id")
                cb_after_504 = sp.check_circuit_breaker(breaker_path=bp, now_utc=t_after)
                self.assertTrue(cb_after_504["allowed"])
                self.assertEqual(cb_after_504["consecutive_errors"], 0)
        finally:
            if old_key is None:
                os.environ.pop("BINANCE_SQUARE_OPENAPI_KEY", None)
            else:
                os.environ["BINANCE_SQUARE_OPENAPI_KEY"] = old_key

    def test_6_circuit_breaker_account_restricted_24h_and_daily_quota_next_utc_midnight(self):
        t0 = datetime.datetime(2027, 1, 2, 14, 30, 0, tzinfo=datetime.timezone.utc)
        old_key = os.environ.get("BINANCE_SQUARE_OPENAPI_KEY")
        os.environ["BINANCE_SQUARE_OPENAPI_KEY"] = "bsq_test_1234567890abcd"
        try:
            # 6a. Account restriction codes 30008, 2000001, 2000002 -> 24h pause + alert_required=True
            for code in ("30008", "2000001", "2000002"):
                with tempfile.TemporaryDirectory() as tmpdir:
                    bp = os.path.join(tmpdir, "publish_circuit_breaker.json")

                    def restricted_runner(cmd, **kwargs):
                        return types.SimpleNamespace(
                            returncode=1,
                            stdout="",
                            stderr=f"Failed: API error [{code}]: Account restricted\n",
                        )

                    res = sp.publish_post(
                        "$BTC $NEAR $ARB test. NFA.",
                        runner=restricted_runner,
                        breaker_path=bp,
                        now_utc=t0,
                    )
                    self.assertEqual(res["status"], "account_restricted")
                    self.assertEqual(res["error_code"], code)
                    self.assertTrue(res["alert_required"])

                    cb_23h = sp.check_circuit_breaker(
                        breaker_path=bp,
                        now_utc=t0 + datetime.timedelta(hours=23, minutes=59),
                    )
                    self.assertFalse(cb_23h["allowed"])
                    self.assertEqual(cb_23h["paused_until_utc"], "2027-01-03T14:30:00Z")

                    cb_24h = sp.check_circuit_breaker(
                        breaker_path=bp,
                        now_utc=t0 + datetime.timedelta(hours=24, seconds=1),
                    )
                    self.assertTrue(cb_24h["allowed"])

            # 6b. Daily quota 220009 -> paused until 00:00:00 UTC next day
            with tempfile.TemporaryDirectory() as tmpdir:
                bp = os.path.join(tmpdir, "publish_circuit_breaker.json")

                def quota_runner(cmd, **kwargs):
                    return types.SimpleNamespace(
                        returncode=1,
                        stdout="",
                        stderr="Failed: API error [220009]: Daily quota exceeded\n",
                    )

                res = sp.publish_post(
                    "$BTC $NEAR $ARB test. NFA.",
                    runner=quota_runner,
                    breaker_path=bp,
                    now_utc=t0,
                )
                self.assertEqual(res["status"], "daily_quota_exceeded")
                self.assertEqual(res["error_code"], "220009")

                cb_before_midnight = sp.check_circuit_breaker(
                    breaker_path=bp,
                    now_utc=datetime.datetime(2027, 1, 2, 23, 59, 59, tzinfo=datetime.timezone.utc),
                )
                self.assertFalse(cb_before_midnight["allowed"])
                self.assertEqual(cb_before_midnight["paused_until_utc"], "2027-01-03T00:00:00Z")

                cb_at_midnight = sp.check_circuit_breaker(
                    breaker_path=bp,
                    now_utc=datetime.datetime(2027, 1, 3, 0, 0, 0, tzinfo=datetime.timezone.utc),
                )
                self.assertTrue(cb_at_midnight["allowed"])
        finally:
            if old_key is None:
                os.environ.pop("BINANCE_SQUARE_OPENAPI_KEY", None)
            else:
                os.environ["BINANCE_SQUARE_OPENAPI_KEY"] = old_key

    def test_7_scheduled_post_and_anomaly_radar_respect_circuit_breaker_and_alert_telegram(self):
        t0 = datetime.datetime(2027, 1, 2, 13, 30, 0, tzinfo=datetime.timezone.utc)
        with tempfile.TemporaryDirectory() as tmpdir:
            bp = os.path.join(tmpdir, "publish_circuit_breaker.json")
            chart_path = os.path.join(tmpdir, "chart.png")
            with open(chart_path, "wb") as fh:
                fh.write(b"\x89PNG\r\n\x1a\nfake")

            # Pre-open circuit breaker for 24h via 30008
            sp.record_publish_result(
                {"status": "account_restricted", "published": False, "error_code": "30008", "alert_required": True},
                breaker_path=bp,
                now_utc=t0,
            )

            publish_calls = 0

            def should_not_call_publish(text, image_path=None):
                nonlocal publish_calls
                publish_calls += 1
                return {"status": "published", "published": True, "post_id": "1", "post_url": "x"}

            # 7a. scheduled_post skips cleanly without calling API
            sched_state_path = os.path.join(tmpdir, "schedule_state.json")
            sched_out = sched.execute_scheduled_publish(
                slot="us_watchlist",
                date_vn="2027-01-02",
                template_id="us_1",
                major={"base": "BTC"},
                alt1={"base": "NEAR"},
                alt2={"base": "ARB"},
                post_text="$BTC $NEAR $ARB test post. NFA.",
                chart_png_path=chart_path,
                state=sched.load_schedule_state(sched_state_path),
                state_path=sched_state_path,
                published_dir=os.path.join(tmpdir, "pub_sched"),
                now_utc=t0 + datetime.timedelta(hours=1),
                publish_fn=should_not_call_publish,
                telegram_fn=None,
                breaker_path=bp,
            )
            self.assertEqual(sched_out["status"], "circuit_breaker_open")
            self.assertEqual(publish_calls, 0)

            # 7b. anomaly_radar skips cleanly without calling API
            anom_state_path = os.path.join(tmpdir, "anomaly_state.json")
            anom_out = ar.execute_anomaly_publish(
                lead={"base": "NEAR", "change_1h_pct": 8.2, "quote_vol_24h": 40_000_000.0},
                mode="spot_1h",
                regime="SPOT_LED_BREAKOUT",
                template_id="slb_1",
                cashtags=["$NEAR", "$BTC", "$ARB"],
                post_text="$NEAR $BTC $ARB test post. NFA.",
                chart_png_path=chart_path,
                state=ar.load_state(anom_state_path, "2027-01-02"),
                state_path=anom_state_path,
                published_dir=os.path.join(tmpdir, "pub_anom"),
                now=t0 + datetime.timedelta(hours=1),
                publish_fn=should_not_call_publish,
                telegram_fn=None,
                breaker_path=bp,
            )
            self.assertEqual(anom_out["status"], "circuit_breaker_open")
            self.assertEqual(publish_calls, 0)

            # 7c. When account_restricted (30008) occurs on a fresh breaker, callers send urgent Telegram alert
            bp2 = os.path.join(tmpdir, "breaker_alert.json")
            tg_alerts = []

            def restricted_publish(text, image_path=None):
                return {
                    "status": "account_restricted",
                    "published": False,
                    "error_code": "30008",
                    "post_id": None,
                    "post_url": None,
                    "retryable": False,
                    "alert_required": True,
                    "paused_until_utc": "2027-01-03T13:30:00Z",
                    "raw_output": "API error [30008]: Account restricted",
                }

            res_alert = sched.execute_scheduled_publish(
                slot="us_watchlist",
                date_vn="2027-01-02",
                template_id="us_1",
                major={"base": "BTC"},
                alt1={"base": "NEAR"},
                alt2={"base": "ARB"},
                post_text="$BTC $NEAR $ARB test post. NFA.",
                chart_png_path=chart_path,
                state=sched.load_schedule_state(sched_state_path),
                state_path=sched_state_path,
                published_dir=os.path.join(tmpdir, "pub_sched_2"),
                now_utc=t0,
                publish_fn=restricted_publish,
                telegram_fn=lambda msg: (tg_alerts.append(msg) or True),
                breaker_path=bp2,
            )
            self.assertEqual(res_alert["status"], "account_restricted")
            self.assertEqual(len(tg_alerts), 1)
            self.assertIn("30008", tg_alerts[0])

            tg_anom_alerts = []
            res_anom_alert = ar.execute_anomaly_publish(
                lead={"base": "NEAR", "change_1h_pct": 8.2, "quote_vol_24h": 40_000_000.0},
                mode="spot_1h",
                regime="SPOT_LED_BREAKOUT",
                template_id="slb_1",
                cashtags=["$NEAR", "$BTC", "$ARB"],
                post_text="$NEAR $BTC $ARB test post. NFA.",
                chart_png_path=chart_path,
                state=ar.load_state(anom_state_path, "2027-01-02"),
                state_path=anom_state_path,
                published_dir=os.path.join(tmpdir, "pub_anom_2"),
                now=t0,
                publish_fn=restricted_publish,
                telegram_fn=lambda msg: (tg_anom_alerts.append(msg) or True),
                breaker_path=bp2,
            )
            self.assertEqual(res_anom_alert["status"], "account_restricted")
            self.assertEqual(len(tg_anom_alerts), 1)
            self.assertIn("30008", tg_anom_alerts[0])


if __name__ == "__main__":
    unittest.main()
