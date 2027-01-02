#!/usr/bin/env python3
"""Growth Engine v4.0 Step 2 — Official Binance Announcements Radar ($0, Pure Python stdlib).

Monitors Binance's public CMS announcements endpoint (zero API keys required) for the
3 highest-intent 60-second trading catalyst catalogs:
  - catalogId=48  : New Cryptocurrency Listing (Spot / Futures / Perpetuals)
  - catalogId=161 : Delisting (Pair / Token Removals)
  - catalogId=128 : Crypto Airdrop (Binance HODLer Airdrops)

Safety & Protection:
  - Bootstrap Seed on first run (missing state file or empty seen_ids): seeds all
    current article IDs into data/announcements_state.json and publishes 0 posts.
  - Only publishes brand-new announcements (not in seen_ids) with releaseDate within
    the last 6 hours, after filtering out non-crypto noise (fiat-only TRY/BRL/EUR/JPY
    pair additions and system/wallet maintenance notices).
  - Hard cap: maximum 2 announcement posts per UTC day.
  - Clean 1-3 $cashtag extraction (paired with $BNB for HODLer Airdrops or $BTC for
    Listing/Delisting), neutral 280-520 char copy anchored strictly to official title
    and UTC timestamp + NFA.
  - Passes through Step 1 shield: sanitize_and_validate_post(), check_circuit_breaker(),
    and publish_post() / record_publish_result() in scripts/square_publish.py.
  - All CMS network/timeout/WAF errors are caught silently (logged as warnings, exit 0)
    so this module NEVER breaks .github/workflows/anomaly-radar.yml.
"""

from __future__ import annotations

import argparse
import datetime
import gzip
import json
import os
import re
import sys
import urllib.request
from typing import Any, Callable

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(SCRIPTS_DIR)
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

from fetch_market_data import USER_AGENT  # noqa: E402
from square_publish import (  # noqa: E402
    check_circuit_breaker,
    publish_post,
    sanitize_and_validate_post,
)

CATALOGS: dict[int, str] = {
    48: "listing",
    161: "delisting",
    128: "airdrop",
}

CMS_QUERY_URL_TEMPLATE = (
    "https://www.binance.com/bapi/composite/v1/public/cms/article/list/query"
    "?type=1&pageNo=1&pageSize=10&catalogId={catalog_id}"
)

DEFAULT_STATE_PATH = os.path.join(REPO_ROOT, "data", "announcements_state.json")
MAX_AGE_HOURS = 6.0
MAX_DAILY_POSTS = 2
MAX_SEEN_IDS = 500
HTTP_TIMEOUT_SECONDS = 10

MIN_POST_CHARS = 280
MAX_POST_CHARS = 520

STOP_WORDS: frozenset[str] = frozenset(
    {
        "USD",
        "USDT",
        "USDC",
        "FDUSD",
        "TUSD",
        "BUSD",
        "USDE",
        "DAI",
        "USDS",
        "USDP",
        "API",
        "VIP",
        "APR",
        "APY",
        "UTC",
        "PERP",
        "SPOT",
        "MARGIN",
        "ETF",
        "NFT",
        "TRY",
        "BRL",
        "EUR",
        "JPY",
        "GBP",
        "AUD",
        "CAD",
        "CHF",
        "ARS",
        "COP",
        "MXN",
        "PLN",
        "RON",
        "UAH",
        "ZAR",
        "NGN",
        "CZK",
        "AED",
        "KZT",
        "NEW",
        "THE",
        "FOR",
        "AND",
        "WITH",
        "FROM",
        "WILL",
        "ON",
        "IN",
        "OF",
        "TO",
        "AT",
        "EARN",
        "SIMPLE",
        "LOAN",
        "LOANS",
        "BOT",
        "BOTS",
        "AUTO",
        "HODL",
        "HODLER",
    }
)

FIAT_CODES: frozenset[str] = frozenset(
    {
        "TRY",
        "BRL",
        "EUR",
        "JPY",
        "ARS",
        "COP",
        "MXN",
        "PLN",
        "RON",
        "UAH",
        "ZAR",
        "NGN",
        "GBP",
        "AUD",
        "CHF",
        "CZK",
        "AED",
        "KZT",
        "IDR",
        "VND",
    }
)

MAINTENANCE_NOISE_RE = re.compile(
    r"\b(?:"
    r"system\s+(?:maintenance|upgrade)|"
    r"scheduled\s+(?:system\s+)?(?:maintenance|upgrade)|"
    r"wallet\s+maintenance|"
    r"api\s+(?:maintenance|upgrade|update)|"
    r"service\s+(?:maintenance|suspension)|"
    r"temporary\s+maintenance|"
    r"network\s+upgrade\s+and\s+hard\s+fork|"
    r"tick\s+size|"
    r"leverage\s+and\s+margin\s+tiers|"
    r"funding\s+rate\s+settlement\s+frequency"
    r")\b",
    re.IGNORECASE,
)

FIAT_PAIR_RE = re.compile(
    r"\b[A-Z0-9]{2,10}/(?:" + "|".join(sorted(FIAT_CODES)) + r")\b"
)
FIAT_MENTION_RE = re.compile(
    r"\b(?:" + "|".join(sorted(FIAT_CODES)) + r")\b"
)
CRYPTO_PAIR_RE = re.compile(
    r"\b[A-Z0-9]{2,12}(?:/|\b)(?:USDT|USDC|FDUSD|BTC|ETH|BNB)\b|\b[A-Z0-9]{2,10}(?:USDT|USDC|FDUSD)\b"
)
DIRECT_CRYPTO_CATALYST_RE = re.compile(
    r"\b(?:will\s+list|introducing|hodler\s+airdrop|perpetual\s+contract|will\s+delist|launchpool|megadrop)\b",
    re.IGNORECASE,
)

PAREN_SYMBOL_RE = re.compile(r"\(([A-Z]{2,10})\)")
SLASH_PAIR_RE = re.compile(r"\b([A-Z]{2,10})/(?:USDT|USDC|FDUSD|BTC|ETH|BNB)\b")
CONCAT_PAIR_RE = re.compile(r"\b(?:1000)?([A-Z]{2,10})(?:USDT|USDC|FDUSD)\b")
ACTION_SYMBOL_RE = re.compile(
    r"\b(?:Will\s+(?:List|Delist)|Delist(?:ing)?\s+(?:Collateral\s+Assets?:\s*)?)"
    r"([A-Z]{2,10})(?:\s*(?:,|and)\s*([A-Z]{2,10}))?"
)
VALID_SYMBOL_RE = re.compile(r"^[A-Z]{2,10}$")


def utc_now(now_utc: datetime.datetime | None = None) -> datetime.datetime:
    if now_utc is None:
        return datetime.datetime.now(datetime.timezone.utc)
    if now_utc.tzinfo is None:
        return now_utc.replace(tzinfo=datetime.timezone.utc)
    return now_utc.astimezone(datetime.timezone.utc)


def iso_utc(dt: datetime.datetime) -> str:
    return utc_now(dt).strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch_catalog_articles(
    catalog_id: int,
    urlopen_fn: Callable[..., Any] = urllib.request.urlopen,
) -> list[dict[str, Any]]:
    """Fetch latest articles for a single Binance CMS catalogId. Never raises."""
    url = CMS_QUERY_URL_TEMPLATE.format(catalog_id=catalog_id)
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json",
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "gzip",
    }
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urlopen_fn(req, timeout=HTTP_TIMEOUT_SECONDS) as resp:
            status = getattr(resp, "status", resp.getcode())
            if status != 200:
                print(
                    f"[WARN] Binance CMS catalog {catalog_id} returned HTTP {status}.",
                    file=sys.stderr,
                )
                return []
            raw = resp.read()
            encoding = (resp.headers.get("Content-Encoding") or "").lower() if hasattr(resp, "headers") else ""
            if "gzip" in encoding or (len(raw) >= 2 and raw[:2] == b"\x1f\x8b"):
                raw = gzip.decompress(raw)
            payload = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        print(
            f"[WARN] Failed fetching Binance CMS catalog {catalog_id}: {exc}",
            file=sys.stderr,
        )
        return []

    if not isinstance(payload, dict):
        return []

    catalogs = (payload.get("data") or {}).get("catalogs")
    if not isinstance(catalogs, list):
        return []

    category = CATALOGS.get(catalog_id, "announcement")
    results: list[dict[str, Any]] = []
    seen_local: set[str] = set()

    for cat in catalogs:
        if not isinstance(cat, dict):
            continue
        articles = cat.get("articles")
        if not isinstance(articles, list):
            continue
        for art in articles:
            if not isinstance(art, dict):
                continue
            art_id = str(art.get("id") or art.get("code") or "").strip()
            code = str(art.get("code") or "").strip()
            title = re.sub(r"\s+", " ", str(art.get("title") or "")).strip()
            if not art_id or not title or art_id in seen_local:
                continue
            seen_local.add(art_id)
            try:
                release_ms = int(art.get("releaseDate") or 0)
            except (TypeError, ValueError):
                release_ms = 0
            results.append(
                {
                    "id": art_id,
                    "code": code,
                    "title": title,
                    "release_date_ms": release_ms,
                    "catalog_id": catalog_id,
                    "category": category,
                    "url": (
                        f"https://www.binance.com/en/support/announcement/detail/{code}"
                        if code
                        else ""
                    ),
                }
            )
    return results


def fetch_all_announcements(
    urlopen_fn: Callable[..., Any] = urllib.request.urlopen,
) -> list[dict[str, Any]]:
    """Fetch and merge announcements across catalogs 48, 161, and 128, newest-first."""
    merged: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for cid in CATALOGS:
        for art in fetch_catalog_articles(cid, urlopen_fn=urlopen_fn):
            if art["id"] not in seen_ids:
                seen_ids.add(art["id"])
                merged.append(art)
    merged.sort(key=lambda a: int(a.get("release_date_ms") or 0), reverse=True)
    return merged


def is_noise_announcement(title: str, category: str = "listing") -> bool:
    """Filter out non-trading-catalyst notices (system maintenance, fiat-only pairs)."""
    clean = re.sub(r"\s+", " ", str(title or "")).strip()
    if not clean:
        return True

    if MAINTENANCE_NOISE_RE.search(clean):
        return True

    has_fiat = bool(FIAT_PAIR_RE.search(clean) or (
        FIAT_MENTION_RE.search(clean) and re.search(r"\btrading\s+pairs?\b", clean, re.IGNORECASE)
    ))
    has_crypto_pair = bool(CRYPTO_PAIR_RE.search(clean))
    has_direct_catalyst = bool(DIRECT_CRYPTO_CATALYST_RE.search(clean))

    # Fiat-only pair notices (e.g., TRY/BRL/EUR/JPY pairs without USDT/USDC/FDUSD or new listing)
    if has_fiat and not has_crypto_pair and not has_direct_catalyst:
        return True

    return False


def extract_announcement_symbols(title: str, category: str = "listing") -> list[str]:
    """Extract 1-3 valid $cashtags from an official Binance announcement title.

    Extracts tickers from `(XYZ)`, `XYZ/USDT`, `XYZUSDT`, or explicit List/Delist
    phrases, filters stop-words, and pairs with `$BNB` (airdrop) or `$BTC`
    (listing/delisting) capped strictly at 3 total `$cashtag`s.
    """
    clean = re.sub(r"\s+", " ", str(title or "")).strip()
    anchor = "BNB" if category == "airdrop" else "BTC"

    candidates: list[str] = []

    def _add(sym: str | None) -> None:
        if not sym:
            return
        s = sym.strip().upper()
        if (
            VALID_SYMBOL_RE.fullmatch(s)
            and s not in STOP_WORDS
            and s != anchor
            and s not in candidates
        ):
            candidates.append(s)

    for match in PAREN_SYMBOL_RE.findall(clean):
        _add(match)
    for match in SLASH_PAIR_RE.findall(clean):
        _add(match)
    for match in CONCAT_PAIR_RE.findall(clean):
        _add(match)
    for m in ACTION_SYMBOL_RE.finditer(clean):
        _add(m.group(1))
        if m.group(2):
            _add(m.group(2))

    # Keep at most 2 extracted tokens + 1 anchor ($BNB or $BTC) -> strictly 1..3 $cashtags
    chosen = candidates[:2]
    chosen.append(anchor)
    return [f"${sym}" for sym in chosen[:3]]


def _truncate_title(title: str, max_len: int) -> str:
    clean = re.sub(r"\s+", " ", str(title or "")).strip()
    if len(clean) <= max_len:
        return clean
    cut = clean[: max_len - 1].rsplit(" ", 1)[0].rstrip(",;:-")
    return (cut or clean[: max_len - 1]) + "…"


def _format_tags_prose(tags: list[str]) -> str:
    if not tags:
        return "$BTC"
    if len(tags) == 1:
        return tags[0]
    if len(tags) == 2:
        return f"{tags[0]} and {tags[1]}"
    return f"{tags[0]}, {tags[1]}, and {tags[2]}"


def build_announcement_post(
    article: dict[str, Any],
    symbols: list[str] | None = None,
) -> str:
    """Build a neutral, fact-checked 280-520 char Square post anchored strictly to the
    official Binance announcement title and UTC timestamp (1-3 $cashtags, ends with NFA.)."""
    category = str(article.get("category") or "listing")
    title = re.sub(r"\s+", " ", str(article.get("title") or "")).strip()
    # Strip any stray '$' from quoted title so cashtag count stays strictly controlled
    safe_title = title.replace("$", "")
    tags = symbols if symbols else extract_announcement_symbols(title, category)
    tags = tags[:3]
    tags_prose = _format_tags_prose(tags)

    rel_ms = int(article.get("release_date_ms") or 0)
    if rel_ms > 0:
        rel_dt = datetime.datetime.fromtimestamp(rel_ms / 1000.0, tz=datetime.timezone.utc)
    else:
        rel_dt = utc_now()
    utc_str = rel_dt.strftime("%Y-%m-%d %H:%M UTC")

    if category == "delisting":
        p1 = (
            f"Binance Delisting Notice ({utc_str}): {tags_prose} in focus following "
            f"an official Binance removal update."
        )
        p3 = (
            "Pair removals typically trigger rapid repositioning and thinner order books—"
            "reviewing open orders and exposure early, or staying on the sidelines? NFA."
        )
    elif category == "airdrop":
        p1 = (
            f"Binance HODLer Airdrop Update ({utc_str}): {tags_prose} in focus as "
            f"Binance published a new airdrop announcement."
        )
        p3 = (
            "Retroactive BNB Earn distributions tend to bring fresh attention around listing—"
            "holding BNB for airdrop snapshots or waiting for spot price action? NFA."
        )
    else:
        p1 = (
            f"Binance Listing Update ({utc_str}): {tags_prose} in focus as "
            f"Binance posted an official listing announcement."
        )
        p3 = (
            "New Binance listings often draw immediate spot and futures liquidity—"
            "watching the opening range or waiting for price discovery to settle? NFA."
        )

    overhead = len(p1) + len(p3) + len('Official notice: ""') + 4
    max_title_len = max(40, MAX_POST_CHARS - overhead)
    short_title = _truncate_title(safe_title, max_title_len)
    p2 = f'Official notice: "{short_title}"'

    return f"{p1}\n\n{p2}\n\n{p3}"


def _default_state(today_utc: str) -> dict[str, Any]:
    return {
        "seen_ids": [],
        "date_utc": today_utc,
        "daily_count_utc": 0,
        "last_published_at": None,
        "history": [],
    }


def load_announcements_state(
    state_path: str | None = None,
    today_utc: str | None = None,
) -> tuple[dict[str, Any], bool]:
    """Load data/announcements_state.json.

    Returns (state, needs_bootstrap) where needs_bootstrap is True if the state file
    does not exist yet or has an empty seen_ids list.
    """
    path = state_path or DEFAULT_STATE_PATH
    today = today_utc or utc_now().strftime("%Y-%m-%d")
    if not os.path.isfile(path):
        return _default_state(today), True

    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            return _default_state(today), True
    except (OSError, json.JSONDecodeError):
        return _default_state(today), True

    seen = [str(x).strip() for x in (data.get("seen_ids") or []) if str(x).strip()]
    needs_bootstrap = len(seen) == 0

    if data.get("date_utc") != today:
        data["date_utc"] = today
        data["daily_count_utc"] = 0
    else:
        data["daily_count_utc"] = int(data.get("daily_count_utc") or 0)

    data["seen_ids"] = seen[-MAX_SEEN_IDS:]
    data.setdefault("last_published_at", None)
    data.setdefault("history", [])
    return data, needs_bootstrap


def save_announcements_state(
    state: dict[str, Any],
    state_path: str | None = None,
) -> None:
    path = state_path or DEFAULT_STATE_PATH
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    trimmed = dict(state)
    trimmed["seen_ids"] = [str(x) for x in (state.get("seen_ids") or [])][-MAX_SEEN_IDS:]
    trimmed["history"] = (state.get("history") or [])[-30:]
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(trimmed, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


def send_telegram_alert(message: str) -> bool:
    """Send a concise Telegram alert if bot secrets are configured (non-fatal)."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = json.dumps(
        {
            "chat_id": chat_id,
            "text": message[:3900],
            "disable_web_page_preview": True,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return getattr(resp, "status", resp.getcode()) == 200
    except Exception as exc:
        safe_err = str(exc).replace(token, "***")
        print(f"[WARN] Telegram alert failed (non-fatal): {safe_err}", file=sys.stderr)
        return False


def _is_within_fresh_window(article: dict[str, Any], now: datetime.datetime) -> bool:
    rel_ms = int(article.get("release_date_ms") or 0)
    if rel_ms <= 0:
        return False
    rel_dt = datetime.datetime.fromtimestamp(rel_ms / 1000.0, tz=datetime.timezone.utc)
    age_seconds = (now - rel_dt).total_seconds()
    return -300.0 <= age_seconds <= MAX_AGE_HOURS * 3600.0


def run_announcements_radar(
    *,
    dry_run: bool = False,
    state_path: str | None = None,
    breaker_path: str | None = None,
    now_utc: datetime.datetime | None = None,
    fetch_fn: Callable[[], list[dict[str, Any]]] = fetch_all_announcements,
    publish_fn: Callable[..., dict[str, Any]] = publish_post,
    telegram_fn: Callable[[str], bool] | None = send_telegram_alert,
) -> dict[str, Any]:
    """Execute one cycle of the Binance Official Announcements Radar."""
    now = utc_now(now_utc)
    today_utc = now.strftime("%Y-%m-%d")
    resolved_state_path = state_path or DEFAULT_STATE_PATH

    articles = fetch_fn()
    if not articles:
        print("[INFO] No Binance CMS announcements retrieved (empty or network fallback). Exiting cleanly.")
        return {
            "action": "no_articles",
            "fetched_count": 0,
            "published_count": 0,
            "results": [],
        }

    state, needs_bootstrap = load_announcements_state(resolved_state_path, today_utc=today_utc)

    # 1. Bootstrap Seed Safety: never spam historic announcements on initial activation
    if needs_bootstrap:
        seeded_ids = [art["id"] for art in articles if art.get("id")]
        state["seen_ids"] = seeded_ids[-MAX_SEEN_IDS:]
        if dry_run:
            print(
                f"[DRY-RUN BOOTSTRAP] State not initialized yet — live run would seed "
                f"{len(seeded_ids)} existing announcement IDs and publish 0 posts."
            )
            _print_dry_run_samples(articles)
        else:
            save_announcements_state(state, resolved_state_path)
            print(
                f"[BOOTSTRAP] Seeded {len(seeded_ids)} existing Binance announcement IDs into "
                f"{resolved_state_path} (0 posts published on initial run)."
            )
        return {
            "action": "bootstrapped",
            "fetched_count": len(articles),
            "seeded_count": len(seeded_ids),
            "published_count": 0,
            "results": [],
        }

    # 2. Daily UTC cap check
    daily_count = int(state.get("daily_count_utc") or 0)
    if daily_count >= MAX_DAILY_POSTS and not dry_run:
        print(
            f"[SKIP] Daily announcements cap reached ({daily_count}/{MAX_DAILY_POSTS} for {today_utc} UTC)."
        )
        return {
            "action": "daily_cap_reached",
            "fetched_count": len(articles),
            "published_count": 0,
            "results": [],
        }

    # 3. Circuit breaker check before attempting live publish
    if not dry_run:
        cb = check_circuit_breaker(breaker_path=breaker_path, now_utc=now)
        if not cb["allowed"]:
            print(
                f"[CIRCUIT BREAKER] Skipping Binance Announcements Radar until "
                f"{cb['paused_until_utc']}: {cb['reason']}. Exiting cleanly."
            )
            return {
                "action": "circuit_breaker_open",
                "fetched_count": len(articles),
                "published_count": 0,
                "paused_until_utc": cb["paused_until_utc"],
                "reason": cb["reason"],
                "results": [],
            }

    seen_set = set(state.get("seen_ids") or [])
    eligible: list[dict[str, Any]] = []
    state_dirty = False

    for art in articles:
        art_id = art.get("id")
        if not art_id or art_id in seen_set:
            continue

        # Mark stale or noise articles as seen so they aren't re-processed endlessly
        if not _is_within_fresh_window(art, now):
            seen_set.add(art_id)
            state["seen_ids"].append(art_id)
            state_dirty = True
            continue

        if is_noise_announcement(art.get("title", ""), art.get("category", "listing")):
            seen_set.add(art_id)
            state["seen_ids"].append(art_id)
            state_dirty = True
            continue

        eligible.append(art)

    if dry_run:
        print(
            f"[DRY-RUN] Fetched {len(articles)} Binance CMS announcements across catalogs "
            f"{list(CATALOGS.keys())}; {len(eligible)} new eligible (<{int(MAX_AGE_HOURS)}h, non-noise)."
        )
        if eligible:
            _print_dry_run_samples(eligible, label="NEW ELIGIBLE DRAFT")
        else:
            _print_dry_run_samples(articles, label="LATEST CATALOG SAMPLE PREVIEW")
        return {
            "action": "dry_run_completed",
            "fetched_count": len(articles),
            "eligible_count": len(eligible),
            "published_count": 0,
            "results": [],
        }

    if not eligible:
        if state_dirty:
            save_announcements_state(state, resolved_state_path)
        print("[INFO] No new eligible Binance announcements within the last 6h. Exiting cleanly.")
        return {
            "action": "no_new_eligible",
            "fetched_count": len(articles),
            "published_count": 0,
            "results": [],
        }

    # Publish oldest-eligible-first (chronological) up to remaining daily UTC quota
    eligible.sort(key=lambda a: int(a.get("release_date_ms") or 0))
    published_results: list[dict[str, Any]] = []
    published_count = 0

    for art in eligible:
        if daily_count >= MAX_DAILY_POSTS:
            print(
                f"[SKIP] Reached daily announcements cap ({daily_count}/{MAX_DAILY_POSTS} UTC); "
                f"holding remaining {len(eligible) - published_count} item(s)."
            )
            break

        cb = check_circuit_breaker(breaker_path=breaker_path, now_utc=now)
        if not cb["allowed"]:
            print(
                f"[CIRCUIT BREAKER] Halting announcements publish until {cb['paused_until_utc']}: "
                f"{cb['reason']}"
            )
            break

        tags = extract_announcement_symbols(art["title"], art["category"])
        raw_post = build_announcement_post(art, symbols=tags)
        checked = sanitize_and_validate_post(raw_post)
        if not checked["ok"]:
            print(
                f"[BLOCKED] Pre-publish shield rejected announcement {art['id']}: "
                f"{'; '.join(checked['errors'])}",
                file=sys.stderr,
            )
            seen_set.add(art["id"])
            state["seen_ids"].append(art["id"])
            state_dirty = True
            continue

        result = publish_fn(checked["text"], image_path=None)
        status = result.get("status")

        if result.get("alert_required") and telegram_fn is not None:
            paused_until = result.get("paused_until_utc")
            pause_note = f" until {paused_until}" if paused_until else " for 24h"
            telegram_fn(
                f"🚨 URGENT: Binance Square Account Restricted (Announcements Radar)\n"
                f"Error Code: {result.get('error_code')}\n"
                f"Action: Circuit breaker paused publishing{pause_note}.\n"
                f"Please check Binance Square account status before resuming."
            )

        if status in ("published", "published_without_id"):
            post_id = result.get("post_id") or "unavailable"
            post_url = (
                f"https://app.binance.com/uni-qr/cpos/{post_id}"
                if post_id and str(post_id).lower() != "unavailable"
                else (result.get("post_url") or "unavailable")
            )
            pub_utc = iso_utc(now)
            daily_count += 1
            published_count += 1
            seen_set.add(art["id"])
            state["seen_ids"].append(art["id"])
            state["date_utc"] = today_utc
            state["daily_count_utc"] = daily_count
            state["last_published_at"] = pub_utc
            state["history"].append(
                {
                    "id": art["id"],
                    "category": art["category"],
                    "title": art["title"],
                    "cashtags": tags,
                    "publish_status": status,
                    "post_id": post_id,
                    "post_url": post_url,
                    "published_at_utc": pub_utc,
                }
            )
            state_dirty = True
            published_results.append({**result, "article_id": art["id"], "cashtags": tags})

            print(
                f"[SUCCESS] Published Binance {art['category']} announcement ({art['id']}) -> "
                f"Status: {status} | ID: {post_id} | Link: {post_url}"
            )
            if telegram_fn is not None:
                status_note = " (HTTP 504: published_without_id)" if status == "published_without_id" else ""
                telegram_fn(
                    f"📢 Binance Official {art['category'].title()} Posted{status_note} "
                    f"({daily_count}/{MAX_DAILY_POSTS} UTC)\n"
                    f"Tags: {' '.join(tags)}\n"
                    f"Title: {art['title']}\n"
                    f"Link: {post_url}"
                )
        elif status in ("sensitive_word_blocked", "validation_blocked"):
            print(
                f"[BLOCKED] Announcement {art['id']} blocked ({status}, code={result.get('error_code')}). "
                f"Marking seen and skipping cleanly.",
                file=sys.stderr,
            )
            seen_set.add(art["id"])
            state["seen_ids"].append(art["id"])
            state_dirty = True
        elif status in ("circuit_breaker_open", "account_restricted", "daily_quota_exceeded"):
            print(
                f"[CIRCUIT BREAKER] Stopping announcements loop ({status}, code={result.get('error_code')}).",
                file=sys.stderr,
            )
            break
        else:
            print(
                f"[WARN] Announcement {art['id']} publish failed "
                f"(status={status}, code={result.get('error_code')}). Stopping loop cleanly.",
                file=sys.stderr,
            )
            break

    if state_dirty:
        save_announcements_state(state, resolved_state_path)

    return {
        "action": "published" if published_count > 0 else "no_publish",
        "fetched_count": len(articles),
        "published_count": published_count,
        "results": published_results,
    }


def _print_dry_run_samples(articles: list[dict[str, Any]], label: str = "SAMPLE PREVIEW") -> None:
    """Print up to 1 non-noise sample post per catalog for dry-run inspection."""
    shown_cats: set[str] = set()
    for art in articles:
        cat = art.get("category", "listing")
        if cat in shown_cats:
            continue
        if is_noise_announcement(art.get("title", ""), cat):
            continue
        shown_cats.add(cat)
        tags = extract_announcement_symbols(art["title"], cat)
        post = build_announcement_post(art, symbols=tags)
        shield = sanitize_and_validate_post(post)
        print(f"\n--- [{label} | catalog={art['catalog_id']} ({cat}) | id={art['id']}] ---")
        print(f"Title : {art['title']}")
        print(f"Tags  : {' '.join(tags)} | Chars: {len(post)} | Shield OK: {shield['ok']}")
        print(shield["text"])
        if len(shown_cats) >= len(CATALOGS):
            break


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Binance Official Announcements Radar (Listing / Delisting / HODLer Airdrop)"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Fetch live CMS announcements and preview clean drafts without publishing or mutating state.",
    )
    args = parser.parse_args()

    try:
        run_announcements_radar(dry_run=args.dry_run)
    except Exception as exc:
        print(
            f"[WARN] Unexpected error in binance_announcements.py (isolated, exiting 0): {exc}",
            file=sys.stderr,
        )
    sys.exit(0)


if __name__ == "__main__":
    main()
