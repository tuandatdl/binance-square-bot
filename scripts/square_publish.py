#!/usr/bin/env python3
"""Safe single-attempt wrapper around Binance Square OpenAPI publish scripts.

Growth Engine v4.0 Account Protection Shield for Tier 3 (scheduled_post.py / auto-publish.yml)
and Tier 4 (anomaly_radar.py):
  - Pre-publish sanitization & validation (`sanitize_and_validate_post`):
      * Strips leading Markdown heading markers (`## `, `### `, etc.)
      * Caps `#hashtag` count at maximum 3 to prevent OpenAPI 220094 rejections
      * Blocks competitor exchange names (okx, bybit, bitget, gate.io, kraken,
        kucoin, mexc, hyperliquid, coinbase) before any API call
      * Redacts raw BINANCE_SQUARE_OPENAPI_KEY (masked as first 5...last 4) from logs/output
  - Strictly executes post-image.mjs / post-text.mjs ONCE (zero retries):
      * HTTP 504 / 'ID: unavailable' / 'success_without_post_id' -> `published_without_id`
        (treated as published; NEVER retried, resets consecutive error counter to 0)
      * 20002 / 20022 -> `sensitive_word_blocked` (non-retryable clean stop)
      * 30008 / 2000001 / 2000002 -> `account_restricted` (pauses breaker 24h, sets alert_required=True)
      * 220009 -> `daily_quota_exceeded` (pauses breaker until 00:00 UTC next day)
      * 10002 -> `image_upload_error` (non-retryable)
      * 220094 -> `format_error` (non-retryable)
  - Persistent Circuit Breaker (`data/publish_circuit_breaker.json`):
      * >= 3 consecutive publish errors (excluding HTTP 504) -> pauses 2 hours
      * Any `published` or `published_without_id` (504) resets consecutive errors to 0
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import subprocess
import sys
from typing import Any, Callable

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(SCRIPTS_DIR)
DEFAULT_BREAKER_PATH = os.path.join(REPO_ROOT, "data", "publish_circuit_breaker.json")

MAX_HASHTAGS = 3
CONSECUTIVE_ERROR_THRESHOLD = 3
CONSECUTIVE_ERROR_PAUSE_HOURS = 2
ACCOUNT_RESTRICTED_PAUSE_HOURS = 24

COMPETITOR_EXCHANGE_KEYWORDS: tuple[str, ...] = (
    "okx",
    "bybit",
    "bitget",
    "gate.io",
    "kraken",
    "kucoin",
    "mexc",
    "hyperliquid",
    "coinbase",
)
COMPETITOR_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (
        kw,
        re.compile(rf"(?<![A-Za-z0-9]){re.escape(kw)}(?![A-Za-z0-9])", re.IGNORECASE),
    )
    for kw in COMPETITOR_EXCHANGE_KEYWORDS
)

MARKDOWN_HEADING_RE = re.compile(r"(?m)^[ \t]*#{1,6}[ \t]+")
HASHTAG_RE = re.compile(r"(?<![A-Za-z0-9_])#(?=[A-Za-z0-9_]*[A-Za-z])[A-Za-z0-9_]+")

SENSITIVE_WORD_CODES = frozenset({"20002", "20022"})
ACCOUNT_RESTRICTED_CODES = frozenset({"30008", "2000001", "2000002"})
DAILY_QUOTA_CODES = frozenset({"220009"})
IMAGE_UPLOAD_ERROR_CODES = frozenset({"10002"})
FORMAT_ERROR_CODES = frozenset({"220094"})
KNOWN_OPENAPI_CODES = (
    SENSITIVE_WORD_CODES
    | ACCOUNT_RESTRICTED_CODES
    | DAILY_QUOTA_CODES
    | IMAGE_UPLOAD_ERROR_CODES
    | FORMAT_ERROR_CODES
)

API_CODE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"API error\s*\[\s*([A-Za-z0-9_-]+)\s*\]", re.IGNORECASE),
    re.compile(r"\"code\"\s*:\s*\"?([0-9]{4,8})\"?", re.IGNORECASE),
    re.compile(r"\bcode\s*[:=]\s*([0-9]{4,8})\b", re.IGNORECASE),
    re.compile(
        r"\[\s*(20002|20022|30008|2000001|2000002|220009|10002|220094)\s*\]",
        re.IGNORECASE,
    ),
)
HTTP_504_RE = re.compile(
    r"(?:\bhttp\s*504\b|\bstatus\s*[:=]?\s*504\b|response:\s*504\b|\b504\s+gateway\b|gateway\s+time-?out|success_without_post_id|\bID:\s*unavailable\b)",
    re.IGNORECASE,
)


def _utc_now(now_utc: datetime.datetime | None = None) -> datetime.datetime:
    if now_utc is None:
        return datetime.datetime.now(datetime.timezone.utc)
    if now_utc.tzinfo is None:
        return now_utc.replace(tzinfo=datetime.timezone.utc)
    return now_utc.astimezone(datetime.timezone.utc)


def _iso_utc(dt: datetime.datetime) -> str:
    return _utc_now(dt).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso_utc(raw: Any) -> datetime.datetime | None:
    if not raw or not isinstance(raw, str):
        return None
    try:
        dt = datetime.datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc)
    except ValueError:
        return None


def mask_api_key(api_key: str | None) -> str:
    """Mask an API key showing only first 5 and last 4 characters (never exposes raw key)."""
    key = (api_key or "").strip()
    if not key:
        return ""
    if len(key) <= 9:
        return "***"
    return f"{key[:5]}...{key[-4:]}"


def redact_api_key(text: str, api_key: str | None = None) -> str:
    """Replace any raw BINANCE_SQUARE_OPENAPI_KEY occurrences in text with its masked form."""
    if not text:
        return text
    raw_key = (
        api_key.strip()
        if isinstance(api_key, str) and api_key.strip()
        else os.environ.get("BINANCE_SQUARE_OPENAPI_KEY", "").strip()
    )
    if not raw_key:
        return text
    return text.replace(raw_key, mask_api_key(raw_key))


def sanitize_and_validate_post(
    text: str,
    max_hashtags: int = MAX_HASHTAGS,
) -> dict[str, Any]:
    """Sanitize post text before publishing and block competitor exchange mentions.

    Sanitization:
      1. Strips leading Markdown heading markers (`# `, `## `, `### `, ...).
      2. Caps `#hashtag` occurrences to at most `max_hashtags` (default 3) to avoid
         Binance Square OpenAPI error 220094.
    Validation:
      3. Blocks any competitor exchange keyword (case-insensitive, word-bounded).
      4. Rejects empty content after sanitization.
    """
    raw = text if isinstance(text, str) else ""

    # 1. Strip leading Markdown heading syntax (e.g., "## ", "### ")
    cleaned, stripped_headings = MARKDOWN_HEADING_RE.subn("", raw)

    # 2. Cap #hashtags at max_hashtags (keep first N, drop excess tokens cleanly)
    seen_hashtags = 0
    dropped_hashtags: list[str] = []

    def _cap_hashtag(match: re.Match[str]) -> str:
        nonlocal seen_hashtags
        seen_hashtags += 1
        token = match.group(0)
        if seen_hashtags <= max_hashtags:
            return token
        dropped_hashtags.append(token)
        return ""

    if max_hashtags >= 0:
        cleaned = HASHTAG_RE.sub(_cap_hashtag, cleaned)

    if dropped_hashtags:
        cleaned_lines = [
            re.sub(r"[ \t]{2,}", " ", line).rstrip()
            for line in cleaned.splitlines()
        ]
        # Collapse any trailing blank lines created by removing excess hashtags
        while cleaned_lines and not cleaned_lines[-1].strip():
            cleaned_lines.pop()
        cleaned = "\n".join(cleaned_lines)

    cleaned = cleaned.strip()

    # 3. Competitor exchange keyword check (word-bounded, case-insensitive)
    blocked_competitors: list[str] = []
    for kw, pattern in COMPETITOR_PATTERNS:
        if pattern.search(cleaned):
            blocked_competitors.append(kw)

    errors: list[str] = []
    if not cleaned:
        errors.append("Post text is empty after sanitization.")
    if blocked_competitors:
        errors.append(
            "Blocked competitor exchange keyword(s) detected: "
            + ", ".join(blocked_competitors)
        )

    return {
        "ok": len(errors) == 0,
        "text": cleaned,
        "errors": errors,
        "blocked_competitors": blocked_competitors,
        "stripped_headings": stripped_headings,
        "dropped_hashtags": dropped_hashtags,
    }


def _extract_api_code(combined: str) -> str | None:
    for pattern in API_CODE_PATTERNS:
        match = pattern.search(combined)
        if match:
            return match.group(1)
    return None


def classify_publish_result(
    returncode: int,
    stdout: str,
    stderr: str,
) -> dict[str, Any]:
    """Classify the outcome of a single post-image.mjs / post-text.mjs call."""
    combined_raw = "\n".join(part for part in (stdout or "", stderr or "") if part).strip()
    combined = redact_api_key(combined_raw)

    post_id = ""
    post_url = ""
    for line in combined.splitlines():
        stripped = line.strip()
        if stripped.startswith("ID: "):
            post_id = stripped[4:].strip()
        elif stripped.startswith("Link: "):
            post_url = stripped[6:].strip()

    api_code = _extract_api_code(combined)

    # 1. Explicit OpenAPI error codes (checked whenever command failed or an explicit API error code appeared)
    has_explicit_api_error = bool(api_code) and (
        returncode != 0 or "API error" in combined or '"code"' in combined
    )
    if has_explicit_api_error and api_code in SENSITIVE_WORD_CODES:
        return {
            "status": "sensitive_word_blocked",
            "published": False,
            "error_code": api_code,
            "post_id": None,
            "post_url": None,
            "retryable": False,
            "alert_required": False,
            "raw_output": combined,
        }

    if has_explicit_api_error and api_code in ACCOUNT_RESTRICTED_CODES:
        return {
            "status": "account_restricted",
            "published": False,
            "error_code": api_code,
            "post_id": None,
            "post_url": None,
            "retryable": False,
            "alert_required": True,
            "raw_output": combined,
        }

    if has_explicit_api_error and api_code in DAILY_QUOTA_CODES:
        return {
            "status": "daily_quota_exceeded",
            "published": False,
            "error_code": api_code,
            "post_id": None,
            "post_url": None,
            "retryable": False,
            "alert_required": False,
            "raw_output": combined,
        }

    if has_explicit_api_error and api_code in IMAGE_UPLOAD_ERROR_CODES:
        return {
            "status": "image_upload_error",
            "published": False,
            "error_code": api_code,
            "post_id": None,
            "post_url": None,
            "retryable": False,
            "alert_required": False,
            "raw_output": combined,
        }

    if has_explicit_api_error and api_code in FORMAT_ERROR_CODES:
        return {
            "status": "format_error",
            "published": False,
            "error_code": api_code,
            "post_id": None,
            "post_url": None,
            "retryable": False,
            "alert_required": False,
            "raw_output": combined,
        }

    # 2. HTTP 504 or 'ID: unavailable' on /content/add — treat as published_without_id, NEVER retry
    is_missing_key = "Missing Square OpenAPI key" in combined or "BINANCE_SQUARE_OPENAPI_KEY" in combined
    is_s3_only_error = "S3 upload failed" in combined and "Publishing" not in combined
    if not is_missing_key and not is_s3_only_error:
        if returncode == 0 and (
            not post_id
            or post_id.lower() == "unavailable"
            or "success_without_post_id" in combined.lower()
        ):
            return {
                "status": "published_without_id",
                "published": True,
                "error_code": "504",
                "post_id": "unavailable",
                "post_url": post_url if post_url and post_url.lower() != "unavailable" else "unavailable",
                "retryable": False,
                "alert_required": False,
                "raw_output": combined,
            }
        if HTTP_504_RE.search(combined):
            return {
                "status": "published_without_id",
                "published": True,
                "error_code": "504",
                "post_id": "unavailable",
                "post_url": "unavailable",
                "retryable": False,
                "alert_required": False,
                "raw_output": combined,
            }

    # 3. Clean success with valid post_id
    if returncode == 0:
        return {
            "status": "published",
            "published": True,
            "error_code": None,
            "post_id": post_id or "unavailable",
            "post_url": post_url or "unavailable",
            "retryable": False,
            "alert_required": False,
            "raw_output": combined,
        }

    # 4. S3 upload error without explicit 10002 code — still classify clearly as image_upload_error
    if is_s3_only_error:
        return {
            "status": "image_upload_error",
            "published": False,
            "error_code": api_code or "S3_UPLOAD_FAILED",
            "post_id": None,
            "post_url": None,
            "retryable": False,
            "alert_required": False,
            "raw_output": combined,
        }

    # 5. Any other error — do not auto-retry blindly
    return {
        "status": "error",
        "published": False,
        "error_code": api_code if api_code else str(returncode),
        "post_id": None,
        "post_url": None,
        "retryable": False,
        "alert_required": False,
        "raw_output": combined,
    }


def _default_breaker_state() -> dict[str, Any]:
    return {
        "consecutive_errors": 0,
        "paused_until_utc": None,
        "pause_reason": None,
        "last_error_code": None,
        "last_status": None,
        "last_updated_utc": None,
        "alert_required": False,
    }


def load_circuit_breaker(breaker_path: str | None = None) -> dict[str, Any]:
    """Load persistent circuit breaker state from data/publish_circuit_breaker.json."""
    path = breaker_path or DEFAULT_BREAKER_PATH
    state = _default_breaker_state()
    if not os.path.isfile(path):
        return state
    try:
        with open(path, "r", encoding="utf-8") as fh:
            loaded = json.load(fh)
        if not isinstance(loaded, dict):
            return state
    except (OSError, json.JSONDecodeError):
        return state

    state.update(loaded)
    state["consecutive_errors"] = int(state.get("consecutive_errors") or 0)
    return state


def save_circuit_breaker(
    state: dict[str, Any],
    breaker_path: str | None = None,
) -> None:
    """Persist circuit breaker state cleanly to JSON."""
    path = breaker_path or DEFAULT_BREAKER_PATH
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


def check_circuit_breaker(
    breaker_path: str | None = None,
    now_utc: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Check whether publishing is currently allowed by the account circuit breaker."""
    now = _utc_now(now_utc)
    state = load_circuit_breaker(breaker_path)
    paused_until_raw = state.get("paused_until_utc")
    paused_until = _parse_iso_utc(paused_until_raw)

    if paused_until is not None and now < paused_until:
        remaining = max(0, int((paused_until - now).total_seconds()))
        return {
            "allowed": False,
            "open": True,
            "paused_until_utc": _iso_utc(paused_until),
            "remaining_seconds": remaining,
            "reason": state.get("pause_reason") or "Circuit breaker active",
            "consecutive_errors": int(state.get("consecutive_errors") or 0),
            "last_error_code": state.get("last_error_code"),
            "state": state,
        }

    return {
        "allowed": True,
        "open": False,
        "paused_until_utc": None,
        "remaining_seconds": 0,
        "reason": None,
        "consecutive_errors": int(state.get("consecutive_errors") or 0),
        "last_error_code": state.get("last_error_code"),
        "state": state,
    }


def record_publish_result(
    result: dict[str, Any],
    breaker_path: str | None = None,
    now_utc: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Update persistent circuit breaker state based on a classified publish result."""
    now = _utc_now(now_utc)
    state = load_circuit_breaker(breaker_path)
    status = str(result.get("status") or "error")
    err_code = result.get("error_code")

    # Pre-flight local blocks never hit Binance Square API — do not mutate API error state
    if status in ("circuit_breaker_open", "validation_blocked") or err_code == "MISSING_API_KEY":
        return state

    state["last_status"] = status
    state["last_error_code"] = err_code
    state["last_updated_utc"] = _iso_utc(now)

    # Success or HTTP 504 (published_without_id): reset consecutive errors & clear pause
    if status in ("published", "published_without_id"):
        state["consecutive_errors"] = 0
        state["paused_until_utc"] = None
        state["pause_reason"] = None
        state["alert_required"] = False
        save_circuit_breaker(state, breaker_path)
        return state

    # Account restriction (30008 / 2000001 / 2000002): immediate 24h pause + urgent alert flag
    if status == "account_restricted":
        state["consecutive_errors"] = int(state.get("consecutive_errors") or 0) + 1
        pause_until = now + datetime.timedelta(hours=ACCOUNT_RESTRICTED_PAUSE_HOURS)
        state["paused_until_utc"] = _iso_utc(pause_until)
        state["pause_reason"] = (
            f"Account restricted (code {err_code}) — paused for {ACCOUNT_RESTRICTED_PAUSE_HOURS}h"
        )
        state["alert_required"] = True
        save_circuit_breaker(state, breaker_path)
        return state

    # Daily quota exceeded (220009): pause until 00:00 UTC next day
    if status == "daily_quota_exceeded":
        state["consecutive_errors"] = int(state.get("consecutive_errors") or 0) + 1
        next_utc_midnight = datetime.datetime(
            now.year, now.month, now.day, tzinfo=datetime.timezone.utc
        ) + datetime.timedelta(days=1)
        state["paused_until_utc"] = _iso_utc(next_utc_midnight)
        state["pause_reason"] = (
            "Daily quota exceeded (code 220009) — paused until 00:00 UTC next day"
        )
        state["alert_required"] = False
        save_circuit_breaker(state, breaker_path)
        return state

    # Other API publish errors (excluding 504): increment consecutive error counter;
    # >= 3 consecutive errors trips a 2-hour protective pause.
    new_count = int(state.get("consecutive_errors") or 0) + 1
    state["consecutive_errors"] = new_count
    state["alert_required"] = False
    if new_count >= CONSECUTIVE_ERROR_THRESHOLD:
        pause_until = now + datetime.timedelta(hours=CONSECUTIVE_ERROR_PAUSE_HOURS)
        state["paused_until_utc"] = _iso_utc(pause_until)
        state["pause_reason"] = (
            f"{new_count} consecutive publish errors (last code {err_code}) — "
            f"paused for {CONSECUTIVE_ERROR_PAUSE_HOURS}h"
        )
    save_circuit_breaker(state, breaker_path)
    return state


def publish_post(
    text: str,
    image_path: str | None = None,
    runner: Callable[..., Any] = subprocess.run,
    repo_root: str = REPO_ROOT,
    breaker_path: str | None = None,
    now_utc: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Execute a single guarded publish call via post-image.mjs or post-text.mjs (zero retries)."""
    # Resolve breaker path without polluting real repo data/ when legacy tests pass a fake runner
    if breaker_path is not None:
        effective_breaker_path: str | None = breaker_path
    elif runner is subprocess.run or os.path.abspath(repo_root) != os.path.abspath(REPO_ROOT):
        effective_breaker_path = os.path.join(repo_root, "data", "publish_circuit_breaker.json")
    else:
        effective_breaker_path = None

    # 1. Circuit breaker pre-check
    if effective_breaker_path is not None:
        cb = check_circuit_breaker(breaker_path=effective_breaker_path, now_utc=now_utc)
        if not cb["allowed"]:
            return {
                "status": "circuit_breaker_open",
                "published": False,
                "error_code": "CIRCUIT_BREAKER_OPEN",
                "post_id": None,
                "post_url": None,
                "retryable": False,
                "alert_required": False,
                "paused_until_utc": cb["paused_until_utc"],
                "reason": cb["reason"],
                "raw_output": (
                    f"Circuit breaker open until {cb['paused_until_utc']}: {cb['reason']}"
                ),
            }

    # 2. Pre-publish sanitization & competitor keyword shield
    checked = sanitize_and_validate_post(text)
    if not checked["ok"]:
        reason = "; ".join(checked["errors"])
        err_code = "COMPETITOR_BLOCKED" if checked["blocked_competitors"] else "VALIDATION_BLOCKED"
        return {
            "status": "validation_blocked",
            "published": False,
            "error_code": err_code,
            "post_id": None,
            "post_url": None,
            "retryable": False,
            "alert_required": False,
            "blocked_competitors": checked["blocked_competitors"],
            "raw_output": reason,
        }
    clean_text = checked["text"]

    # 3. API key presence check (never logs raw key)
    if not os.environ.get("BINANCE_SQUARE_OPENAPI_KEY", "").strip():
        return {
            "status": "error",
            "published": False,
            "error_code": "MISSING_API_KEY",
            "post_id": None,
            "post_url": None,
            "retryable": False,
            "alert_required": False,
            "raw_output": "Missing environment variable BINANCE_SQUARE_OPENAPI_KEY.",
        }

    scripts_base = os.path.join(
        repo_root, ".agents", "skills", "square-post", "scripts"
    )
    if image_path and os.path.isfile(image_path) and os.path.getsize(image_path) > 0:
        cmd = [
            "node",
            os.path.join(scripts_base, "post-image.mjs"),
            "--text",
            clean_text,
            "--images",
            image_path,
        ]
    else:
        cmd = [
            "node",
            os.path.join(scripts_base, "post-text.mjs"),
            "--text",
            clean_text,
        ]

    proc = runner(
        cmd,
        cwd=repo_root,
        capture_output=True,
        text=True,
        timeout=90,
    )
    result = classify_publish_result(
        proc.returncode,
        proc.stdout or "",
        proc.stderr or "",
    )

    if effective_breaker_path is not None:
        cb_state = record_publish_result(
            result,
            breaker_path=effective_breaker_path,
            now_utc=now_utc,
        )
        result["consecutive_errors"] = cb_state.get("consecutive_errors", 0)
        if cb_state.get("paused_until_utc"):
            result["paused_until_utc"] = cb_state["paused_until_utc"]

    return result


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Safe Binance Square OpenAPI publisher wrapper (v4.0 Account Protection Shield)"
    )
    parser.add_argument("--text-file", required=True, help="Path to draft .md file")
    parser.add_argument("--image", default="", help="Optional path to paired .png image")
    parser.add_argument(
        "--json-out",
        default="",
        help="Optional path to write structured JSON publish result",
    )
    args = parser.parse_args()

    with open(args.text_file, "r", encoding="utf-8") as fh:
        text = fh.read().strip()

    image_path = args.image if args.image and os.path.isfile(args.image) else None
    result = publish_post(text, image_path=image_path)

    if result.get("raw_output"):
        print(redact_api_key(str(result["raw_output"])))

    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as fh:
            json.dump(result, fh, indent=2, ensure_ascii=False)

    status = result["status"]
    if status == "published":
        print(
            f"[PUBLISH_STATUS] published | ID={result['post_id']} | Link={result['post_url']}"
        )
        sys.exit(0)
    if status == "published_without_id":
        print(
            "[PUBLISH_STATUS] published_without_id (HTTP 504 / ID unavailable) — "
            "treating as published and NOT retrying to prevent duplicate post."
        )
        sys.exit(0)
    if status == "sensitive_word_blocked":
        print(
            f"[PUBLISH_STATUS] sensitive_word_blocked (code {result['error_code']}) — "
            "stopping cleanly without retry.",
            file=sys.stderr,
        )
        sys.exit(2)
    if status == "circuit_breaker_open":
        print(
            f"[PUBLISH_STATUS] circuit_breaker_open until {result.get('paused_until_utc')} "
            f"({result.get('reason')}) — skipping publish cleanly.",
            file=sys.stderr,
        )
        sys.exit(3)
    if status == "validation_blocked":
        print(
            f"[PUBLISH_STATUS] validation_blocked ({result.get('error_code')}) — "
            f"{result.get('raw_output')}",
            file=sys.stderr,
        )
        sys.exit(4)
    if status == "account_restricted":
        print(
            f"[PUBLISH_STATUS] account_restricted (code {result['error_code']}) — "
            f"circuit breaker paused 24h until {result.get('paused_until_utc')}. URGENT CHECK REQUIRED.",
            file=sys.stderr,
        )
        sys.exit(5)
    if status == "daily_quota_exceeded":
        print(
            f"[PUBLISH_STATUS] daily_quota_exceeded (code {result['error_code']}) — "
            f"paused until {result.get('paused_until_utc')}.",
            file=sys.stderr,
        )
        sys.exit(6)

    print(
        f"[PUBLISH_STATUS] {status} (code {result['error_code']})",
        file=sys.stderr,
    )
    sys.exit(1)


if __name__ == "__main__":
    main()
