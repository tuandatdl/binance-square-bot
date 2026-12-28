#!/usr/bin/env python3
"""Check and capture one frozen page. Network access is disabled unless --linked is explicit."""
from __future__ import annotations

import argparse
import json
import math
import struct
import sys
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright

CANVAS_SELECTORS = (".infographic-canvas", ".canvas")
_FREEZE_CSS = """
*, *::before, *::after {
  transition: none !important;
  animation-duration: 0.001s !important;
  animation-delay: 0s !important;
  animation-iteration-count: 1 !important;
  scroll-behavior: auto !important;
}
[data-creator-tools], .creator-tools, .ct-toolbar, .ct-color-editor, .ct-png-hint,
.ct-toast, .ct-restore-toast, .theme-toggle { display: none !important; }
[contenteditable] { outline: none !important; }
.expandable[data-expanded] .section-body { max-height: none !important; overflow: visible !important; }
html { scrollbar-width: none !important; }
html::-webkit-scrollbar { display: none !important; }
"""
_FREEZE_JS = """
({selector, html, exact}) => {
    window.aizFinishCounters?.();
    document.querySelectorAll('[data-creator-tools], .creator-tools, .ct-toolbar, .ct-color-editor, ' +
        '.ct-png-hint, .ct-toast, .ct-restore-toast, .theme-toggle').forEach(el => el.remove());
    const sel = '[data-counter-to], [data-count]';
    const template = document.createElement('template');
    template.innerHTML = html;
    const source = [...template.content.querySelectorAll(sel)];
    [...document.querySelectorAll(sel)].forEach((el, i) => {
        const clone = el.cloneNode(true);
        if (!clone.children.length && source[i]?.textContent.trim() && !el.matches('[data-fact],[data-calc]')) {
            clone.textContent = source[i].textContent;
        }
        clone.dataset.counted = '1';
        el.replaceWith(clone);
    });
    document.querySelectorAll('.section, .bento-card, .reveal').forEach(el => el.classList.add('visible'));
    document.querySelectorAll('.expandable,[data-expanded]').forEach(el => el.dataset.expanded = 'true');
    const root = document.querySelector(selector);
    if (exact) {
        root.dataset.aizExact = '';
        for (const [k,v] of Object.entries({
            'width': exact[0]+'px', 'height': exact[1]+'px',
            'min-width': '0', 'min-height':'0', 'max-width':'none', 'max-height':'none',
            'box-sizing':'border-box', 'aspect-ratio':'auto'
        })) root.style.setProperty(k,v,'important');
    }
    root.querySelectorAll('img').forEach(img => img.loading = 'eager');
}
"""
_CHARTS_READY_JS = """
sel => [...document.querySelector(sel).querySelectorAll('canvas, [data-chart], .xy-chart, [data-canvas-ready]')]
    .filter(c => c.getClientRects().length && getComputedStyle(c).visibility !== 'hidden')
    .every(c => c.closest('[data-canvas-ready="true"]') &&
        (!c.hasAttribute('data-canvas-ready') || c.dataset.canvasReady === 'true'))
"""


@dataclass
class PageDiagnostics:
    console_errors: list[str] = field(default_factory=list)
    failed_requests: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)
    result: dict = field(default_factory=dict)


def parse_size(value):
    try:
        w, h = map(int, value.lower().split("x"))
        if w > 0 and h > 0:
            return w, h
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("expected a positive pixel size such as 1080x1350")


def add_options(p):
    p.add_argument("--selector", help="capture root CSS selector")
    p.add_argument("--scale", type=float, help="default 2 for flow, 1 for exact sizes")
    size = p.add_mutually_exclusive_group()
    size.add_argument("--size", type=parse_size, help="final bitmap dimensions WxH")
    size.add_argument("--width", type=int, help="CSS viewport width for responsive checks")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--offline", action="store_true", help="block all external requests (default)")
    mode.add_argument("--linked", action="store_true", help="allow external assets in authorized linked HTML")
    p.add_argument("--baseline", type=Path, help="previous HTML containing locked sections")
    p.add_argument("--max-fonts", type=int, default=2)
    p.add_argument("--allow", default="", help="style exception: single-sided-border")
    p.add_argument("--json", action="store_true")


def dimensions(size=None, width=None, scale=None):
    if scale is None:
        scale = 1.0 if size else 2.0
    if not math.isfinite(scale) or scale <= 0 or (width is not None and width < 1):
        raise ValueError("width and scale must be positive")
    if size and width is not None:
        raise ValueError("choose --width or --size")
    exact = tuple(round(n / scale) for n in size) if size else None
    if exact and any(x < 1 or not math.isclose(x * scale, n) for x, n in zip(exact, size)):
        raise ValueError("exact dimensions must divide evenly by the scale")
    return scale, exact


def _route(context, folder, linked, diagnostics):
    # Fulfill local assets directly. The virtual document origin never reaches a server.
    def route_request(route):
        url = route.request.url
        parts = urlsplit(url)
        if parts.scheme == "http" and parts.netloc == "127.0.0.1":
            path = (folder / unquote(parts.path).lstrip("/")).resolve()
            if path.is_relative_to(folder) and path.is_file():
                route.fulfill(path=path)
            else:
                route.fulfill(status=404, body="Missing local asset")
            return
        diagnostics.dependencies.append(url)
        if linked:
            route.continue_()
        else:
            route.abort("blockedbyclient")
    context.route("**/*", route_request)


def _settle(page, selector, diagnostics):
    page.wait_for_function(
        """sel => {
            const r = document.querySelector(sel).getBoundingClientRect();
            const key = [r.width,r.height,r.x,r.y].join(',');
            const prev = window.__aizLayout;
            window.__aizLayout = {key, frames: prev?.key === key ? prev.frames+1 : 0};
            return window.__aizLayout.frames >= 3;
        }""", arg=selector, timeout=5000)
    page.wait_for_function("document.fonts.ready.then(() => true)", timeout=10000)
    page.wait_for_function("sel => [...document.querySelector(sel).querySelectorAll('img')].every(i => i.complete)",
                           arg=selector, timeout=10000)
    try:
        page.wait_for_function(_CHARTS_READY_JS, arg=selector, timeout=3000)
    except PlaywrightTimeout:
        diagnostics.console_errors.append("Required chart did not report data-canvas-ready=true")


@contextmanager
def prepared_page(html_path: Path, scale=None, selector=None, *, size=None, width=None, linked=False):
    """Provide one checked viewport with local-only requests by default."""
    html_path = Path(html_path).resolve()
    html = html_path.read_text(encoding="utf-8")
    scale, exact = dimensions(size, width, scale)
    w, h = exact or (width or 1920, 1080)
    diagnostics = PageDiagnostics()
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            context = browser.new_context(
                device_scale_factor=scale, viewport={"width": w, "height": h},
                offline=not linked, service_workers="block", reduced_motion="reduce")
            _route(context, html_path.parent, linked, diagnostics)
            page = context.new_page()
            page.on("console", lambda m: diagnostics.console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: diagnostics.console_errors.append(str(e)))
            page.on("requestfailed", lambda r: diagnostics.failed_requests.append(r.url))
            page.on("response", lambda r: diagnostics.failed_requests.append(f"{r.url} (HTTP {r.status})")
                    if r.status >= 400 else None)
            page.goto(f"http://127.0.0.1/{quote(html_path.name)}", wait_until="load")
            candidates = (selector,) if selector else CANVAS_SELECTORS
            resolved = next((sel for sel in candidates if page.query_selector(sel)), None)
            if not resolved:
                raise ValueError(f"Canvas element not found: {' or '.join(candidates)}")
            page.add_style_tag(content=_FREEZE_CSS)
            page.evaluate(_FREEZE_JS, dict(selector=resolved, html=html, exact=exact))
            _settle(page, resolved, diagnostics)
            page.wait_for_load_state("networkidle", timeout=10000)
            _settle(page, resolved, diagnostics)
            yield page, resolved, diagnostics
        finally:
            browser.close()


def export_png(html_path: Path, out_dir: Path, scale=None, selector=None, *, size=None, width=None,
               linked=False, baseline=None, allow="", max_fonts=2) -> tuple[Path, PageDiagnostics]:
    from check import inspect_page, read_locks
    html_path = Path(html_path)
    out_path = Path(out_dir) / f"{html_path.stem}.png"
    scale, _ = dimensions(size, width, scale)
    args = argparse.Namespace(size=size, scale=scale, width=width, linked=linked, baseline=baseline, selector=selector,
                                  allow=allow, max_fonts=max_fonts, min_font=11, contrast=4.5, max_hues=4)
    previous = read_locks(args)
    with prepared_page(html_path, scale, selector, size=size, width=width, linked=linked) as (page, root, diag):
        result = inspect_page(page, root, diag, args, previous)
        errors = [f for f in result["findings"] if f["level"] == "ERROR"]
        if errors:
            examples = dict.fromkeys(f["rule"] + ": " + f["message"] for f in errors)
            raise ValueError("Draft with issues. " + " | ".join(examples))
        image = page.locator(root).first.screenshot(type="png", animations="disabled")
        pixels = struct.unpack(">II", image[16:24])
        if size and pixels != tuple(size):
            raise ValueError(f"Expected {size}, got {pixels}. PNG withheld.")
        if diag.console_errors or diag.failed_requests:
            raise ValueError("Page errors during capture. PNG withheld.")
        result["stats"]["pixels"] = list(pixels)
        diag.result = result
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(image)
    return out_path, diag


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("html", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--png", action="store_true", help="compatibility flag")
    add_options(parser)
    a = parser.parse_args()
    try:
        png, diag = export_png(a.html, a.out or a.html.parent, a.scale, a.selector, size=a.size, width=a.width,
                               linked=a.linked, baseline=a.baseline, allow=a.allow, max_fonts=a.max_fonts)
    except Exception as exc:
        if a.json:
            print(json.dumps({"status": "Draft with issues", "error": str(exc)}))
        else:
            sys.stderr.write(f"PNG_EXPORT_FAILED: {exc}\n")
        return 1
    if a.json:
        print(json.dumps({"png": str(png), **diag.result}, indent=2))
    else:
        stats = diag.result["stats"]
        w, h = stats["pixels"]
        print(f"PNG: {png} ({w}x{h}px, {stats['width']}x{stats['height']} CSS, {stats['scale']}x)")
        print(diag.result["status"])
        for f in diag.result["findings"]:
            print(f"{f['level']}: {f['message']}")
        for url in diag.result["dependencies"]:
            print(f"Linked dependency: {url}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
