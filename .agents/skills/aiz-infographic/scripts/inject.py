#!/usr/bin/env python3
"""Insert the fixed viewer-features and creator-tools code into an infographic.

Usage:
    python scripts/inject.py path/to/file.html
    python scripts/inject.py --no-creator-tools path/to/file.html   (agent / clean output)
    python scripts/inject.py --strip path/to/file.html              (remove both)

Safe to run repeatedly: earlier injected blocks are replaced, never duplicated.
The code lives in assets/ so it is never retyped by hand.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ASSETS = Path(__file__).resolve().parent.parent / "assets"
BLOCK_RE = re.compile(r"\n?<!-- aiz:(viewer|creator|responsive|charts) -->.*?<!-- /aiz:\1 -->\n?", re.S)
V2_RE = re.compile(r"""<[^!>]+?\bdata-aiz-version\s*=\s*['"]?2(?:['"]|\s|>)""", re.I)
CHART_RE = re.compile(r"""<[^!>]+?(?:\sdata-chart(?:\s|=|>)|\sclass\s*=\s*['"][^'"]*\bxy-chart\b)""", re.I)


def _block(kind: str, filename: str) -> str:
    body = (ASSETS / filename).read_text(encoding="utf-8").strip()
    if filename.endswith(".js"):
        body = f"<script data-aiz-charts>\n{body}\n</script>"
    if filename.endswith(".css"):
        body = f"<style data-aiz-responsive>\n{body}\n</style>"
    return f"\n<!-- aiz:{kind} -->\n{body}\n<!-- /aiz:{kind} -->\n"


def inject(html: str, viewer: bool, creator: bool, *, strip: bool = False) -> str:
    html = BLOCK_RE.sub("\n", html)
    end = html.lower().rfind("</body>")
    if end == -1:
        raise ValueError("no </body> tag found")
    blocks = []
    if not strip:
        if V2_RE.search(html):
            blocks.append(_block("responsive", "responsive.css"))
        if CHART_RE.search(html):
            blocks.append(_block("charts", "charts.js"))
        if viewer:
            blocks.append(_block("viewer", "viewer-features.html"))
        if creator:
            blocks.append(_block("creator", "creator-tools.html"))
    return html[:end].rstrip() + "\n" + "".join(blocks) + html[end:]


def main() -> int:
    p = argparse.ArgumentParser(description="Inject viewer features and creator tools")
    p.add_argument("html", help="path to the HTML file (edited in place)")
    p.add_argument("--no-creator-tools", action="store_true", help="viewer features only")
    p.add_argument("--no-viewer", action="store_true", help="creator tools only")
    p.add_argument("--strip", action="store_true", help="remove all injected blocks")
    args = p.parse_args()

    path = Path(args.html).resolve()
    if not path.is_file():
        sys.stderr.write(f"Input file not found: {path}\n")
        return 1

    viewer = not (args.no_viewer or args.strip)
    creator = not (args.no_creator_tools or args.strip)
    try:
        result = inject(path.read_text(encoding="utf-8"), viewer, creator, strip=args.strip)
    except (ValueError, OSError) as e:
        sys.stderr.write(f"INJECT_FAILED: {e}\n")
        return 1
    path.write_bytes(result.encode("utf-8"))

    parts = [m.group(1) for m in BLOCK_RE.finditer(result)]
    print(f"Injected {' + '.join(parts) if parts else 'nothing (stripped)'}: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
