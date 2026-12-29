#!/usr/bin/env python3
"""Safe single-attempt wrapper around Binance Square OpenAPI publish scripts.

Protects both Tier 3 (.github/workflows/auto-publish.yml) and Tier 4
(scripts/anomaly_radar.py) against duplicate publishing and retry loops:
  - Strictly executes post-image.mjs / post-text.mjs ONCE (zero retries).
  - HTTP 504 / 'ID: unavailable' / 'success_without_post_id': per official
    Binance Square OpenAPI v2.0.0 spec, the post was already published on
    Square even though post_id was not returned. Classified as
    `published_without_id` (treated as success; callers MUST archive and update
    state/cooldowns without retrying).
  - Sensitive-word rejection codes `20002` or `20022`: classified as
    `sensitive_word_blocked` (non-retryable; callers MUST log clearly and stop
    cleanly without looping).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from typing import Any, Callable

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(SCRIPTS_DIR)

SENSITIVE_WORD_RE = re.compile(
    r"(?:API error\s*\[\s*(20002|20022)\s*\]|\"code\"\s*:\s*\"?(20002|20022)\"?|\bcode\s*[:=]?\s*(20002|20022)\b|\[\s*(20002|20022)\s*\])",
    re.IGNORECASE,
)
API_CODE_RE = re.compile(r"API error\s*\[\s*([A-Za-z0-9_-]+)\s*\]", re.IGNORECASE)
HTTP_504_RE = re.compile(
    r"(?:\bhttp\s*504\b|\bstatus\s*[:=]?\s*504\b|response:\s*504\b|\b504\s+gateway\b|gateway\s+time-?out|success_without_post_id|\bID:\s*unavailable\b)",
    re.IGNORECASE,
)


def classify_publish_result(
    returncode: int,
    stdout: str,
    stderr: str,
) -> dict[str, Any]:
    """Classify the outcome of a single post-image.mjs / post-text.mjs call."""
    combined = "\n".join(part for part in (stdout or "", stderr or "") if part).strip()

    post_id = ""
    post_url = ""
    for line in combined.splitlines():
        stripped = line.strip()
        if stripped.startswith("ID: "):
            post_id = stripped[4:].strip()
        elif stripped.startswith("Link: "):
            post_url = stripped[6:].strip()

    # 1. Sensitive-word / content-policy rejection (20002 or 20022) — NEVER retry
    sw_match = SENSITIVE_WORD_RE.search(combined)
    if sw_match:
        err_code = next(g for g in sw_match.groups() if g)
        return {
            "status": "sensitive_word_blocked",
            "published": False,
            "error_code": err_code,
            "post_id": None,
            "post_url": None,
            "retryable": False,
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
            "raw_output": combined,
        }

    # 4. Any other error — do not auto-retry blindly
    code_match = API_CODE_RE.search(combined)
    return {
        "status": "error",
        "published": False,
        "error_code": code_match.group(1) if code_match else str(returncode),
        "post_id": None,
        "post_url": None,
        "retryable": False,
        "raw_output": combined,
    }


def publish_post(
    text: str,
    image_path: str | None = None,
    runner: Callable[..., Any] = subprocess.run,
    repo_root: str = REPO_ROOT,
) -> dict[str, Any]:
    """Execute a single publish call via post-image.mjs or post-text.mjs (zero retries)."""
    if not os.environ.get("BINANCE_SQUARE_OPENAPI_KEY", "").strip():
        return {
            "status": "error",
            "published": False,
            "error_code": "MISSING_API_KEY",
            "post_id": None,
            "post_url": None,
            "retryable": False,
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
            text,
            "--images",
            image_path,
        ]
    else:
        cmd = [
            "node",
            os.path.join(scripts_base, "post-text.mjs"),
            "--text",
            text,
        ]

    proc = runner(
        cmd,
        cwd=repo_root,
        capture_output=True,
        text=True,
        timeout=90,
    )
    return classify_publish_result(
        proc.returncode,
        proc.stdout or "",
        proc.stderr or "",
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Safe Binance Square OpenAPI publisher wrapper (no-retry on 504 & 20002/20022)"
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
        print(result["raw_output"])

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

    print(
        f"[PUBLISH_STATUS] error (code {result['error_code']})",
        file=sys.stderr,
    )
    sys.exit(1)


if __name__ == "__main__":
    main()
