#!/usr/bin/env python3
"""Unit tests for Growth Engine v4.0 Step 2 — Binance Official Announcements Radar:
  1. Bootstrap Seed safety: when data/announcements_state.json is missing or seen_ids is empty,
     seeds all existing article IDs and publishes 0 posts.
  2. Symbol extraction & clean post generation for all 3 categories:
     - Listing (catalog 48): 'Binance Futures Will Launch USDⓈ-Margined XYZUSDT Perpetual Contract'
     - Delisting (catalog 161): 'Notice of Removal of Spot Trading Pairs - ABC/USDT'
     - HODLer Airdrop (catalog 128): 'Introducing XYZ (XYZ) on Binance HODLer Airdrops'
     All pass sanitize_and_validate_post(), length 280-520 chars, 1-3 $cashtags, end with NFA.
  3. Filters stale (>6h) and noise announcements (fiat-only TRY/BRL/EUR/JPY pairs, maintenance),
     deduplicates seen_ids, enforces max 2 posts/UTC day, respects Circuit Breaker, and handles
     network/WAF errors cleanly without raising or crashing (exit code 0).
"""

import datetime
import json
import os
import re
import sys
import tempfile
import unittest
import urllib.error

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS_DIR = os.path.join(REPO_ROOT, "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import binance_announcements as ba  # noqa: E402
import square_publish as sp  # noqa: E402

CASHTAG_RE = re.compile(r"(?<![A-Za-z0-9])\$[A-Z]{2,10}\b")


def _article(
    art_id: str,
    title: str,
    catalog_id: int,
    release_dt: datetime.datetime,
    code: str | None = None,
) -> dict:
    return {
        "id": str(art_id),
        "code": code or f"code_{art_id}",
        "title": title,
        "release_date_ms": int(release_dt.timestamp() * 1000),
        "catalog_id": catalog_id,
        "category": ba.CATALOGS[catalog_id],
        "url": f"https://www.binance.com/en/support/announcement/detail/{code or f'code_{art_id}'}",
    }


class TestBinanceAnnouncementsRadar(unittest.TestCase):
    def test_1_bootstrap_seed_publishes_zero_posts_on_empty_or_missing_state(self):
        now = datetime.datetime(2027, 1, 2, 14, 30, 0, tzinfo=datetime.timezone.utc)
        recent = now - datetime.timedelta(minutes=20)
        articles = [
            _article("1001", "Binance Futures Will Launch USDⓈ-Margined XYZUSDT Perpetual Contract", 48, recent),
            _article("1002", "Notice of Removal of Spot Trading Pairs - ABC/USDT", 161, recent),
            _article("1003", "Introducing XYZ (XYZ) on Binance HODLer Airdrops", 128, recent),
        ]

        publish_calls = 0

        def should_not_publish(text, image_path=None):
            nonlocal publish_calls
            publish_calls += 1
            return {"status": "published", "published": True, "post_id": "1", "post_url": "x"}

        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = os.path.join(tmpdir, "announcements_state.json")
            breaker_path = os.path.join(tmpdir, "publish_circuit_breaker.json")

            out = ba.run_announcements_radar(
                dry_run=False,
                state_path=state_path,
                breaker_path=breaker_path,
                now_utc=now,
                fetch_fn=lambda: articles,
                publish_fn=should_not_publish,
                telegram_fn=None,
            )
            self.assertEqual(out["action"], "bootstrapped")
            self.assertEqual(out["published_count"], 0)
            self.assertEqual(publish_calls, 0)
            self.assertTrue(os.path.isfile(state_path))

            with open(state_path, "r", encoding="utf-8") as fh:
                saved = json.load(fh)
            self.assertEqual(set(saved["seen_ids"]), {"1001", "1002", "1003"})
            self.assertEqual(saved["daily_count_utc"], 0)

            # Also verify bootstrap when state file exists with empty seen_ids
            state_path_empty = os.path.join(tmpdir, "empty_seen.json")
            with open(state_path_empty, "w", encoding="utf-8") as fh:
                json.dump({"seen_ids": [], "date_utc": "2027-01-02", "daily_count_utc": 0}, fh)
            out2 = ba.run_announcements_radar(
                dry_run=False,
                state_path=state_path_empty,
                breaker_path=breaker_path,
                now_utc=now,
                fetch_fn=lambda: articles,
                publish_fn=should_not_publish,
                telegram_fn=None,
            )
            self.assertEqual(out2["action"], "bootstrapped")
            self.assertEqual(out2["published_count"], 0)
            self.assertEqual(publish_calls, 0)

    def test_2_extract_symbols_and_build_clean_posts_for_all_three_categories(self):
        now = datetime.datetime(2027, 1, 2, 14, 30, 0, tzinfo=datetime.timezone.utc)
        samples = [
            (
                48,
                "Binance Futures Will Launch USDⓈ-Margined XYZUSDT Perpetual Contract (API & VIP Ready)",
                ["$XYZ", "$BTC"],
            ),
            (
                161,
                "Notice of Removal of Spot Trading Pairs - ABC/USDT, DEF/USDT (UTC 03:00)",
                ["$ABC", "$DEF", "$BTC"],
            ),
            (
                128,
                "Introducing XYZ (XYZ) on Binance HODLer Airdrops! Earn XYZ With Retroactive BNB Simple Earn",
                ["$XYZ", "$BNB"],
            ),
        ]

        for cid, title, expected_tags in samples:
            art = _article(f"art_{cid}", title, cid, now)
            tags = ba.extract_announcement_symbols(title, art["category"])
            self.assertEqual(tags, expected_tags, f"Unexpected tags for {title!r}: {tags}")
            self.assertGreaterEqual(len(tags), 1)
            self.assertLessEqual(len(tags), 3)

            post = ba.build_announcement_post(art, symbols=tags)
            self.assertGreaterEqual(len(post), 280, f"Post too short ({len(post)}):\n{post}")
            self.assertLessEqual(len(post), 520, f"Post too long ({len(post)}):\n{post}")
            self.assertTrue(post.strip().endswith("NFA."), f"Post must end with NFA.:\n{post}")
            self.assertIn("?", post, f"Post must end with a short question:\n{post}")

            # Verify cashtags in rendered post: 1..3 total, exact match, no repeated '$'
            found_tags = CASHTAG_RE.findall(post)
            self.assertEqual(len(found_tags), len(expected_tags), f"Got {found_tags}\n{post}")
            self.assertEqual(set(found_tags), set(expected_tags))

            # Must pass Step 1 pre-publish shield cleanly
            shield = sp.sanitize_and_validate_post(post)
            self.assertTrue(shield["ok"], f"Shield rejected post: {shield}\n{post}")
            self.assertEqual(shield["stripped_headings"], 0)
            self.assertEqual(shield["dropped_hashtags"], [])
            self.assertEqual(shield["blocked_competitors"], [])

        # Stop-words must never be extracted as tokens, and cap must never exceed 3
        noisy_title = (
            "Binance Will List ALPHA (ALPHA), BETA (BETA), GAMMA (GAMMA) "
            "with USD USDT USDC FDUSD API VIP APR UTC PERP SPOT MARGIN"
        )
        capped = ba.extract_announcement_symbols(noisy_title, "listing")
        self.assertLessEqual(len(capped), 3)
        self.assertEqual(capped, ["$ALPHA", "$BETA", "$BTC"])

    def test_3_filters_stale_noise_duplicates_daily_cap_breaker_and_network_errors(self):
        now = datetime.datetime(2027, 1, 2, 15, 0, 0, tzinfo=datetime.timezone.utc)
        fresh = now - datetime.timedelta(hours=1)
        stale = now - datetime.timedelta(hours=7)

        # 3a. Noise filter checks
        self.assertTrue(
            ba.is_noise_announcement(
                "Binance Will Add BTC/TRY, ETH/BRL and SOL/EUR Spot Trading Pairs", "listing"
            )
        )
        self.assertTrue(
            ba.is_noise_announcement(
                "Notice on New JPY Trading Pairs & Trading Bots Services on Binance Spot", "listing"
            )
        )
        self.assertTrue(
            ba.is_noise_announcement(
                "Scheduled System Maintenance & Wallet Upgrade Notice (2027-01-02)", "listing"
            )
        )
        self.assertFalse(
            ba.is_noise_announcement(
                "Binance Futures Will Launch USDⓈ-Margined XYZUSDT Perpetual Contract", "listing"
            )
        )
        self.assertFalse(
            ba.is_noise_announcement(
                "Notice of Removal of Spot Trading Pairs - ABC/USDT", "delisting"
            )
        )
        self.assertFalse(
            ba.is_noise_announcement(
                "Introducing XYZ (XYZ) on Binance HODLer Airdrops", "airdrop"
            )
        )

        # 3b. Stale (>6h), already seen, noise, and max 2/day UTC cap
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = os.path.join(tmpdir, "announcements_state.json")
            breaker_path = os.path.join(tmpdir, "publish_circuit_breaker.json")
            with open(state_path, "w", encoding="utf-8") as fh:
                json.dump(
                    {
                        "seen_ids": ["already_seen"],
                        "date_utc": "2027-01-02",
                        "daily_count_utc": 0,
                        "last_published_at": None,
                        "history": [],
                    },
                    fh,
                )

            feed = [
                _article("already_seen", "Binance Futures Will Launch OLDUSDT Perpetual Contract", 48, fresh),
                _article("stale_1", "Binance Futures Will Launch STALEUSDT Perpetual Contract", 48, stale),
                _article("noise_fiat", "Binance Will Add BTC/TRY and ETH/EUR Trading Pairs", 48, fresh),
                _article("noise_maint", "Scheduled System Maintenance Notice (2027-01-02)", 48, fresh),
                _article("new_1", "Binance Futures Will Launch USDⓈ-Margined ONEUSDT Perpetual Contract", 48, fresh),
                _article("new_2", "Notice of Removal of Spot Trading Pairs - TWO/USDT", 161, fresh),
                _article("new_3", "Introducing THREE (THREE) on Binance HODLer Airdrops", 128, fresh),
            ]

            published_posts = []
            tg_messages = []

            def fake_publish(text, image_path=None):
                pid = str(9000 + len(published_posts) + 1)
                published_posts.append(text)
                return {
                    "status": "published",
                    "published": True,
                    "error_code": None,
                    "post_id": pid,
                    "post_url": f"https://app.binance.com/uni-qr/cpos/{pid}",
                    "retryable": False,
                    "alert_required": False,
                }

            out = ba.run_announcements_radar(
                dry_run=False,
                state_path=state_path,
                breaker_path=breaker_path,
                now_utc=now,
                fetch_fn=lambda: feed,
                publish_fn=fake_publish,
                telegram_fn=lambda msg: (tg_messages.append(msg) or True),
            )
            # Only 2 published due to daily UTC cap (new_3 held back), stale/noise/seen skipped
            self.assertEqual(out["published_count"], 2)
            self.assertEqual(len(published_posts), 2)
            self.assertEqual(len(tg_messages), 2)
            self.assertIn("https://app.binance.com/uni-qr/cpos/9001", tg_messages[0])
            self.assertIn("https://app.binance.com/uni-qr/cpos/9002", tg_messages[1])

            with open(state_path, "r", encoding="utf-8") as fh:
                saved = json.load(fh)
            self.assertEqual(saved["daily_count_utc"], 2)
            self.assertIn("new_1", saved["seen_ids"])
            self.assertIn("new_2", saved["seen_ids"])
            self.assertIsNotNone(saved["last_published_at"])

            # Re-running same UTC day must publish 0 (daily cap reached)
            out_cap = ba.run_announcements_radar(
                dry_run=False,
                state_path=state_path,
                breaker_path=breaker_path,
                now_utc=now + datetime.timedelta(minutes=5),
                fetch_fn=lambda: feed,
                publish_fn=fake_publish,
                telegram_fn=None,
            )
            self.assertEqual(out_cap["published_count"], 0)
            self.assertEqual(len(published_posts), 2)

            # 3c. Circuit Breaker open -> skips cleanly without calling publish_fn
            next_day = now + datetime.timedelta(days=1)
            sp.record_publish_result(
                {"status": "account_restricted", "published": False, "error_code": "30008", "alert_required": True},
                breaker_path=breaker_path,
                now_utc=next_day - datetime.timedelta(hours=1),
            )
            fresh_next = next_day - datetime.timedelta(minutes=10)
            cb_calls = 0

            def cb_publish(text, image_path=None):
                nonlocal cb_calls
                cb_calls += 1
                return {"status": "published", "published": True, "post_id": "1", "post_url": "x"}

            out_cb = ba.run_announcements_radar(
                dry_run=False,
                state_path=state_path,
                breaker_path=breaker_path,
                now_utc=next_day,
                fetch_fn=lambda: [
                    _article("new_cb", "Binance Futures Will Launch CBUSDT Perpetual Contract", 48, fresh_next)
                ],
                publish_fn=cb_publish,
                telegram_fn=None,
            )
            self.assertEqual(out_cb["action"], "circuit_breaker_open")
            self.assertEqual(out_cb["published_count"], 0)
            self.assertEqual(cb_calls, 0)

        # 3d. Network/WAF errors on CMS fetch return [] silently without crashing
        def failing_urlopen(req, timeout=10):
            raise urllib.error.URLError("Simulated WAF / network timeout")

        fetched = ba.fetch_all_announcements(urlopen_fn=failing_urlopen)
        self.assertEqual(fetched, [])


if __name__ == "__main__":
    unittest.main()
