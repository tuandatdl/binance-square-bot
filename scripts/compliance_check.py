#!/usr/bin/env python3
"""Validate a Binance Square draft markdown file against length, cashtag, keyword, URL, and duplicate rules.

Usage:
    python3 scripts/compliance_check.py <path/to/draft.md>

Exit codes:
    0 -> PASS
    1 -> FAIL (or invalid input)
"""

import datetime
import os
import re
import sys
import time
import urllib.parse

MIN_CHARS = 250
MAX_CHARS = 1800
PLATFORM_MAX_CHARS = 2100

REQUIRED_CASHTAGS = 3
MAJOR_CASHTAGS = {"$BTC", "$ETH", "$SOL", "$BNB"}
# Match alphabetic crypto cashtags only (e.g. $BTC, $SOL), avoiding dollar amounts like $49.3K, $49,350, $60, or $728M
CASHTAG_REGEX = re.compile(r"(?<![A-Za-z0-9])\$[A-Z]{2,10}\b")
PUBLISHED_AT_REGEX = re.compile(r"^Published-At-UTC:\s*(\S+)\s*$", re.MULTILINE)

FORBIDDEN_KEYWORDS = [
    "buy now",
    "sell now",
    "guaranteed",
    "100x",
    "sure win",
    "free money",
    "dm me",
    "t.me/",
    "whatsapp",
    "join my group",
    "signal group",
]

# Match explicit http(s) URLs, www.* URLs, or bare domain/path links (excluding plain decimals)
URL_REGEX = re.compile(
    r"(?i)(?:https?://[^\s<>()\[\]\"']+|(?<![A-Za-z0-9@])www\.[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+(?:[^\s<>()\[\]\"']*)|(?<![A-Za-z0-9@./])[A-Za-z0-9-]+\.(?:com|net|org|io|co|me|gg|xyz|app|tv|ly|ai|finance|exchange|trade)(?:/[^\s<>()\[\]\"']*)?)"
)

DUPLICATE_WINDOW_SECONDS = 12 * 3600


def _effective_post_timestamp(path: str, text: str, mtime: float) -> float:
    """Use min(Published-At-UTC, mtime) when Published-At-UTC is present so fresh git checkouts
    never falsely treat multi-day-old archived posts as modified within 12 hours."""
    match = PUBLISHED_AT_REGEX.search(text)
    if not match:
        return mtime
    raw = match.group(1).strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return min(mtime, dt.timestamp())
    except ValueError:
        return mtime


def extract_cashtags(text: str) -> set:
    return set(CASHTAG_REGEX.findall(text))


def is_binance_url(raw_url: str) -> bool:
    cleaned = raw_url.rstrip(".,;:!?)'\"")
    candidate = cleaned if re.match(r"(?i)^https?://", cleaned) else f"https://{cleaned}"
    parsed = urllib.parse.urlparse(candidate)
    host = (parsed.hostname or "").lower()
    return host == "binance.com" or host.endswith(".binance.com")


def find_external_urls(text: str) -> list:
    external = []
    for match in URL_REGEX.finditer(text):
        url = match.group(0).rstrip(".,;:!?)'\"")
        if not is_binance_url(url):
            external.append(url)
    return external


def check_duplicates(repo_root: str, target_path: str, draft_cashtags: set) -> list:
    if not draft_cashtags:
        return []

    now = time.time()
    target_real = os.path.realpath(target_path)
    queue_dirs = [
        os.path.join(repo_root, "queue", "pending"),
        os.path.join(repo_root, "queue", "published"),
    ]
    duplicates = []

    for qdir in queue_dirs:
        if not os.path.isdir(qdir):
            continue
        for entry in sorted(os.listdir(qdir)):
            if not entry.endswith(".md"):
                continue
            full_path = os.path.join(qdir, entry)
            if not os.path.isfile(full_path):
                continue
            if os.path.realpath(full_path) == target_real:
                continue
            try:
                mtime = os.path.getmtime(full_path)
            except OSError:
                continue
            if now - mtime > DUPLICATE_WINDOW_SECONDS:
                continue
            try:
                with open(full_path, "r", encoding="utf-8") as fh:
                    other_text = fh.read()
            except OSError:
                continue
            eff_ts = _effective_post_timestamp(full_path, other_text, mtime)
            if now - eff_ts > DUPLICATE_WINDOW_SECONDS:
                continue
            other_tags = extract_cashtags(other_text)
            if other_tags == draft_cashtags:
                rel_path = os.path.relpath(full_path, repo_root)
                duplicates.append(rel_path)

    return duplicates


def main() -> None:
    if len(sys.argv) != 2:
        print("Usage: python3 scripts/compliance_check.py <path/to/draft.md>", file=sys.stderr)
        sys.exit(1)

    draft_path = sys.argv[1]
    if not os.path.isfile(draft_path):
        print(f"[FAIL] Draft file not found: {draft_path}", file=sys.stderr)
        sys.exit(1)

    with open(draft_path, "r", encoding="utf-8") as fh:
        raw_text = fh.read()

    content = raw_text.strip()
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    failures = []

    print(f"=== Compliance Check Report: {draft_path} ===")

    # 1. Character length check
    char_count = len(content)
    if MIN_CHARS <= char_count <= MAX_CHARS:
        print(
            f"[PASS] Length: {char_count} chars "
            f"(allowed: {MIN_CHARS}-{MAX_CHARS}, platform max: {PLATFORM_MAX_CHARS})"
        )
    else:
        msg = (
            f"Length out of range: {char_count} chars "
            f"(must be between {MIN_CHARS} and {MAX_CHARS}; platform limit {PLATFORM_MAX_CHARS})"
        )
        print(f"[FAIL] {msg}")
        failures.append(msg)

    # 2. Unique $cashtag check (exact count = 3 + at least 1 altcoin)
    cashtags = extract_cashtags(content)
    sorted_tags = sorted(cashtags)
    if len(cashtags) == REQUIRED_CASHTAGS:
        print(
            f"[PASS] Unique $cashtags ({len(cashtags)}): {', '.join(sorted_tags)} "
            f"(required: exactly {REQUIRED_CASHTAGS})"
        )
    else:
        msg = (
            f"Invalid unique $cashtag count: {len(cashtags)} ({', '.join(sorted_tags) or 'none'}) "
            f"— must have exactly {REQUIRED_CASHTAGS} unique $cashtags"
        )
        print(f"[FAIL] {msg}")
        failures.append(msg)

    altcoin_tags = sorted(cashtags - MAJOR_CASHTAGS)
    if altcoin_tags:
        print(
            f"[PASS] Altcoin $cashtags ({len(altcoin_tags)}): {', '.join(altcoin_tags)} "
            f"(required: at least 1 outside {', '.join(sorted(MAJOR_CASHTAGS))})"
        )
    else:
        msg = (
            f"Missing altcoin $cashtag: found only major pair(s) ({', '.join(sorted_tags) or 'none'}) "
            f"— at least 1 altcoin outside {', '.join(sorted(MAJOR_CASHTAGS))} is required"
        )
        print(f"[FAIL] {msg}")
        failures.append(msg)

    # 3. Forbidden / shilling keywords check
    lower_content = content.lower()
    matched_keywords = [kw for kw in FORBIDDEN_KEYWORDS if kw in lower_content]
    if not matched_keywords:
        print("[PASS] Forbidden keywords: none detected")
    else:
        msg = f"Forbidden/shilling keywords detected: {', '.join(matched_keywords)}"
        print(f"[FAIL] {msg}")
        failures.append(msg)

    # 4. External URL check (only binance.com allowed)
    external_urls = find_external_urls(content)
    if not external_urls:
        print("[PASS] External URLs: none outside binance.com")
    else:
        msg = f"External URLs outside binance.com detected: {', '.join(external_urls)}"
        print(f"[FAIL] {msg}")
        failures.append(msg)

    # 5. Duplicate $cashtag set check in last 12 hours
    duplicate_files = check_duplicates(repo_root, draft_path, cashtags)
    if not duplicate_files:
        print("[PASS] Duplicate check (12h window): no matching $cashtag set found")
    else:
        msg = (
            f"Duplicate $cashtag set ({', '.join(sorted_tags)}) matches recent post(s) "
            f"within 12h: {', '.join(duplicate_files)}"
        )
        print(f"[FAIL] {msg}")
        failures.append(msg)

    print("---------------------------------------------")
    if failures:
        print(f"RESULT: FAIL ({len(failures)} error(s))")
        sys.exit(1)

    print("RESULT: PASS")
    sys.exit(0)


if __name__ == "__main__":
    main()
