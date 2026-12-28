#!/usr/bin/env python3
"""Quality gate for a generated infographic. Run before export; fix every ERROR.

Usage:
    python scripts/check.py path/to/file.html

Optional:
    --selector CSS     canvas root (default: .infographic-canvas, then .canvas)
    --min-font PX      smallest allowed rendered text size (default: 11)
    --contrast RATIO   minimum contrast for normal text (default: 4.5; large text uses 3.0)
    --max-fonts N      font families allowed (default: 2)
    --max-hues N       distinct colour families before a warning (default: 4)
    --allow RULES      only single-sided-border for documented style exceptions
    --json             machine-readable output

Exit code 0 when there are no errors, 1 otherwise.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import OrderedDict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from validate_data import check_document
from export import add_options, dimensions, prepared_page  # noqa: E402

_CHECK_JS = r"""
(opts) => {
    const root = document.querySelector(opts.selector);
    const rootRect = root.getBoundingClientRect();
    const findings = [];
    const TOL = 1.5;

    const clip = s => s.replace(/\s+/g, ' ').trim().slice(0, 70);
    const describe = el => {
        const cls = typeof el.className === 'string' ? el.className
            : (el.className && el.className.baseVal) || '';
        const first = cls.trim().split(/\s+/).filter(Boolean).slice(0, 2).join('.');
        return el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + (first ? '.' + first : '');
    };
    const add = (level, rule, message, el, text) => findings.push({
        level, rule, message,
        where: el ? describe(el) : '',
        text: text ? clip(text) : '',
    });

    const styles = new WeakMap();
    const cs = el => {
        let s = styles.get(el);
        if (!s) { s = getComputedStyle(el); styles.set(el, s); }
        return s;
    };

    const hiddenCache = new WeakMap();
    const isHidden = el => {
        if (!el || el === document.documentElement) return false;
        if (hiddenCache.has(el)) return hiddenCache.get(el);
        const s = cs(el);
        const hidden = s.display === 'none' || s.visibility === 'hidden'
            || parseFloat(s.opacity) === 0 || el.hasAttribute('data-check-ignore')
            || isHidden(el.parentElement);
        hiddenCache.set(el, hidden);
        return hidden;
    };
    const opacityOf = el => {
        let o = 1;
        for (let e = el; e && e !== document.documentElement; e = e.parentElement) {
            o *= parseFloat(cs(e).opacity);
        }
        return o;
    };

    const probe = document.createElement('canvas');
    probe.width = probe.height = 1;
    const ctx = probe.getContext('2d', { willReadFrequently: true });
    const colorCache = new Map();
    const parseColor = str => {
        if (colorCache.has(str)) return colorCache.get(str);
        ctx.clearRect(0, 0, 1, 1);
        ctx.fillStyle = 'rgba(0,0,0,0)';
        ctx.fillStyle = str;
        ctx.fillRect(0, 0, 1, 1);
        const d = ctx.getImageData(0, 0, 1, 1).data;
        const a = d[3] / 255;
        const c = a === 0 ? { r: 0, g: 0, b: 0, a: 0 } : { r: d[0], g: d[1], b: d[2], a };
        colorCache.set(str, c);
        return c;
    };
    const over = (top, bottom) => {
        const a = top.a + bottom.a * (1 - top.a);
        if (a === 0) return { r: 0, g: 0, b: 0, a: 0 };
        const mix = k => (top[k] * top.a + bottom[k] * bottom.a * (1 - top.a)) / a;
        return { r: mix('r'), g: mix('g'), b: mix('b'), a };
    };
    const luminance = c => {
        const f = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
        return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b);
    };
    const contrast = (a, b) => {
        const la = luminance(a), lb = luminance(b);
        return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
    };
    const hex = c => '#' + [c.r, c.g, c.b].map(v => Math.round(v).toString(16).padStart(2, '0')).join('');

    const splitLayers = value => {
        const layers = [];
        let depth = 0, start = 0;
        for (let i = 0; i < value.length; i++) {
            if (value[i] === '(') depth++;
            else if (value[i] === ')') depth--;
            else if (value[i] === ',' && depth === 0) { layers.push(value.slice(start, i)); start = i + 1; }
        }
        layers.push(value.slice(start));
        return layers.map(s => s.trim());
    };
    const COLOR_RE = /rgba?\([^)]*\)|color\([^)]*\)|oklch\([^)]*\)|oklab\([^)]*\)|hsla?\([^)]*\)|#[0-9a-f]{3,8}\b/gi;

    // Returns the paint of one element's own background: null when it paints
    // nothing, {color, approx} otherwise, or 'unknown' for images.
    const ownBackground = el => {
        const s = cs(el);
        if (el instanceof SVGElement && !(el instanceof SVGSVGElement)) {
            if (!(el instanceof SVGGeometryElement)) return null;
            if (s.fill === 'none') return null;
            if (s.fill.startsWith('url(')) return 'unknown';
            const c = parseColor(s.fill);
            return { color: { ...c, a: c.a * parseFloat(s.fillOpacity || '1') }, approx: false };
        }
        let layer = null, approx = false;
        if (s.backgroundImage && s.backgroundImage !== 'none') {
            const top = splitLayers(s.backgroundImage)[0];
            if (!/gradient\(/.test(top)) return 'unknown';
            const stops = (top.match(COLOR_RE) || []).map(parseColor);
            if (!stops.length) return 'unknown';
            const avg = k => stops.reduce((t, c) => t + c[k], 0) / stops.length;
            layer = { r: avg('r'), g: avg('g'), b: avg('b'), a: avg('a') };
            approx = stops.some(c => Math.abs(c.r - stops[0].r) + Math.abs(c.g - stops[0].g)
                + Math.abs(c.b - stops[0].b) > 6 || Math.abs(c.a - stops[0].a) > 0.02);
        }
        const base = parseColor(s.backgroundColor);
        if (!layer && base.a === 0) return null;
        return { color: layer ? over(layer, base) : base, approx };
    };

    const backgroundBehind = (el, rect) => {
        const x = Math.min(Math.max(rect.left + rect.width / 2, 0), innerWidth - 1);
        const y = Math.min(Math.max(rect.top + rect.height / 2, 0), innerHeight - 1);
        let stack = document.elementsFromPoint(x, y);
        const idx = stack.findIndex(e => e === el || e.contains(el));
        if (idx === -1) {
            stack = [];
            for (let e = el; e; e = e.parentElement) stack.push(e);
        } else {
            stack = stack.slice(idx);
        }
        let acc = { r: 0, g: 0, b: 0, a: 0 }, approx = false;
        for (const e of stack) {
            if (e.contains(el) && e instanceof SVGElement && !(e instanceof SVGSVGElement)) continue;
            const bg = ownBackground(e);
            if (bg === 'unknown') return null;
            if (!bg) continue;
            const layer = { ...bg.color, a: bg.color.a * (e.contains(el) ? 1 : opacityOf(e)) };
            acc = over(acc, layer);
            approx = approx || bg.approx;
            if (acc.a > 0.99) return { color: acc, approx };
        }
        return null;
    };

    // ---- collect visible text ----
    const ICON_FONT = /phosphor|icon|material|symbols|fontawesome|font awesome/i;
    const GENERIC = new Set(['serif', 'sans-serif', 'monospace', 'cursive', 'fantasy', 'system-ui',
        'ui-sans-serif', 'ui-serif', 'ui-monospace', 'ui-rounded', 'emoji', 'math', 'inherit']);
    const texts = [];
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
        if (!node.nodeValue.trim()) continue;
        const el = node.parentElement;
        if (!el || el.closest('script, style, title, desc, noscript, template')) continue;
        if (isHidden(el)) continue;
        const style = cs(el);
        if (ICON_FONT.test(style.fontFamily.split(',')[0])) continue;
        const range = document.createRange();
        range.selectNodeContents(node);
        // Line boxes are taller than the glyphs they hold, so the geometry
        // checks use the middle 70% of each line to avoid false overlaps.
        const rects = [...range.getClientRects()].filter(r => r.width > 0.5 && r.height > 0.5).map(r => {
            const inset = r.height * 0.15;
            return { left: r.left, right: r.right, top: r.top + inset, bottom: r.bottom - inset,
                width: r.width, height: r.height - inset * 2 };
        });
        if (!rects.length) continue;
        texts.push({ el, text: node.nodeValue, rects, style });
    }

    // ---- copy rules ----
    for (const t of texts) {
        if (/[–—]/.test(t.text)) add('ERROR', 'dash', 'em or en dash in rendered text', t.el, t.text);
        if (/\p{Emoji_Presentation}|️/u.test(t.text)) add('ERROR', 'emoji', 'emoji in rendered text', t.el, t.text);
        if (/lorem ipsum|\{\{|\}\}|\bTODO\b/i.test(t.text)) add('ERROR', 'placeholder', 'placeholder text left in output', t.el, t.text);
    }

    const blocks = new Map();
    for (const t of texts) if (!blocks.has(t.el)) blocks.set(t.el, t.el.textContent);
    const wordCount = s => (s.trim().match(/\S+/g) || []).length;
    let totalWords = 0;
    for (const [el, text] of blocks) {
        const direct = [...el.childNodes].filter(n => n.nodeType === 3).map(n => n.nodeValue).join(' ');
        totalWords += wordCount(direct);
        const words = wordCount(text);
        const tag = el.tagName.toLowerCase();
        if (tag === 'h1') {
            if (words > 8) add('ERROR', 'word-cap-title', `hero title is ${words} words (cap 8)`, el, text);
        } else if (tag === 'h2' || tag === 'h3' || tag === 'h4') {
            if (words > 6) add('WARN', 'word-cap-heading', `heading is ${words} words (cap 6)`, el, text);
        } else if (tag === 'li') {
            if (words > 10) add('WARN', 'word-cap-body', `bullet is ${words} words (cap 10)`, el, text);
        } else if (words > 14) {
            add('WARN', 'word-cap-body', `text block is ${words} words (cap 14)`, el, text);
        }
    }

    // ---- type rules ----
    const families = new Map();
    const available = new Map();
    const hasFace = family => {
        if (available.has(family)) return available.get(family);
        const sample = 'AizMmw 01936lIi!';
        const declared = [...document.fonts].some(f =>
            f.family.replace(/["']/g, '').toLowerCase() === family.toLowerCase() && f.status === 'loaded');
        const installed = ['monospace','serif','sans-serif'].some(base => {
            ctx.font = '44px ' + base;
            const fallback = ctx.measureText(sample).width;
            ctx.font = '44px "' + family + '", ' + base;
            return ctx.measureText(sample).width !== fallback;
        });
        available.set(family, declared || installed);
        return declared || installed;
    };
    for (const t of texts) {
        const s = t.style;
        let px = parseFloat(s.fontSize);
        if (t.el instanceof SVGElement && t.el.getScreenCTM) {
            const m = t.el.getScreenCTM();
            if (m) px *= Math.hypot(m.a, m.b);
        } else {
            for (let e = t.el; e; e = e.parentElement) {
                const transform = cs(e).transform;
                if (transform && transform !== 'none') {
                    const m = new DOMMatrixReadOnly(transform);
                    px *= Math.min(Math.hypot(m.a, m.b), Math.hypot(m.c,m.d));
                }
                const scale = cs(e).scale;
                if (scale && scale !== 'none') px *= Math.min(...scale.split(' ').map(Number).map(Math.abs));
                px *= parseFloat(cs(e).zoom) || 1;
            }
        }
        t.px = px;
        if (px < opts.minFont - 0.05) {
            add('ERROR', 'font-size', `text renders at ${Math.round(px * 10) / 10}px (minimum ${opts.minFont}px)`, t.el, t.text);
        }
        const family = s.fontFamily.split(',')[0].trim().replace(/^["']|["']$/g, '');
        if (GENERIC.has(family.toLowerCase())) continue;
        if (!families.has(family)) families.set(family, t);
        const fontSpec = `${s.fontStyle} ${s.fontWeight} 16px "${family}"`;
        let loaded = true;
        try { loaded = document.fonts.check(fontSpec, t.text); } catch (e) { loaded = false; }
        if (!loaded || !hasFace(family)) add(t.el.closest('[data-font-fallback]') ? 'WARN' : 'ERROR', 'font-not-loaded', `font "${family}" ${s.fontWeight} did not load; text is in a fallback font`, t.el, t.text);
    }
    if (families.size > opts.maxFonts) {
        add('ERROR', 'font-count', `${families.size} font families in use (${[...families.keys()].join(', ')}); the limit is ${opts.maxFonts}`);
    }

    // ---- contrast ----
    for (const t of texts) {
        const s = t.style;
        const isSvg = t.el instanceof SVGElement;
        if (!isSvg && (s.backgroundClip === 'text' || s.webkitBackgroundClip === 'text')) continue;
        const paint = isSvg ? s.fill : (s.webkitTextFillColor || s.color);
        if (!paint || paint === 'none' || paint.startsWith('url(')) continue;
        let fg = parseColor(paint);
        if (fg.a === 0) continue;
        const bg = backgroundBehind(t.el, t.rects[0]);
        if (!bg) continue;
        fg = over({ ...fg, a: fg.a * opacityOf(t.el) * (isSvg ? parseFloat(s.fillOpacity || '1') : 1) }, bg.color);
        const ratio = contrast(fg, bg.color);
        const large = t.px >= 24 || (t.px >= 18.66 && parseInt(s.fontWeight, 10) >= 700);
        const need = large ? 3 : opts.contrast;
        if (ratio < need - 0.01) {
            add(bg.approx ? 'WARN' : 'ERROR', 'contrast',
                `contrast ${ratio.toFixed(2)}:1 for ${hex(fg)} on ${hex(bg.color)} (needs ${need}:1)`, t.el, t.text);
        }
    }

    // ---- overflow and clipping ----
    const outside = (r, box) => r.left < box.left - TOL || r.right > box.right + TOL
        || r.top < box.top - TOL || r.bottom > box.bottom + TOL;
    const paintsBox = el => {
        const s = cs(el);
        if (s.backgroundClip === 'text' || s.webkitBackgroundClip === 'text') return false;
        if (s.backgroundImage !== 'none' || parseColor(s.backgroundColor).a > 0) return true;
        return ['Top', 'Right', 'Bottom', 'Left'].some(side =>
            parseFloat(s[`border${side}Width`]) > 0 && s[`border${side}Style`] !== 'none'
            && parseColor(s[`border${side}Color`]).a > 0);
    };
    for (const t of texts) {
        const union = t.rects.reduce((u, r) => ({
            left: Math.min(u.left, r.left), right: Math.max(u.right, r.right),
            top: Math.min(u.top, r.top), bottom: Math.max(u.bottom, r.bottom),
        }), { left: Infinity, right: -Infinity, top: Infinity, bottom: -Infinity });
        if (outside(union, rootRect)) {
            add('ERROR', 'text-outside-canvas', 'text extends past the canvas edge', t.el, t.text);
            continue;
        }
        let reported = false;
        for (let e = t.el; e && e !== root.parentElement && !reported; e = e.parentElement) {
            const s = cs(e);
            const isInline = s.display === 'inline' || s.display === 'contents';
            if (isInline) continue;
            const clips = [s.overflowX, s.overflowY].some(v => v !== 'visible');
            const box = e.getBoundingClientRect();
            if (clips && e !== root && outside(union, box)) {
                add('ERROR', 'text-clipped', 'text is cut off by its container', t.el, t.text);
                reported = true;
            } else if (e !== t.el || !(e instanceof SVGElement)) {
                if (e !== root && !(e instanceof SVGElement) && paintsBox(e)) {
                    if (outside(union, box)) {
                        add('ERROR', 'text-overflows-box', `text spills outside ${describe(e)}`, t.el, t.text);
                        reported = true;
                    }
                    break;
                }
            }
        }
        const es = t.style;
        if (es.textOverflow === 'ellipsis' && t.el.scrollWidth > t.el.clientWidth + 1) {
            add('ERROR', 'text-truncated', 'text is truncated with an ellipsis', t.el, t.text);
        }
    }
    if (root.scrollHeight > root.clientHeight + 1 && cs(root).overflowY !== 'visible') {
        add('ERROR', 'canvas-clipped', 'canvas has a fixed height shorter than its content');
    }
    if (!opts.exact && cs(root).aspectRatio !== 'auto') {
        add('ERROR', 'fixed-aspect', 'canvas root sets aspect-ratio; height must follow content');
    }
    const lowest = texts.reduce((m, t) => Math.max(m, ...t.rects.map(r => r.bottom)), rootRect.top);
    const blank = rootRect.bottom - lowest;
    if (!opts.exact && blank > 200 && blank > rootRect.height * 0.15) {
        add('WARN', 'trailing-blank', `${Math.round(blank)}px of empty space at the bottom of the canvas`);
    }

    // ---- overlapping text ----
    const seenPairs = new Set();
    for (let i = 0; i < texts.length; i++) {
        for (let j = i + 1; j < texts.length; j++) {
            const a = texts[i], b = texts[j];
            if (a.el === b.el || a.el.contains(b.el) || b.el.contains(a.el)) continue;
            let hit = false;
            for (const ra of a.rects) {
                for (const rb of b.rects) {
                    const w = Math.min(ra.right, rb.right) - Math.max(ra.left, rb.left);
                    const h = Math.min(ra.bottom, rb.bottom) - Math.max(ra.top, rb.top);
                    if (w > 2 && h > 2 && w * h > 0.25 * Math.min(ra.width * ra.height, rb.width * rb.height)) hit = true;
                }
            }
            if (!hit) continue;
            const key = describe(a.el) + '|' + describe(b.el) + '|' + clip(a.text);
            if (seenPairs.has(key)) continue;
            seenPairs.add(key);
            add('ERROR', 'text-overlap', `text overlaps "${clip(b.text).slice(0, 40)}"`, a.el, a.text);
        }
    }

    // ---- borders, icons, layout, colour ----
    const hueUse = new Map();
    const noteHue = c => {
        if (c.a < 0.5) return;
        const r = c.r / 255, g = c.g / 255, b = c.b / 255;
        const max = Math.max(r, g, b), min = Math.min(r, g, b), l = (max + min) / 2, d = max - min;
        if (d === 0) return;
        const sat = d / (1 - Math.abs(2 * l - 1));
        if (sat < 0.4 || l < 0.25 || l > 0.8) return;
        let h = max === r ? ((g - b) / d) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
        h = (h * 60 + 360) % 360;
        const bucket = Math.round(h / 30) % 12;
        const entry = hueUse.get(bucket) || { count: 0, sample: hex(c) };
        entry.count++;
        hueUse.set(bucket, entry);
    };
    for (const t of texts) {
        const paint = t.el instanceof SVGElement ? t.style.fill : t.style.color;
        if (paint && paint !== 'none' && !paint.startsWith('url(')) noteHue(parseColor(paint));
    }

    for (const el of root.querySelectorAll('*')) {
        if (isHidden(el)) continue;
        const s = cs(el);
        if (el instanceof SVGGeometryElement) {
            for (const paint of [s.fill, s.stroke]) {
                if (paint && paint !== 'none' && !paint.startsWith('url(')) noteHue(parseColor(paint));
            }
            continue;
        }
        if (el instanceof SVGElement) continue;

        const sides = ['Top', 'Right', 'Bottom', 'Left'].map(side => {
            const w = parseFloat(s[`border${side}Width`]);
            const visible = w > 0 && s[`border${side}Style`] !== 'none' && parseColor(s[`border${side}Color`]).a > 0.05;
            if (visible) noteHue(parseColor(s[`border${side}Color`]));
            return visible ? w : 0;
        });
        const drawn = sides.filter(w => w > 0);
        if (drawn.length === 1 && drawn[0] >= 2) {
            add(drawn[0] >= 3 ? 'ERROR' : 'WARN', 'single-sided-border',
                `${drawn[0]}px border on one side only; use a full perimeter or none`, el, el.textContent);
        }

        if (s.display === 'grid' || s.display === 'inline-grid') {
            const kids = [...el.children].filter(k => !isHidden(k) && cs(k).position !== 'absolute');
            if (kids.length >= 4) {
                const rows = new Map();
                for (const k of kids) {
                    const top = Math.round(k.getBoundingClientRect().top / 4);
                    rows.set(top, (rows.get(top) || []).concat(k));
                }
                const ordered = [...rows.entries()].sort((a, b) => a[0] - b[0]).map(e => e[1]);
                const last = ordered[ordered.length - 1], prev = ordered[ordered.length - 2];
                if (prev && last.length === 1 && prev.length >= 3
                    && last[0].getBoundingClientRect().width < el.getBoundingClientRect().width * 0.6) {
                    add('WARN', 'orphan-card', `last grid row holds one item under a row of ${prev.length}`, el);
                }
            }
        }
    }

    for (const icon of root.querySelectorAll('i[class*="ph-"], iconify-icon, .iconify, img[src*="api.iconify.design"]')) {
        if (isHidden(icon)) continue;
        const ir = icon.getBoundingClientRect();
        const parent = icon.parentElement;
        const pr = parent.getBoundingClientRect();
        const tile = parent !== root && !parent.textContent.trim() && parent.children.length === 1
            && pr.width <= ir.width * 3 && pr.height <= ir.height * 3;
        if (paintsBox(icon) || (tile && paintsBox(parent))) {
            add('ERROR', 'boxed-icon', 'icon sits in a background or border tile; render the glyph directly', icon);
        }
    }

    const hues = [...hueUse.values()].filter(e => e.count >= 2);
    if (hues.length > opts.maxHues) {
        add('WARN', 'accent-count', `${hues.length} distinct colour families in use (${hues.map(e => e.sample).join(', ')}); a style allows one accent pair plus positive and negative`);
    }

    // ---- data and assets ----
    // Numeric relationships are declared in #aiz-data. Nearby rates are not additive.
    if (!texts.length && !root.querySelector('img,svg,canvas')) {
        add('ERROR','empty-canvas','canvas has no visible content',root);
    }
    if (rootRect.width < 1 || rootRect.height < 1 || isHidden(root)) {
        add('ERROR','empty-canvas','canvas is invisible or has no area',root);
    }
    if (opts.exact && (Math.abs(rootRect.width - opts.exact[0]) > 0.1 ||
        Math.abs(rootRect.height - opts.exact[1]) > 0.1 ||
        root.scrollWidth > root.clientWidth + 1 || root.scrollHeight > root.clientHeight + 1)) {
        add('ERROR','exact-size','content does not fit the requested dimensions',root);
    }
    if (opts.width && document.documentElement.scrollWidth > innerWidth + 1) {
        add('ERROR','viewport-overflow','document is wider than the target viewport',root);
    }
    for (const graphic of root.querySelectorAll('svg,canvas,img,[data-chart],.xy-chart,[data-canvas-ready]')) {
        if (graphic.closest('[data-check-ignore]')) continue;
        const r = graphic.getBoundingClientRect();
        if (isHidden(graphic) || !r.width || !r.height) {
            if (graphic.matches('[data-chart],.xy-chart,[data-canvas-ready]')) {
                add('ERROR','chart-hidden','required chart has no visible area',graphic);
            }
            continue;
        }
        if (outside(r, rootRect)) add('ERROR','graphic-outside-canvas','graphic extends beyond canvas',graphic);
        if (graphic.matches('svg') && ![...graphic.querySelectorAll('path,rect,circle,line,polyline,polygon,ellipse,image,text,use')].some(el => {
            const rect = el.getBoundingClientRect();
            const style = cs(el);
            return (rect.width || rect.height) && !isHidden(el) && !el.closest('defs,clipPath,mask,symbol') &&
                (style.fill !== 'none' || style.stroke !== 'none' || el.matches('image,use'));
        })) add('ERROR','empty-svg','SVG has no visible marks',graphic);
        if (graphic.matches('canvas')) {
            try {
                const probe = document.createElement('canvas');
                probe.width = probe.height = 128;
                const ctx = probe.getContext('2d');
                ctx.drawImage(graphic,0,0,128,128);
                const pixels = new Uint32Array(ctx.getImageData(0,0,128,128).data.buffer);
                if (!pixels.some(c => c !== pixels[0])) add('ERROR','empty-chart','blank bitmap chart',graphic);
            } catch (error) {
                add('ERROR','chart-unreadable','unable to inspect chart pixels',graphic);
            }
        }
        if (!graphic.matches('svg,canvas') && graphic.matches('[data-chart],.xy-chart,[data-canvas-ready]') &&
            !graphic.querySelector('svg,canvas,[data-mark]') && !graphic.textContent.trim()) {
            add('ERROR','empty-chart','chart contains no marks',graphic);
        }
    }
    for (const img of root.querySelectorAll('img')) {
        if (!isHidden(img) && (!img.complete || img.naturalWidth === 0)) {
            add('ERROR', 'broken-image', `image failed to load: ${img.getAttribute('src')}`, img);
        }
    }
    for (const c of root.querySelectorAll('canvas')) {
        if (!isHidden(c) && c.clientWidth > 0 && c.width < c.clientWidth * devicePixelRatio * 0.9) {
            add('WARN', 'blurry-canvas', `canvas backing store is ${c.width}px for a ${c.clientWidth}px box at ${devicePixelRatio}x; scale it by devicePixelRatio`, c);
        }
    }

    const locks = {};
    for (const node of root.querySelectorAll('[data-locked]')) {
        const id = node.dataset.sectionId || node.id;
        if (!id || Object.hasOwn(locks,id)) {
            add('ERROR','lock-id','locked section requires a unique id or data-section-id',node);
        } else {
            locks[id] = node.outerHTML;
        }
    }
    return {
        findings, locks,
        stats: {
            width: Math.round(rootRect.width),
            height: Math.round(rootRect.height),
            words: totalWords,
            fonts: [...families.keys()],
            smallestText: texts.length ? Math.round(Math.min(...texts.map(t => t.px)) * 10) / 10 : null,
        },
    };
}
"""

EXAMPLES_PER_RULE = 3


def inspect_page(page, selector, diagnostics, args, previous=None):
    """Run all applicable checks against the same frozen page used for capture."""
    scale, exact = dimensions(args.size, args.width, args.scale)
    result = page.evaluate(_CHECK_JS, {
        "selector": selector, "minFont": args.min_font, "contrast": args.contrast,
        "maxFonts": args.max_fonts, "maxHues": args.max_hues, "exact": exact, "width": args.width,
    })
    result["stats"].update(scale=scale, mode="linked" if args.linked else "offline")
    findings = result["findings"]
    findings.extend(check_document(page, selector))
    locks = result.pop("locks")
    if previous is not None:
        for section, snapshot in previous.items():
            if locks.get(section) != snapshot:
                findings.append(dict(level="ERROR", rule="lock-conflict", where=section, text="",
                                     message=f"Locked section {section} changed or was removed"))
    elif locks:
        diagnostics.warnings.append("Locked sections present. Use --baseline to verify unchanged markup.")
    result["dependencies"] = sorted(set(diagnostics.dependencies))
    if not args.linked and result["dependencies"]:
        diagnostics.console_errors.append("External dependencies attempted while offline")
    for message in diagnostics.console_errors:
        findings.append({"level": "ERROR", "rule": "page-error", "message": message, "where": "", "text": ""})
    for url in diagnostics.failed_requests:
        findings.append(
            {"level": "ERROR", "rule": "asset-failed", "message": f"failed to load {url}", "where": "", "text": ""}
        )
    for message in diagnostics.warnings:
        findings.append({"level": "WARN", "rule": "page-warning", "message": message, "where": "", "text": ""})

    allowed = {r.strip() for r in args.allow.split(",") if r.strip()}
    if allowed - {"single-sided-border"}:
        raise ValueError("Only single-sided-border can be a style exception")
    for f in findings:
        if f["level"] == "ERROR" and f["rule"] in allowed:
            f["level"] = "WARN"
    result["findings"] = findings
    result["errors"] = sum(f["level"] == "ERROR" for f in findings)
    result["warnings"] = sum(f["level"] == "WARN" for f in findings)
    result["status"] = ("Draft with issues" if result["errors"] else
                        "Limited review" if any(f["rule"] == "legacy" for f in findings)
                        else "Automated checks passed. Visual review required.")
    return result


def read_locks(args):
    if not args.baseline:
        return None
    with prepared_page(args.baseline, args.scale, args.selector, size=args.size, width=args.width,
                       linked=args.linked) as (page, selector, diagnostics):
        if diagnostics.console_errors or diagnostics.failed_requests:
            raise ValueError("Locked baseline could not be rendered")
        return page.evaluate("""sel => {
            const nodes = [...document.querySelector(sel).querySelectorAll('[data-locked]')];
            const entries = nodes.map(el => [el.dataset.sectionId || el.id, el.outerHTML]);
            if (entries.some(([key]) => !key) || new Set(entries.map(([key]) => key)).size !== nodes.length)
                throw Error('Locked baseline has invalid section IDs');
            return Object.fromEntries(entries);
        }""", selector)


def run_checks(html_path, args):
    previous = read_locks(args)
    with prepared_page(html_path, args.scale, args.selector, size=args.size, width=args.width,
                       linked=args.linked) as (page, selector, diagnostics):
        return inspect_page(page, selector, diagnostics, args, previous)


def print_report(html_path: Path, result: dict) -> None:
    stats = result["stats"]
    print(f"check: {html_path}")
    print(
        f"  canvas {stats['width']}x{stats['height']}  |  {stats['words']} words  |  "
        f"fonts: {', '.join(stats['fonts']) or 'none'}  |  smallest text {stats['smallestText']}px"
    )
    grouped: OrderedDict[tuple[str, str], list[dict]] = OrderedDict()
    for level in ("ERROR", "WARN"):
        for f in result["findings"]:
            if f["level"] == level:
                grouped.setdefault((level, f["rule"]), []).append(f)
    for (level, rule), items in grouped.items():
        print(f"\n{level:<5} {rule}  ({len(items)})")
        for f in items[:EXAMPLES_PER_RULE]:
            where = f" [{f['where']}]" if f["where"] else ""
            text = f'  "{f["text"]}"' if f["text"] else ""
            print(f"    {f['message']}{where}{text}")
        if len(items) > EXAMPLES_PER_RULE:
            print(f"    ... and {len(items) - EXAMPLES_PER_RULE} more")


def main() -> int:
    p = argparse.ArgumentParser(description="Quality gate for an infographic HTML file")
    p.add_argument("html", help="path to the HTML file")
    add_options(p)
    p.add_argument("--min-font", type=float, default=11.0)
    p.add_argument("--contrast", type=float, default=4.5)
    p.add_argument("--max-hues", type=int, default=4)
    args = p.parse_args()

    html_path = Path(args.html).resolve()
    if not html_path.is_file():
        sys.stderr.write(f"Input file not found: {html_path}\n")
        return 2

    try:
        result = run_checks(html_path, args)
    except Exception as e:  # noqa: BLE001
        sys.stderr.write(f"CHECK_FAILED: {e}\n")
        return 2

    errors = sum(1 for f in result["findings"] if f["level"] == "ERROR")
    warnings = sum(1 for f in result["findings"] if f["level"] == "WARN")
    if args.json:
        print(json.dumps({**result, "errors": errors, "warnings": warnings}, indent=2))
    else:
        print_report(html_path, result)
        print(result["status"])
        verdict = "FAILED" if errors else "PASSED"
        print(f"\n{verdict}: {errors} errors, {warnings} warnings")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
