#!/usr/bin/env python3
"""Unit tests for Daily Copilot Section 2 (Manual Widget Post) upgrades:
  1. 12h cooldown avoids symbols published in queue/published/ and data/anomaly_state.json
     (falling back only if no fresh eligible altcoins remain).
  2. Exact 3 total $cashtag occurrences ($ALT1, $ALT2, $BTC — each with '$' once in
     paragraph 1, bare symbols in paragraphs 2-4), mobile-friendly 4-paragraph layout
     within 380-600 chars.
  3. Zero unverifiable micro-metrics (Taker Buy, hourly volume, hourly pace, 4h perp OI,
     stablecoin 7d) and zero competitor exchange names in Section 2 text.
  4. Direction consistency: sentiment label (Tăng giá / Giảm giá), action guide line,
     and post directional wording match $ALT1's 24h change sign.
"""

import datetime
import html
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

import daily_copilot as dc  # noqa: E402

CASHTAG_RE = re.compile(r"(?<![A-Za-z0-9])\$[A-Z]{2,10}\b")


def _make_coin(
    base: str,
    price: float,
    change_24h_pct: float,
    quote_vol_24h: float,
    low_24h: float | None = None,
    high_24h: float | None = None,
) -> dict:
    return {
        "base": base,
        "symbol": f"{base}USDT",
        "has_spot": True,
        "price": price,
        "change_24h_pct": change_24h_pct,
        "quote_vol_24h": quote_vol_24h,
        "low_24h": low_24h if low_24h is not None else round(price * 0.90, 6),
        "high_24h": high_24h if high_24h is not None else round(price * 1.10, 6),
        "funding_8h_eq_pct": -0.45,
        "open_interest_usd": 3_200_000.0,
        "orderflow": {
            "taker_buy_pct_24h": 57.0,
            "vol_spike_ratio": 0.3,
            "is_7d_high_breakout": True,
            "oi_delta_4h_pct": 12.4,
            "regime": "SPOT_LED_BREAKOUT",
        },
    }


def _make_btc() -> dict:
    return {
        "base": "BTC",
        "symbol": "BTCUSDT",
        "has_spot": True,
        "price": 50_900.0,
        "change_24h_pct": 1.2,
        "quote_vol_24h": 1_380_000_000.0,
        "high_24h": 51_400.0,
        "low_24h": 49_800.0,
        "funding_8h_eq_pct": 0.01,
        "open_interest_usd": 2_760_000_000.0,
        "orderflow": {
            "taker_buy_pct_24h": 51.0,
            "vol_spike_ratio": 0.9,
            "regime": "ACTIVE_ROTATION",
        },
    }


def _make_macro() -> dict:
    return {
        "fear_greed": {"value": 19, "classification": "Extreme Fear", "delta_1d": -2},
        "stablecoins": {
            "stablecoin_7d_change_usd": -150_000_000.0,
            "stablecoin_7d_change_pct": -0.05,
        },
        "dex_volume": {"dex_vol_24h_usd": 5_400_000_000.0, "dex_vol_change_1d_pct": 18.0},
        "deribit_options": {
            "btc_dvol": 58.2,
            "btc_put_call_oi_ratio": 0.64,
            "btc_max_pain_usd": 50_000.0,
            "btc_max_pain_expiry": "Jan 2",
        },
        "polymarket_odds": [
            {"question": "Will the Fed cut rates in January?", "yes_prob_pct": 22.0}
        ],
    }


class TestDailyCopilotManualWidget(unittest.TestCase):
    def test_1_avoids_coins_published_in_last_12h_from_published_dir_and_anomaly_state(self):
        now = datetime.datetime(2026, 12, 31, 13, 30, 0, tzinfo=datetime.timezone.utc)
        with tempfile.TemporaryDirectory() as tmpdir:
            pub_dir = os.path.join(tmpdir, "published")
            os.makedirs(pub_dir, exist_ok=True)

            # Recent published post (2h ago via mtime, no Published-At-UTC header) -> blocks HOME & ENJ
            recent_mtime_file = os.path.join(pub_dir, "2026-12-31_1830_post.md")
            with open(recent_mtime_file, "w", encoding="utf-8") as fh:
                fh.write("$HOME rallied +20% while $ENJ jumped +15% and $BTC held flat. NFA.\n")
            two_h_ago = (now - datetime.timedelta(hours=2)).timestamp()
            os.utime(recent_mtime_file, (two_h_ago, two_h_ago))

            # Recent published post with Published-At-UTC (5h ago) -> blocks STRK
            recent_hdr_file = os.path.join(pub_dir, "2026-12-31_1530_us.md")
            with open(recent_hdr_file, "w", encoding="utf-8") as fh:
                fh.write(
                    "$STRK moved +18% against $BTC.\n\n---\nPublished-At-UTC: 2026-12-31T08:30:00Z\n"
                )
            now_ts = now.timestamp()
            os.utime(recent_hdr_file, (now_ts, now_ts))

            # Stale published post (>12h old via Published-At-UTC, even with fresh git-checkout mtime)
            # -> MUST NOT block NEAR
            stale_hdr_file = os.path.join(pub_dir, "2026-12-30_0730_daily_close.md")
            with open(stale_hdr_file, "w", encoding="utf-8") as fh:
                fh.write(
                    "$NEAR climbed +12% while $BTC held steady.\n\n---\nPublished-At-UTC: 2026-12-30T01:30:00Z\n"
                )
            os.utime(stale_hdr_file, (now_ts, now_ts))

            # Stale file without header (>15h ago via mtime) -> MUST NOT block ARB
            stale_mtime_file = os.path.join(pub_dir, "old_no_header.md")
            with open(stale_mtime_file, "w", encoding="utf-8") as fh:
                fh.write("$ARB moved +9% while $BTC held steady.\n")
            fifteen_h_ago = (now - datetime.timedelta(hours=15)).timestamp()
            os.utime(stale_mtime_file, (fifteen_h_ago, fifteen_h_ago))

            # anomaly_state.json with PROVE within 12h and BANANA >24h ago
            anom_path = os.path.join(tmpdir, "anomaly_state.json")
            with open(anom_path, "w", encoding="utf-8") as fh:
                json.dump(
                    {
                        "coin_cooldowns": {
                            "PROVE": "2026-12-31T10:00:00Z",
                            "BANANA": "2026-12-30T06:00:00Z",
                        },
                        "history": [
                            {
                                "published_at_utc": "2026-12-31T10:00:00Z",
                                "coin": "PROVE",
                                "cashtags": ["$PROVE", "$BTC", "$INIT"],
                            },
                            {
                                "published_at_utc": "2026-12-30T06:00:00Z",
                                "coin": "BANANA",
                                "cashtags": ["$BANANA", "$BTC", "$FRAX"],
                            },
                        ],
                    },
                    fh,
                )

            recent = dc.collect_recent_auto_published_symbols(
                now_utc=now,
                published_dir=pub_dir,
                anomaly_state_path=anom_path,
                window_hours=12.0,
            )
            self.assertEqual(recent, {"HOME", "ENJ", "STRK", "PROVE", "INIT"})

            # Spot market where recent coins have huge moves, while NEAR and ARB are fresh >= $10M vol
            spot_map = {
                "BTC": _make_btc(),
                "HOME": _make_coin("HOME", 0.012, 42.0, 65_000_000.0),
                "ENJ": _make_coin("ENJ", 0.021, 39.5, 40_000_000.0),
                "STRK": _make_coin("STRK", 0.082, 22.1, 55_000_000.0),
                "PROVE": _make_coin("PROVE", 0.60, -18.0, 30_000_000.0),
                "INIT": _make_coin("INIT", 0.25, -15.0, 25_000_000.0),
                "NEAR": _make_coin("NEAR", 3.42, 14.8, 48_000_000.0),
                "ARB": _make_coin("ARB", 0.812, -9.4, 32_000_000.0),
                "TINY": _make_coin("TINY", 0.15, 50.0, 2_000_000.0),  # < $10M vol
            }

            alt1, alt2 = dc.select_manual_widget_altcoins(spot_map, recent)
            picked = {alt1["base"], alt2["base"]}
            self.assertEqual(picked, {"NEAR", "ARB"})
            self.assertTrue(picked.isdisjoint(recent))

            # Fallback check: when ALL coins are in recent_symbols, still returns 2 distinct valid altcoins
            only_recent_map = {
                "BTC": _make_btc(),
                "HOME": _make_coin("HOME", 0.012, 42.0, 65_000_000.0),
                "ENJ": _make_coin("ENJ", 0.021, 39.5, 40_000_000.0),
            }
            fb1, fb2 = dc.select_manual_widget_altcoins(only_recent_map, recent)
            self.assertEqual({fb1["base"], fb2["base"]}, {"HOME", "ENJ"})

    def test_2_exact_three_unique_cashtags_with_btc_dollar_and_length_bounds(self):
        btc_up = _make_btc()
        btc_down = dict(_make_btc(), change_24h_pct=-2.4)
        macro = _make_macro()
        cases = [
            (_make_coin("NEAR", 3.42, 14.8, 64_200_000.0, 2.95, 3.58), _make_coin("ARB", 0.812, 9.4, 48_500_000.0)),
            (_make_coin("NEAR", 3.42, -11.4, 64_200_000.0, 3.20, 3.95), _make_coin("ARB", 0.812, 6.2, 48_500_000.0)),
            (_make_coin("PEPE", 0.0000123, -14.2, 125_000_000.0, 0.0000101, 0.0000145), _make_coin("SHIB", 0.0000145, -7.8, 98_500_000.0)),
            (_make_coin("TAO", 312.5, 8.6, 52_000_000.0, 285.0, 320.0), _make_coin("SUI", 1.85, -5.1, 88_000_000.0)),
        ]
        for btc in (btc_up, btc_down):
            for alt1, alt2 in cases:
                for m in (macro, {"fear_greed": None}):
                    post = dc.build_manual_widget_post(alt1, btc, m, secondary=alt2)
                    all_matches = CASHTAG_RE.findall(post)
                    expected = {f"${alt1['base']}", f"${alt2['base']}", "$BTC"}
                    self.assertEqual(
                        len(all_matches),
                        3,
                        f"Expected exact 3 total $cashtag occurrences, got {len(all_matches)} ({all_matches})\n{post}",
                    )
                    self.assertEqual(
                        set(all_matches),
                        expected,
                        f"Expected exact 3 unique tags {expected}, got {set(all_matches)}\n{post}",
                    )
                    paragraphs = [p for p in post.strip().split("\n\n") if p.strip()]
                    self.assertEqual(len(paragraphs), 4, f"Expected 4 paragraphs, got {len(paragraphs)}:\n{post}")
                    p1_matches = CASHTAG_RE.findall(paragraphs[0])
                    self.assertEqual(
                        len(p1_matches),
                        3,
                        f"Expected all 3 $cashtags in paragraph 1, got {p1_matches}\n{post}",
                    )
                    self.assertEqual(set(p1_matches), expected)
                    self.assertIn("$BTC", paragraphs[0])
                    self.assertIsNone(
                        re.search(r"(?<!\$)\bBTC\b", paragraphs[0]),
                        f"Found bare BTC without '$' in paragraph 1:\n{paragraphs[0]}",
                    )
                    rest = "\n\n".join(paragraphs[1:])
                    self.assertEqual(
                        CASHTAG_RE.findall(rest),
                        [],
                        f"Found repeated $cashtag(s) in paragraphs 2-4:\n{rest}",
                    )
                    self.assertGreaterEqual(len(post), 380, f"Post too short ({len(post)} chars):\n{post}")
                    self.assertLessEqual(len(post), 600, f"Post too long ({len(post)} chars):\n{post}")
                    self.assertTrue(post.strip().endswith("NFA."), f"Post must end with NFA.:\n{post}")
                    self.assertNotIn("stood out today", post.lower())

    def test_3_no_unverifiable_micro_metrics_or_competitor_names_in_section_2(self):
        btc = _make_btc()
        macro = _make_macro()
        alt1 = _make_coin("NEAR", 3.42, 14.8, 64_200_000.0, 2.95, 3.58)
        alt2 = _make_coin("ARB", 0.812, -6.5, 48_500_000.0, 0.78, 0.89)

        for a1 in (alt1, _make_coin("NEAR", 3.42, -14.8, 64_200_000.0, 3.10, 4.05)):
            post = dc.build_manual_widget_post(a1, btc, macro, secondary=alt2)
            lower = post.lower()
            forbidden_terms = (
                "taker buy",
                "taker flow",
                "hourly volume",
                "hourly pace",
                "4h perp oi",
                "4h oi",
                "stablecoin",
                "deribit",
                "polymarket",
                "hyperliquid",
                "bybit",
                "okx",
                "coinbase",
            )
            for term in forbidden_terms:
                self.assertNotIn(
                    term,
                    lower,
                    f"Forbidden term {term!r} found in manual widget post:\n{post}",
                )

    def test_4_sentiment_label_and_action_guide_match_alt1_24h_direction(self):
        btc = _make_btc()
        macro = _make_macro()
        alt2 = _make_coin("ARB", 0.812, 4.2, 48_500_000.0)

        for pct_24h, expected_label, forbidden_pattern, required_pattern in (
            (
                14.8,
                "Tăng giá",
                r"\$near\s+(?:slid|dropped|fell|pulled back)",
                r"\$near\s+(?:rallied|climbed|pushed|rose)",
            ),
            (
                -11.4,
                "Giảm giá",
                r"\$near\s+(?:rallied|climbed|surged|jumped)",
                r"\$near\s+(?:slid|dropped|fell|pulled back)",
            ),
        ):
            alt1 = _make_coin("NEAR", 3.42, pct_24h, 64_200_000.0, 2.95, 3.95)
            self.assertEqual(dc.get_widget_sentiment_label(alt1), expected_label)

            brief = {
                "timestamp_utc": "2026-12-31 12:30 UTC",
                "timestamp_vn": "2026-12-31 19:30 VN",
                "day_ordinal": 739981,
                "btc": btc,
                "top3": [alt1, alt2],
                "spotlight": alt1,
                "widget_peer": alt2,
                "macro_onchain": macro,
                "opportunities": [],
            }
            orig_fetch = dc.fetch_square_posts_for_symbol
            dc.fetch_square_posts_for_symbol = lambda sym, limit=2: []
            try:
                msg = dc.assemble_copilot_message(brief)
            finally:
                dc.fetch_square_posts_for_symbol = orig_fetch

            # Validate Telegram HTML chunks
            for chunk in dc.split_telegram_chunks(msg):
                dc.validate_telegram_html(chunk, max_chars=4000)

            unescaped = html.unescape(msg)
            expected_guide = (
                f"👉 Dán bài -> Gắn Widget nến NEAR/USDT -> Chọn nhãn {expected_label} -> "
                f"Đăng (nên đăng trước 20:00 hoặc sau 21:00 để tránh sát bài 20:30)"
            )
            self.assertIn(expected_guide, unescaped)

            # Inspect Section 2 <pre> block directly
            pre_blocks = re.findall(r"<pre>(.*?)</pre>", msg, flags=re.DOTALL)
            widget_text = html.unescape(pre_blocks[-1])
            first_para_lower = widget_text.split("\n\n")[0].lower()
            self.assertIsNone(
                re.search(forbidden_pattern, first_para_lower),
                f"Contradictory verb for {pct_24h}% in:\n{widget_text}",
            )
            self.assertIsNotNone(
                re.search(required_pattern, first_para_lower),
                f"Missing matching directional verb for {pct_24h}% in:\n{widget_text}",
            )

    def test_5_negative_hook_matches_btc_direction(self):
        macro = _make_macro()
        alt1 = _make_coin("ZEC", 38.4, -9.2, 54_000_000.0, 36.1, 42.8)
        alt2 = _make_coin("ENA", 0.512, -7.4, 71_000_000.0, 0.49, 0.56)

        # When alt1, alt2, and BTC are all negative -> "altcoin selling is outpacing majors"
        for btc_pct in (-0.8, -3.4):
            btc_red = dict(_make_btc(), change_24h_pct=btc_pct)
            post = dc.build_manual_widget_post(alt1, btc_red, macro, secondary=alt2)
            p1 = post.split("\n\n")[0]
            self.assertIn("altcoin selling is outpacing majors.", p1)
            self.assertNotIn("altcoin pressure splits from majors", p1)
            all_matches = CASHTAG_RE.findall(post)
            self.assertEqual(len(all_matches), 3, f"Got {all_matches}\n{post}")

            # Also verify no-secondary fallback when both alt1 and BTC are negative
            post_single = dc.build_manual_widget_post(alt1, btc_red, macro, secondary=None)
            p1_single = post_single.split("\n\n")[0]
            self.assertIn("altcoin selling is outpacing majors.", p1_single)
            self.assertNotIn("altcoin pressure splits from majors", p1_single)
            self.assertEqual(len(CASHTAG_RE.findall(post_single)), 2)

        # When altcoins are negative while BTC is positive -> "altcoin pressure splits from majors."
        btc_green = dict(_make_btc(), change_24h_pct=1.2)
        post_split = dc.build_manual_widget_post(alt1, btc_green, macro, secondary=alt2)
        p1_split = post_split.split("\n\n")[0]
        self.assertIn("altcoin pressure splits from majors.", p1_split)
        self.assertNotIn("altcoin selling is outpacing majors", p1_split)


if __name__ == "__main__":
    unittest.main()
