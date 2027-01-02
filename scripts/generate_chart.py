#!/usr/bin/env python3
"""Generate three 2400x1350 (16:9, 2x Retina) Minimal Swiss Card market snapshot
charts from data/latest_market_data.json using HTML/CSS + Playwright Chromium:
  - data/chart_daily_close.png   (07:30 Daily Close)
  - data/chart_futures_pulse.png (14:30 Futures Pulse)
  - data/chart_us_watchlist.png  (20:30 US Session Watchlist)

Offline-safe typography (zero external network calls). Never displays competitor
exchange names.
"""

from __future__ import annotations

import datetime
import html
import json
import os
import struct
import sys
from typing import Any, Optional

from playwright.sync_api import sync_playwright

VIEWPORT_WIDTH = 1200
VIEWPORT_HEIGHT = 675
DEVICE_SCALE_FACTOR = 2
EXPECTED_PIXELS = (
    VIEWPORT_WIDTH * DEVICE_SCALE_FACTOR,
    VIEWPORT_HEIGHT * DEVICE_SCALE_FACTOR,
)

FOOTER_SOURCE = "Source: Binance Spot 24h & Market Perp Data · NFA"

# Guardrail against accidental competitor exchange leakage in rendered HTML
FORBIDDEN_TERMS = (
    "hyperliquid",
    "bybit",
    "okx",
    "coinbase",
    "kraken",
    "bitget",
    "kucoin",
    "deribit",
    "gate.io",
    "mexc",
)


def strip_usdt(symbol: str) -> str:
    """Return base asset name from a USDT pair or -PERP symbol."""
    s = str(symbol or "")
    if s.endswith("USDT"):
        return s[:-4]
    if s.endswith("-PERP"):
        return s[:-5]
    return s


def esc(value: Any) -> str:
    """HTML-escape any value safely."""
    return html.escape(str(value if value is not None else ""), quote=True)


def format_price(price: Any) -> str:
    """Format asset prices cleanly across BTC ($49,188) down to micro-caps ($0.00469)."""
    if price is None:
        return "N/A"
    p = float(price)
    if p <= 0:
        return "$0.00"
    if p >= 1000:
        return f"${p:,.0f}"
    if p >= 100:
        return f"${p:,.1f}"
    if p >= 1:
        return f"${p:,.2f}"
    if p >= 0.01:
        formatted = f"{p:.4f}".rstrip("0")
        if len(formatted.split(".")[1]) < 2:
            formatted = f"{p:.2f}"
        return f"${formatted}"
    if p >= 0.0001:
        formatted = f"{p:.6f}".rstrip("0")
        if len(formatted.split(".")[1]) < 4:
            formatted = f"{p:.4f}"
        return f"${formatted}"
    formatted = f"{p:.8f}".rstrip("0")
    return f"${formatted}"


def format_compact_usd(value: Any) -> str:
    """Format large USD figures as $2.52B, $780M, $22.0M, $1.43M, or $92K."""
    if value is None:
        return "N/A"
    v = float(value)
    abs_v = abs(v)
    sign = "-" if v < 0 else ""
    if abs_v >= 1_000_000_000:
        return f"{sign}${abs_v / 1_000_000_000:.2f}B"
    if abs_v >= 100_000_000:
        return f"{sign}${abs_v / 1_000_000:.0f}M"
    if abs_v >= 10_000_000:
        return f"{sign}${abs_v / 1_000_000:.1f}M"
    if abs_v >= 1_000_000:
        return f"{sign}${abs_v / 1_000_000:.2f}M"
    if abs_v >= 1_000:
        return f"{sign}${abs_v / 1_000:.0f}K"
    return f"{sign}${abs_v:.0f}"


def format_pct(value: Any, decimals: int = 2) -> str:
    """Format percentage with explicit + or - sign."""
    if value is None:
        return "N/A"
    v = float(value)
    sign = "+" if v > 0 else ""
    return f"{sign}{v:.{decimals}f}%"


def format_funding_hero(value: Any) -> str:
    """Format hero funding rate concisely so it stays crisp at 68-74px display size."""
    if value is None:
        return "N/A"
    v = float(value)
    decimals = 2 if abs(v) >= 0.1 else 3
    return format_pct(v, decimals)


def format_utc_label(timestamp_utc: str) -> str:
    """Format ISO timestamp_utc as 'YYYY-MM-DD HH:MM UTC'."""
    if not timestamp_utc:
        return "UTC N/A"
    try:
        dt = datetime.datetime.fromisoformat(timestamp_utc.replace("Z", "+00:00"))
        return dt.strftime("%Y-%m-%d %H:%M UTC")
    except ValueError:
        return timestamp_utc


def tone_class(value: Any) -> str:
    """Return semantic CSS tone class: 'up', 'down', or 'flat'."""
    if value is None:
        return "flat"
    v = float(value)
    if v > 0:
        return "up"
    if v < 0:
        return "down"
    return "flat"


def format_signed_compact_usd(value: Any) -> str:
    """Format signed USD delta as +$1.2B, -$840M, or +$45.2M."""
    if value is None:
        return ""
    v = float(value)
    abs_v = abs(v)
    sign = "+" if v > 0 else ("-" if v < 0 else "")
    if abs_v >= 1_000_000_000:
        return f"{sign}${abs_v / 1_000_000_000:.2f}B"
    if abs_v >= 100_000_000:
        return f"{sign}${abs_v / 1_000_000:.0f}M"
    if abs_v >= 10_000_000:
        return f"{sign}${abs_v / 1_000_000:.1f}M"
    if abs_v >= 1_000_000:
        return f"{sign}${abs_v / 1_000_000:.2f}M"
    if abs_v >= 1_000:
        return f"{sign}${abs_v / 1_000:.0f}K"
    return f"{sign}${abs_v:.0f}"


def render_orderflow_pills(orderflow: dict[str, Any] | None) -> str:
    """Render compact Hero Card orderflow pills (Taker Buy XX%, Vol X.Xx) when available."""
    if not isinstance(orderflow, dict):
        return ""
    pills: list[str] = []
    tb = orderflow.get("taker_buy_pct_24h")
    if tb is not None:
        tb_val = float(tb)
        tb_tone = "up" if tb_val >= 53.0 else ("down" if tb_val <= 47.0 else "flat")
        pills.append(
            f'<span class="pill of-pill {tb_tone}">Taker Buy {tb_val:.0f}%</span>'
        )
    vs = orderflow.get("vol_spike_ratio")
    if vs is not None:
        vs_val = float(vs)
        vs_tone = "gold" if vs_val >= 1.8 else "flat"
        pills.append(
            f'<span class="pill of-pill {vs_tone}">Vol {vs_val:.1f}x</span>'
        )
    if not pills:
        return ""
    return f'<div class="of-pills num">{"".join(pills)}</div>'


def render_macro_strip(macro: dict[str, Any] | None) -> str:
    """Render compact single-line Fear & Greed + Stablecoins 7d strip (only non-None fields)."""
    if not isinstance(macro, dict):
        return ""
    items: list[str] = []
    fg = macro.get("fear_greed")
    if isinstance(fg, dict) and fg.get("value") is not None:
        fg_val = int(fg["value"])
        items.append(f'<span>Fear &amp; Greed: <strong>{fg_val}</strong></span>')
    sc = macro.get("stablecoins")
    if isinstance(sc, dict) and sc.get("stablecoin_7d_change_usd") is not None:
        delta = float(sc["stablecoin_7d_change_usd"])
        sc_tone = tone_class(delta)
        items.append(
            f'<span>Stablecoins 7d: <strong class="{sc_tone}">'
            f'{esc(format_signed_compact_usd(delta))}</strong></span>'
        )
    if not items:
        return ""
    return f'<div class="macro-line num">{"".join(items)}</div>'


def render_institutional_strip(
    etf_flow: dict[str, Any] | None,
    futures_pos: dict[str, Any] | None,
) -> str:
    """Render compact single-line US Spot ETF + Top Trader L/S strip for Daily Close BTC Anchor."""
    items: list[str] = []
    if isinstance(etf_flow, dict) and etf_flow.get("total_net_flow_m") is not None:
        val = float(etf_flow["total_net_flow_m"])
        sign = "+" if val > 0 else ("-" if val < 0 else "")
        etf_tone = tone_class(val)
        items.append(
            f'<span>US Spot ETF: <strong class="{etf_tone}">'
            f'{esc(f"{sign}${abs(val):.1f}M")}</strong></span>'
        )
    if isinstance(futures_pos, dict) and futures_pos.get("top_trader_pos_ls") is not None:
        ls_val = float(futures_pos["top_trader_pos_ls"])
        ls_tone = "up" if ls_val > 1.05 else ("down" if ls_val < 0.95 else "flat")
        items.append(
            f'<span>Top Trader L/S: <strong class="{ls_tone}">{ls_val:.2f}</strong></span>'
        )
    if not items:
        return ""
    sep = '<span class="inst-sep">·</span>'
    return f'<div class="inst-line num">{sep.join(items)}</div>'


BASE_CSS = """
:root {
  --bg: #F7F7F5;
  --surface: #FFFFFF;
  --surface-subtle: #FAFAF7;
  --track: #EFEFE9;
  --border: #E5E5E0;
  --border-soft: #EFEFEA;
  --ink: #111111;
  --muted: #666660;
  --gold: #F0B90B;
  --gold-soft: #FEF8E6;
  --up: #0E9F6E;
  --up-bg: #E8F7F1;
  --down: #DC2626;
  --down-bg: #FDECEC;
  --flat-bg: #F1F1EC;
}

* {
  box-sizing: border-box;
  margin: 0;
  padding: 0;
}

html, body {
  width: 1200px;
  height: 675px;
  overflow: hidden;
  background: var(--bg);
  color: var(--ink);
  font-family: Inter, "Helvetica Neue", Arial, "Liberation Sans", system-ui, -apple-system, sans-serif;
  -webkit-font-smoothing: antialiased;
  text-rendering: geometricPrecision;
}

.num {
  font-variant-numeric: tabular-nums;
  font-feature-settings: "tnum" 1;
}

.canvas {
  width: 1200px;
  height: 675px;
  background: var(--bg);
  display: flex;
  flex-direction: column;
  position: relative;
}

.top-accent {
  width: 100%;
  height: 4px;
  background: var(--gold);
  flex-shrink: 0;
}

.frame {
  flex: 1;
  display: flex;
  flex-direction: column;
  padding: 24px 36px 20px 36px;
  min-height: 0;
}

/* Header */
.header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-bottom: 16px;
  border-bottom: 1px solid var(--border);
  flex-shrink: 0;
}

.header-left {
  display: flex;
  align-items: center;
  gap: 14px;
}

.header-bar {
  width: 4px;
  height: 36px;
  background: var(--gold);
  border-radius: 2px;
  flex-shrink: 0;
}

.title {
  font-size: 22px;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--ink);
  line-height: 1.15;
}

.subtitle {
  font-size: 13px;
  font-weight: 400;
  color: var(--muted);
  margin-top: 3px;
  line-height: 1.2;
}

.utc-badge {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 8px 14px;
  font-size: 13px;
  font-weight: 600;
  color: var(--ink);
  white-space: nowrap;
}

.utc-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--gold);
  flex-shrink: 0;
}

/* Main Swiss Asymmetric Grid */
.grid-main {
  flex: 1;
  display: grid;
  grid-template-columns: 432px 1fr;
  gap: 20px;
  padding: 20px 0 18px 0;
  min-height: 0;
}

.grid-main.wide-left {
  grid-template-columns: 452px 1fr;
}

.col-stack {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-height: 0;
}

.card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 22px 24px;
  display: flex;
  flex-direction: column;
  min-height: 0;
}

.card-hero {
  flex: 1;
  justify-content: space-between;
  position: relative;
}

.card-anchor {
  flex-shrink: 0;
  padding: 18px 24px;
}

.card-table {
  height: 100%;
  padding: 20px 24px 16px 24px;
}

.kicker {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.05em;
  color: var(--muted);
  text-transform: uppercase;
}

.kicker-mark {
  width: 8px;
  height: 8px;
  background: var(--gold);
  border-radius: 2px;
  flex-shrink: 0;
}

.card-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--border);
  flex-shrink: 0;
}

.card-head-title {
  font-size: 14px;
  font-weight: 700;
  letter-spacing: 0.02em;
  color: var(--ink);
}

.card-head-meta {
  font-size: 12px;
  color: var(--muted);
  white-space: nowrap;
}

/* Hero Metric Typography */
.hero-asset-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  margin-top: 12px;
}

.hero-symbol {
  font-size: 28px;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--ink);
  line-height: 1.1;
}

.hero-symbol-sub {
  font-size: 15px;
  font-weight: 500;
  color: var(--muted);
  margin-left: 4px;
}

.hero-value-block {
  margin: 12px 0 14px 0;
}

.hero-metric {
  font-size: 72px;
  font-weight: 800;
  letter-spacing: -0.035em;
  line-height: 0.98;
  white-space: nowrap;
}

.hero-metric.size-md {
  font-size: 64px;
}

.hero-caption {
  font-size: 13px;
  color: var(--muted);
  margin-top: 8px;
}

.hero-stats {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 16px;
  padding-top: 16px;
  border-top: 1px solid var(--border);
}

.hero-stats.cols-3 {
  grid-template-columns: repeat(3, 1fr);
  gap: 12px;
}

.stat-label {
  font-size: 11.5px;
  font-weight: 600;
  color: var(--muted);
  margin-bottom: 4px;
  white-space: nowrap;
}

.stat-val {
  font-size: 19px;
  font-weight: 700;
  color: var(--ink);
  white-space: nowrap;
}

.stat-val.compact {
  font-size: 17px;
}

/* Semantic tones & badges */
.up { color: var(--up); }
.down { color: var(--down); }
.flat { color: var(--muted); }

.pill {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 5px 11px;
  border-radius: 4px;
  font-size: 13.5px;
  font-weight: 700;
  white-space: nowrap;
  line-height: 1.1;
}

.pill.up {
  background: var(--up-bg);
  color: var(--up);
}

.pill.down {
  background: var(--down-bg);
  color: var(--down);
}

.pill.flat {
  background: var(--flat-bg);
  color: var(--muted);
}

.pill.hero-pill {
  font-size: 17px;
  padding: 6px 12px;
}

.pill.dir-pill {
  font-size: 12px;
  font-weight: 600;
  padding: 4px 10px;
}

/* Anchor card (BTC / Major Perp OI / Major Liquidity) */
.anchor-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}

.anchor-main {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
}

.anchor-price {
  font-size: 32px;
  font-weight: 800;
  letter-spacing: -0.025em;
  color: var(--ink);
  line-height: 1.05;
  white-space: nowrap;
}

.anchor-meta {
  display: flex;
  align-items: center;
  gap: 18px;
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px solid var(--border-soft);
  font-size: 13px;
  color: var(--muted);
}

.anchor-meta strong {
  color: var(--ink);
  font-weight: 700;
}

/* Table rows */
.table-cols {
  display: grid;
  align-items: center;
  padding: 10px 4px 8px 4px;
  border-bottom: 1px solid var(--border);
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.04em;
  color: var(--muted);
  text-transform: uppercase;
  flex-shrink: 0;
}

.table-body {
  flex: 1;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  min-height: 0;
}

.t-row {
  display: grid;
  align-items: center;
  padding: 10px 4px;
  border-bottom: 1px solid var(--border-soft);
  flex: 1;
}

.t-row:last-child {
  border-bottom: none;
}

.t-row.is-top {
  background: var(--surface-subtle);
  margin: 0 -8px;
  padding-left: 12px;
  padding-right: 12px;
  border-radius: 4px;
}

.rank {
  font-size: 13px;
  font-weight: 700;
  color: var(--muted);
}

.rank-top {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 22px;
  background: var(--gold-soft);
  border: 1px solid var(--gold);
  border-radius: 4px;
  font-size: 12px;
  font-weight: 700;
  color: #8A6700;
}

.asset-cell {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.asset-name {
  font-size: 16px;
  font-weight: 700;
  color: var(--ink);
  line-height: 1.15;
  white-space: nowrap;
}

.asset-price {
  font-size: 12.5px;
  font-weight: 500;
  color: var(--muted);
  margin-top: 2px;
  white-space: nowrap;
}

/* Bars */
.bar-wrap {
  width: 100%;
  height: 10px;
  background: var(--track);
  border-radius: 3px;
  overflow: hidden;
  position: relative;
}

.bar-fill {
  height: 100%;
  border-radius: 3px;
}

.bar-fill.up { background: var(--up); }
.bar-fill.down { background: var(--down); }
.bar-fill.gold { background: var(--gold); }
.bar-fill.ink { background: var(--ink); }

/* Diverging center-zero bar (Futures Funding) */
.div-track {
  width: 100%;
  height: 12px;
  background: var(--track);
  border-radius: 3px;
  position: relative;
  overflow: hidden;
}

.div-zero {
  position: absolute;
  left: 50%;
  top: 0;
  bottom: 0;
  width: 1.5px;
  background: #BDBDB5;
  transform: translateX(-50%);
  z-index: 2;
}

.div-fill {
  position: absolute;
  top: 0;
  bottom: 0;
  border-radius: 2px;
  z-index: 1;
}

.div-fill.down {
  background: var(--down);
  right: 50%;
}

.div-fill.up {
  background: var(--up);
  left: 50%;
}

.right { text-align: right; }
.center { text-align: center; }

.vol-cell {
  font-size: 14px;
  font-weight: 600;
  color: var(--ink);
  white-space: nowrap;
}

.pct-cell {
  font-size: 16px;
  font-weight: 700;
  white-space: nowrap;
}

/* Bottom Reference Strip inside right card */
.ref-strip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-top: 12px;
  margin-top: 4px;
  border-top: 1px solid var(--border);
  font-size: 12.5px;
  color: var(--muted);
  flex-shrink: 0;
}

.ref-items {
  display: flex;
  align-items: center;
  gap: 18px;
}

.ref-item {
  display: inline-flex;
  align-items: baseline;
  gap: 5px;
  white-space: nowrap;
}

.ref-item strong {
  color: var(--ink);
  font-weight: 700;
}

/* Major Perp OI dual box (Chart 2 bottom-left) */
.dual-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
  margin-top: 10px;
}

.dual-col {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.dual-col + .dual-col {
  padding-left: 16px;
  border-left: 1px solid var(--border);
}

.dual-asset {
  font-size: 12px;
  font-weight: 700;
  color: var(--muted);
}

.dual-val {
  font-size: 23px;
  font-weight: 800;
  letter-spacing: -0.02em;
  color: var(--ink);
  white-space: nowrap;
}

.dual-sub {
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
}

/* Major Liquidity compact rows (Chart 3 bottom-left) */
.major-list {
  display: flex;
  flex-direction: column;
  margin-top: 6px;
}

.major-row {
  display: grid;
  grid-template-columns: 56px 1fr 96px 86px;
  align-items: center;
  padding: 6.5px 0;
  border-bottom: 1px solid var(--border-soft);
}

.major-row:last-child {
  border-bottom: none;
  padding-bottom: 0;
}

.of-pills {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 9px;
}

.pill.of-pill {
  font-size: 11.5px;
  font-weight: 700;
  padding: 3px 9px;
  border-radius: 4px;
}

.pill.gold {
  background: var(--gold-soft);
  color: #8A6700;
}

.macro-line {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px dashed var(--border);
  font-size: 11.5px;
  color: var(--muted);
  white-space: nowrap;
}

.macro-line strong {
  color: var(--ink);
  font-weight: 700;
}

.macro-line strong.up {
  color: var(--up);
}

.macro-line strong.down {
  color: var(--down);
}

.inst-line {
  display: flex;
  align-items: center;
  justify-content: flex-start;
  gap: 8px;
  margin-top: 6px;
  padding-top: 6px;
  border-top: 1px dashed var(--border-soft);
  font-size: 11px;
  color: var(--muted);
  white-space: nowrap;
}

.inst-line strong {
  color: var(--ink);
  font-weight: 700;
}

.inst-line strong.up {
  color: var(--up);
}

.inst-line strong.down {
  color: var(--down);
}

.inst-sep {
  color: var(--border);
  font-weight: 700;
}

.major-sym {
  font-size: 15px;
  font-weight: 700;
  color: var(--ink);
}

.major-px {
  font-size: 14px;
  font-weight: 600;
  color: var(--ink);
  white-space: nowrap;
}

.major-sub {
  font-size: 11.5px;
  color: var(--muted);
  white-space: nowrap;
}

/* Empty state */
.empty-state {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--muted);
  font-size: 14px;
  text-align: center;
}

/* Footer */
.footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-top: 12px;
  border-top: 1px solid var(--border);
  font-size: 12px;
  color: var(--muted);
  flex-shrink: 0;
}

.footer-tag {
  font-weight: 700;
  letter-spacing: 0.05em;
  color: var(--ink);
}
"""


def wrap_html(
    title: str,
    subtitle: str,
    timestamp_utc: str,
    session_tag: str,
    body_html: str,
    extra_css: str = "",
) -> str:
    """Assemble a self-contained offline HTML document at fixed 1200x675px."""
    utc_label = format_utc_label(timestamp_utc)
    doc = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=1200, initial-scale=1" />
  <title>{esc(title)}</title>
  <style>{BASE_CSS}{extra_css}</style>
</head>
<body>
  <main class="canvas">
    <div class="top-accent"></div>
    <div class="frame">
      <header class="header">
        <div class="header-left">
          <div class="header-bar"></div>
          <div>
            <h1 class="title">{esc(title)}</h1>
            <p class="subtitle">{esc(subtitle)}</p>
          </div>
        </div>
        <div class="utc-badge num">
          <span class="utc-dot"></span>
          <span>{esc(utc_label)}</span>
        </div>
      </header>
      {body_html}
      <footer class="footer">
        <span>{esc(FOOTER_SOURCE)}</span>
        <span class="footer-tag num">{esc(session_tag)}</span>
      </footer>
    </div>
  </main>
</body>
</html>
"""
    lowered = doc.lower()
    for term in FORBIDDEN_TERMS:
        if term in lowered:
            raise ValueError(f"Forbidden competitor term detected in chart HTML: {term}")
    return doc


def find_major(majors: list[dict], symbol: str) -> dict | None:
    """Locate a major pair entry by exact symbol (e.g., BTCUSDT)."""
    for item in majors:
        if item.get("symbol") == symbol:
            return item
    return majors[0] if majors else None


def _normalize_featured_symbol(featured_symbol: Optional[str]) -> Optional[str]:
    """Normalize a featured coin ticker (e.g. '$BANANA', 'BANANAUSDT', 'banana') to base uppercase."""
    if not featured_symbol:
        return None
    base = strip_usdt(str(featured_symbol).strip().upper().lstrip("$"))
    return base or None


def _find_spot_or_perp_for_featured(data: dict, feat_base: str) -> Optional[dict]:
    """Locate featured coin in top_spot_movers, major_pairs, or top_futures_funding,
    cross-enriching Spot entries with Perp funding/OI if present."""
    all_movers = data.get("top_spot_movers", []) or []
    all_majors = data.get("major_pairs", []) or []
    all_funding = data.get("top_futures_funding", []) or []

    perp_by_base: dict[str, dict] = {}
    for p in all_funding:
        b = str(p.get("asset") or strip_usdt(p.get("symbol", ""))).upper()
        if b:
            perp_by_base[b] = p

    for item in all_movers:
        if strip_usdt(item.get("symbol", "")).upper() == feat_base:
            rec = dict(item)
            perp = perp_by_base.get(feat_base)
            if perp:
                rec.setdefault("openInterestUsd", perp.get("openInterestUsd"))
                rec.setdefault("fundingRate8hEquivPercent", perp.get("fundingRate8hEquivPercent"))
                rec.setdefault("lastFundingRatePercent", perp.get("lastFundingRatePercent"))
            return rec

    for item in all_majors:
        if strip_usdt(item.get("symbol", "")).upper() == feat_base:
            return dict(item)

    if feat_base in perp_by_base:
        p = perp_by_base[feat_base]
        return {
            "symbol": f"{feat_base}USDT",
            "asset": feat_base,
            "price": p.get("markPrice"),
            "priceChangePercent": p.get("priceChangePercent"),
            "quoteVolume": p.get("quoteVolume"),
            "openInterestUsd": p.get("openInterestUsd"),
            "fundingRate8hEquivPercent": p.get("fundingRate8hEquivPercent"),
            "lastFundingRatePercent": p.get("lastFundingRatePercent"),
            "orderflow": p.get("orderflow"),
        }

    return None


def _find_perp_for_featured(data: dict, feat_base: str) -> Optional[dict]:
    """Locate featured coin in top_futures_funding (or major_pairs with perp funding)."""
    for item in data.get("top_futures_funding", []) or []:
        b = str(item.get("asset") or strip_usdt(item.get("symbol", ""))).upper()
        if b == feat_base:
            return dict(item)

    for item in data.get("major_pairs", []) or []:
        b = strip_usdt(item.get("symbol", "")).upper()
        if b == feat_base and item.get("fundingRate8hEquivPercent") is not None:
            rec = dict(item)
            rec["asset"] = b
            rec.setdefault("markPrice", item.get("price"))
            return rec

    return None


def build_daily_close_html(data: dict, featured_symbol: Optional[str] = None) -> str:
    """07:30 Daily Close:
    Hero = Featured altcoin (when passed & found in Spot/Perp data) or Top #1 Altcoin Mover (>$10M 24h Spot Vol)
    Bottom-Left = BTC Anchor
    Right = Top 5 Altcoin Spot Movers + Major Pairs reference strip (highlights featured row if present).
    """
    majors = data.get("major_pairs", [])[:4]
    movers = data.get("top_spot_movers", [])[:5]
    timestamp_utc = data.get("timestamp_utc", "")

    btc = find_major(majors, "BTCUSDT")
    other_majors = [m for m in majors if m.get("symbol") != "BTCUSDT"][:3]

    feat_base = _normalize_featured_symbol(featured_symbol)
    featured_item = _find_spot_or_perp_for_featured(data, feat_base) if feat_base else None

    if featured_item is not None:
        hero_item = featured_item
        h_base = strip_usdt(hero_item.get("symbol", "")).upper()
        rank_pos = next(
            (i + 1 for i, m in enumerate(movers) if strip_usdt(m.get("symbol", "")).upper() == h_base),
            None,
        )
        if rank_pos == 1:
            hero_kicker = "#1 Altcoin Spot Mover · >$10M Vol"
            hero_pill_label = "24h Leader"
        elif rank_pos is not None:
            hero_kicker = f"#{rank_pos} Altcoin Spot Mover · >$10M Vol"
            hero_pill_label = "Spotlight"
        else:
            hero_kicker = "Spotlight Spot Mover · >$10M Vol"
            hero_pill_label = "Spotlight"
    else:
        # Hero selection: Top #1 altcoin mover (> $10M vol), fallback to top major if empty
        hero_item = movers[0] if movers else (
            max(majors, key=lambda x: abs(float(x.get("priceChangePercent") or 0.0)))
            if majors
            else None
        )
        hero_kicker = (
            "#1 Altcoin Spot Mover · >$10M Vol" if movers else "Top Major Spot Mover"
        )
        hero_pill_label = "24h Leader"

    hero_base = strip_usdt(hero_item.get("symbol", "")).upper() if hero_item else None

    if hero_item:
        h_asset = strip_usdt(hero_item.get("symbol", ""))
        h_pct = float(hero_item.get("priceChangePercent") or 0.0)
        h_tone = tone_class(h_pct)
        h_price = format_price(hero_item.get("price"))
        h_vol = format_compact_usd(hero_item.get("quoteVolume"))
        h_pct_str = format_pct(h_pct, 2)
        h_size_cls = " size-md" if len(h_pct_str) >= 8 else ""
        hero_html = f"""
        <section class="card card-hero">
          <div>
            <div class="kicker"><span class="kicker-mark"></span><span>{esc(hero_kicker)}</span></div>
            <div class="hero-asset-row">
              <div class="hero-symbol">{esc(h_asset)}<span class="hero-symbol-sub">/ USDT</span></div>
              <span class="pill {h_tone} dir-pill">{esc(hero_pill_label)}</span>
            </div>
            <div class="hero-value-block">
              <div class="hero-metric num {h_tone}{h_size_cls}">{esc(h_pct_str)}</div>
              <div class="hero-caption">24h Spot Price Change · Binance Spot</div>
              {render_orderflow_pills(hero_item.get("orderflow"))}
            </div>
          </div>
          <div class="hero-stats">
            <div>
              <div class="stat-label">Spot Price</div>
              <div class="stat-val num">{esc(h_price)}</div>
            </div>
            <div>
              <div class="stat-label">24h Spot Volume</div>
              <div class="stat-val num">{esc(h_vol)}</div>
            </div>
          </div>
        </section>
        """
    else:
        hero_html = """
        <section class="card card-hero">
          <div class="empty-state">No spot mover data available</div>
        </section>
        """

    # BTC Anchor card
    if btc:
        btc_pct = float(btc.get("priceChangePercent") or 0.0)
        btc_tone = tone_class(btc_pct)
        macro_data = data.get("macro_onchain") or {}
        etf_flow = data.get("btc_etf_flow") or (
            macro_data.get("btc_etf_flow") if isinstance(macro_data, dict) else None
        )
        futures_pos = data.get("btc_futures_positioning") or (
            macro_data.get("btc_futures_positioning") if isinstance(macro_data, dict) else None
        )
        btc_html = f"""
        <section class="card card-anchor">
          <div class="anchor-top">
            <div class="kicker"><span class="kicker-mark"></span><span>BTC Benchmark Anchor</span></div>
            <span class="pill {btc_tone} num">{esc(format_pct(btc_pct, 2))}</span>
          </div>
          <div class="anchor-main">
            <div class="anchor-price num">{esc(format_price(btc.get("price")))}</div>
            <div class="card-head-meta">BTC / USDT</div>
          </div>
          <div class="anchor-meta num">
            <span>24h Vol <strong>{esc(format_compact_usd(btc.get("quoteVolume")))}</strong></span>
            <span>Perp OI <strong>{esc(format_compact_usd(btc.get("openInterestUsd")))}</strong></span>
          </div>
          {render_macro_strip(macro_data)}
          {render_institutional_strip(etf_flow, futures_pos)}
        </section>
        """
    else:
        btc_html = ""

    # Right table: Top 5 Altcoin Spot Movers (always strictly ranked; highlight featured row if present)
    mover_rows_html = []
    if movers:
        max_abs = max([abs(float(m.get("priceChangePercent") or 0.0)) for m in movers] + [1.0])
        for idx, item in enumerate(movers):
            asset = strip_usdt(item.get("symbol", ""))
            price = format_price(item.get("price"))
            pct = float(item.get("priceChangePercent") or 0.0)
            vol = format_compact_usd(item.get("quoteVolume"))
            tone = tone_class(pct)
            bar_pct = max(6.0, min(100.0, (abs(pct) / max_abs) * 100.0))
            is_highlighted = (
                asset.upper() == hero_base if featured_item is not None else idx == 0
            )
            rank_num = f"{idx + 1:02d}"
            rank_badge = (
                f'<span class="rank-top num">{rank_num}</span>'
                if is_highlighted
                else f'<span class="rank num">{rank_num}</span>'
            )
            top_cls = " is-top" if is_highlighted else ""
            mover_rows_html.append(
                f"""
                <div class="t-row daily-cols{top_cls}">
                  <div>{rank_badge}</div>
                  <div class="asset-cell">
                    <span class="asset-name">{esc(asset)}</span>
                    <span class="asset-price num">{esc(price)}</span>
                  </div>
                  <div class="bar-wrap">
                    <div class="bar-fill {tone}" style="width: {bar_pct:.1f}%;"></div>
                  </div>
                  <div class="vol-cell num right">{esc(vol)}</div>
                  <div class="pct-cell num right {tone}">{esc(format_pct(pct, 2))}</div>
                </div>
                """
            )
        rows_block = "\n".join(mover_rows_html)
    else:
        rows_block = '<div class="empty-state">No altcoin pairs above $10M 24h Spot volume</div>'

    # Major reference strip (ETH, SOL, BNB)
    ref_parts = []
    for m in other_majors:
        sym = strip_usdt(m.get("symbol", ""))
        px = format_price(m.get("price"))
        pct = float(m.get("priceChangePercent") or 0.0)
        t = tone_class(pct)
        ref_parts.append(
            f'<span class="ref-item num"><strong>{esc(sym)}</strong> {esc(px)} '
            f'<span class="{t}">{esc(format_pct(pct, 2))}</span></span>'
        )
    ref_strip_html = (
        f"""
        <div class="ref-strip">
          <span>Majors</span>
          <div class="ref-items">{"".join(ref_parts)}</div>
        </div>
        """
        if ref_parts
        else ""
    )

    extra_css = """
    .daily-cols {
      grid-template-columns: 42px 136px 1fr 94px 104px;
      gap: 12px;
    }
    """

    body_html = f"""
    <div class="grid-main">
      <div class="col-stack">
        {hero_html}
        {btc_html}
      </div>
      <section class="card card-table">
        <div class="card-head">
          <div class="card-head-title">Top Altcoin Spot Movers</div>
          <div class="card-head-meta">24h Vol &gt; $10M · Ranked by |24h %|</div>
        </div>
        <div class="table-cols daily-cols">
          <div>#</div>
          <div>Pair / Spot</div>
          <div>24h Momentum</div>
          <div class="right">24h Vol</div>
          <div class="right">24h %</div>
        </div>
        <div class="table-body">
          {rows_block}
        </div>
        {ref_strip_html}
      </section>
    </div>
    """

    return wrap_html(
        title="Daily Close · 24h Spot Overview",
        subtitle="Top High-Volume Altcoin Spot Movers (>$10M) & BTC Benchmark",
        timestamp_utc=timestamp_utc,
        session_tag="DAILY CLOSE",
        body_html=body_html,
        extra_css=extra_css,
    )


def build_futures_pulse_html(data: dict, featured_symbol: Optional[str] = None) -> str:
    """14:30 Futures Pulse:
    Hero = Featured perpetual pair (when passed & found) or #1 Perp Funding extreme (8h-eq %) + OI & 1h rate
    Bottom-Left = Major Perp OI Snapshot (BTC & ETH)
    Right = Market Perp Funding & OI Overview table with diverging skew bars (highlights featured row if present).
    """
    funding_items = data.get("top_futures_funding", [])[:5]
    majors = data.get("major_pairs", [])[:4]
    timestamp_utc = data.get("timestamp_utc", "")

    btc = find_major(majors, "BTCUSDT")
    eth = find_major(majors, "ETHUSDT")

    feat_base = _normalize_featured_symbol(featured_symbol)
    featured_item = _find_perp_for_featured(data, feat_base) if feat_base else None

    if featured_item is not None:
        top = featured_item
        top_base = str(top.get("asset") or strip_usdt(top.get("symbol", ""))).upper()
        rank_pos = next(
            (
                i + 1
                for i, item in enumerate(funding_items)
                if str(item.get("asset") or strip_usdt(item.get("symbol", ""))).upper() == top_base
            ),
            None,
        )
        if rank_pos == 1:
            hero_kicker = "#1 Market Perp Funding Skew"
        elif rank_pos is not None:
            hero_kicker = f"#{rank_pos} Market Perp Funding Skew"
        else:
            hero_kicker = "Spotlight Perp Funding Skew"
    else:
        top = funding_items[0] if funding_items else None
        top_base = (
            str(top.get("asset") or strip_usdt(top.get("symbol", ""))).upper()
            if top
            else None
        )
        hero_kicker = "#1 Market Perp Funding Skew"

    # Hero: featured or #1 skewed perpetual pair
    if top is not None:
        asset = top.get("asset") or strip_usdt(top.get("symbol", ""))
        rate_8h = float(top.get("fundingRate8hEquivPercent") or 0.0)
        rate_1h = float(top.get("lastFundingRatePercent") or 0.0)
        oi_usd = top.get("openInterestUsd")
        mark_px = top.get("markPrice") if top.get("markPrice") is not None else top.get("price")
        t = tone_class(rate_8h)
        dir_label = (
            "Shorts Pay Longs"
            if rate_8h < 0
            else ("Longs Pay Shorts" if rate_8h > 0 else "Neutral")
        )
        hero_val = format_funding_hero(rate_8h)
        size_cls = " size-md" if len(hero_val) >= 8 else ""
        hero_html = f"""
        <section class="card card-hero">
          <div>
            <div class="kicker"><span class="kicker-mark"></span><span>{esc(hero_kicker)}</span></div>
            <div class="hero-asset-row">
              <div class="hero-symbol">{esc(asset)}<span class="hero-symbol-sub" style="margin-left:1px;">-PERP</span></div>
              <span class="pill {t} dir-pill">{esc(dir_label)}</span>
            </div>
            <div class="hero-value-block">
              <div class="hero-metric num {t}{size_cls}">{esc(hero_val)}</div>
              <div class="hero-caption">8h-Equivalent Market Perp Funding Rate</div>
              {render_orderflow_pills(top.get("orderflow"))}
            </div>
          </div>
          <div class="hero-stats cols-3">
            <div>
              <div class="stat-label">1h Rate</div>
              <div class="stat-val compact num {t}">{esc(format_pct(rate_1h, 3))}</div>
            </div>
            <div>
              <div class="stat-label">Perp OI</div>
              <div class="stat-val compact num">{esc(format_compact_usd(oi_usd))}</div>
            </div>
            <div>
              <div class="stat-label">Mark Price</div>
              <div class="stat-val compact num">{esc(format_price(mark_px))}</div>
            </div>
          </div>
        </section>
        """
    else:
        hero_html = """
        <section class="card card-hero">
          <div class="empty-state">No perpetual funding data available</div>
        </section>
        """

    # Major Perp OI Anchor card (BTC & ETH)
    dual_cols = []
    for label, pair in (("BTC Perp OI", btc), ("ETH Perp OI", eth)):
        if pair:
            f8 = pair.get("fundingRate8hEquivPercent")
            ft = tone_class(f8)
            dual_cols.append(
                f"""
                <div class="dual-col">
                  <span class="dual-asset">{esc(label)}</span>
                  <span class="dual-val num">{esc(format_compact_usd(pair.get("openInterestUsd")))}</span>
                  <span class="dual-sub num {ft}">{esc(format_pct(f8, 3))} <span style="color:var(--muted);font-weight:500;">8h-eq</span></span>
                </div>
                """
            )
    anchor_html = (
        f"""
        <section class="card card-anchor">
          <div class="kicker"><span class="kicker-mark"></span><span>Major Perp OI Context</span></div>
          <div class="dual-grid">
            {"".join(dual_cols)}
          </div>
          {render_macro_strip(data.get("macro_onchain"))}
        </section>
        """
        if dual_cols
        else ""
    )

    # Right table: Top 5 Market Perp Funding & OI (always strictly ranked; highlight featured row if present)
    rows_html = []
    if funding_items:
        max_abs = max(
            [abs(float(i.get("fundingRate8hEquivPercent") or 0.0)) for i in funding_items]
            + [0.05]
        )
        for idx, item in enumerate(funding_items):
            asset = item.get("asset") or strip_usdt(item.get("symbol", ""))
            mark_px = format_price(item.get("markPrice"))
            rate_8h = float(item.get("fundingRate8hEquivPercent") or 0.0)
            rate_1h = float(item.get("lastFundingRatePercent") or 0.0)
            oi_usd = format_compact_usd(item.get("openInterestUsd"))
            t = tone_class(rate_8h)
            # Diverging bar spans up to 50% of track width from center
            half_width = max(3.0, min(49.0, (abs(rate_8h) / max_abs) * 49.0))
            is_highlighted = (
                str(asset).upper() == top_base if featured_item is not None else idx == 0
            )
            rank_num = f"{idx + 1:02d}"
            rank_badge = (
                f'<span class="rank-top num">{rank_num}</span>'
                if is_highlighted
                else f'<span class="rank num">{rank_num}</span>'
            )
            top_cls = " is-top" if is_highlighted else ""
            rows_html.append(
                f"""
                <div class="t-row futures-cols{top_cls}">
                  <div>{rank_badge}</div>
                  <div class="asset-cell">
                    <span class="asset-name">{esc(asset)}</span>
                    <span class="asset-price num">{esc(mark_px)}</span>
                  </div>
                  <div class="div-track">
                    <div class="div-zero"></div>
                    <div class="div-fill {t}" style="width: {half_width:.1f}%;"></div>
                  </div>
                  <div class="right">
                    <div class="pct-cell num {t}">{esc(format_funding_hero(rate_8h))}</div>
                    <div class="asset-price num">{esc(format_pct(rate_1h, 3))}/1h</div>
                  </div>
                  <div class="vol-cell num right">{esc(oi_usd)}</div>
                </div>
                """
            )
        rows_block = "\n".join(rows_html)
    else:
        rows_block = '<div class="empty-state">No perpetual funding data available</div>'

    extra_css = """
    .futures-cols {
      grid-template-columns: 40px 130px 1fr 112px 92px;
      gap: 12px;
    }
    .legend-dot {
      display: inline-block;
      width: 7px;
      height: 7px;
      border-radius: 50%;
      margin-right: 5px;
      vertical-align: middle;
    }
    """

    body_html = f"""
    <div class="grid-main">
      <div class="col-stack">
        {hero_html}
        {anchor_html}
      </div>
      <section class="card card-table">
        <div class="card-head">
          <div class="card-head-title">Market Perp Funding &amp; OI Overview</div>
          <div class="card-head-meta">Top 5 Skewed Pairs · 8h-eq Basis</div>
        </div>
        <div class="table-cols futures-cols">
          <div>#</div>
          <div>Pair / Mark</div>
          <div class="center">Skew (0% Center)</div>
          <div class="right">8h-eq / 1h</div>
          <div class="right">Perp OI</div>
        </div>
        <div class="table-body">
          {rows_block}
        </div>
        <div class="ref-strip">
          <div class="ref-items">
            <span><span class="legend-dot" style="background:var(--down);"></span>Negative: Shorts pay Longs</span>
            <span><span class="legend-dot" style="background:var(--up);"></span>Positive: Longs pay Shorts</span>
          </div>
          <span class="num">8h-eq = 1h × 8</span>
        </div>
      </section>
    </div>
    """

    return wrap_html(
        title="Futures Pulse · Market Perp Funding",
        subtitle="Top Skewed Perpetual Funding Rates (8h-Equivalent) & Perp Open Interest",
        timestamp_utc=timestamp_utc,
        session_tag="FUTURES PULSE",
        body_html=body_html,
        extra_css=extra_css,
    )


def build_us_watchlist_html(data: dict, featured_symbol: Optional[str] = None) -> str:
    """20:30 US Session Watchlist:
    Hero = Featured altcoin (when passed & found in Spot/Perp data) or BTC benchmark + Vol / OI / Funding
    Bottom-Left = Major Liquidity anchors (BTC/ETH/SOL when altcoin featured, else ETH/SOL/BNB)
    Right = High-liquidity Altcoins watchlist ahead of US session (sorted by 24h Spot Vol; highlights featured row).
    """
    majors = data.get("major_pairs", [])[:4]
    movers = data.get("top_spot_movers", [])[:5]
    timestamp_utc = data.get("timestamp_utc", "")

    btc = find_major(majors, "BTCUSDT")
    other_majors = [m for m in majors if m.get("symbol") != "BTCUSDT"][:3]

    # Sort high-liquidity altcoins by 24h Spot Quote Volume descending for Pre-US focus
    alt_watchlist = sorted(
        movers,
        key=lambda x: float(x.get("quoteVolume") or 0.0),
        reverse=True,
    )[:5]

    feat_base = _normalize_featured_symbol(featured_symbol)
    featured_item = (
        _find_spot_or_perp_for_featured(data, feat_base)
        if feat_base and feat_base != "BTC"
        else None
    )

    if featured_item is not None:
        f_asset = str(
            featured_item.get("asset") or strip_usdt(featured_item.get("symbol", ""))
        ).upper()
        f_px = format_price(featured_item.get("price"))
        f_pct_raw = featured_item.get("priceChangePercent")
        f_pct = float(f_pct_raw) if f_pct_raw is not None else 0.0
        f_tone = tone_class(f_pct_raw)
        f_vol = format_compact_usd(featured_item.get("quoteVolume"))
        f_oi = featured_item.get("openInterestUsd")
        f_fund = featured_item.get("fundingRate8hEquivPercent")
        rank_pos = next(
            (
                i + 1
                for i, item in enumerate(alt_watchlist)
                if strip_usdt(item.get("symbol", "")).upper() == f_asset
            ),
            None,
        )
        if rank_pos == 1:
            hero_kicker = "#1 Pre-US Liquidity Focus"
        elif rank_pos is not None:
            hero_kicker = f"#{rank_pos} Pre-US Liquidity Focus"
        else:
            hero_kicker = "Spotlight Pre-US Watchlist"
        size_cls = " size-md" if len(f_px) >= 8 else ""

        stat2_label = "Perp OI" if f_oi is not None else "24h Change"
        stat2_val = (
            format_compact_usd(f_oi)
            if f_oi is not None
            else format_pct(f_pct_raw, 2)
        )
        stat2_cls = "" if f_oi is not None else f" {f_tone}"

        if f_fund is not None:
            stat3_label = "Funding 8h-eq"
            stat3_val = format_pct(f_fund, 3)
            stat3_cls = f" {tone_class(f_fund)}" if abs(float(f_fund)) >= 0.005 else ""
        else:
            stat3_label = "Watchlist Rank"
            stat3_val = f"#{rank_pos:02d}" if rank_pos is not None else "Spot"
            stat3_cls = ""

        pill_html = (
            f'<span class="pill {f_tone} hero-pill num">{esc(format_pct(f_pct, 2))}</span>'
            if f_pct_raw is not None
            else '<span class="pill gold dir-pill">Spotlight</span>'
        )

        hero_html = f"""
        <section class="card card-hero">
          <div>
            <div class="kicker"><span class="kicker-mark"></span><span>{esc(hero_kicker)}</span></div>
            <div class="hero-asset-row">
              <div class="hero-symbol">{esc(f_asset)}<span class="hero-symbol-sub">/ USDT</span></div>
              {pill_html}
            </div>
            <div class="hero-value-block">
              <div class="hero-metric num{size_cls}" style="color:var(--ink);">{esc(f_px)}</div>
              <div class="hero-caption">Binance Spot Price · Pre-US Liquidity Focus</div>
              {render_orderflow_pills(featured_item.get("orderflow"))}
            </div>
          </div>
          <div class="hero-stats cols-3">
            <div>
              <div class="stat-label">24h Spot Vol</div>
              <div class="stat-val compact num">{esc(f_vol)}</div>
            </div>
            <div>
              <div class="stat-label">{esc(stat2_label)}</div>
              <div class="stat-val compact num{stat2_cls}">{esc(stat2_val)}</div>
            </div>
            <div>
              <div class="stat-label">{esc(stat3_label)}</div>
              <div class="stat-val compact num{stat3_cls}">{esc(stat3_val)}</div>
            </div>
          </div>
        </section>
        """
        anchor_majors = [
            m for m in majors if strip_usdt(m.get("symbol", "")).upper() != f_asset
        ][:3]
        highlight_base = f_asset
    elif btc:
        btc_px = format_price(btc.get("price"))
        btc_pct = float(btc.get("priceChangePercent") or 0.0)
        btc_tone = tone_class(btc_pct)
        btc_vol = format_compact_usd(btc.get("quoteVolume"))
        btc_oi = format_compact_usd(btc.get("openInterestUsd"))
        btc_fund = btc.get("fundingRate8hEquivPercent")
        btc_fund_tone = tone_class(btc_fund)
        if btc_fund is not None and abs(float(btc_fund)) < 0.005:
            btc_fund_tone = ""
        size_cls = " size-md" if len(btc_px) >= 8 else ""
        hero_html = f"""
        <section class="card card-hero">
          <div>
            <div class="kicker"><span class="kicker-mark"></span><span>BTC Pre-US Session Benchmark</span></div>
            <div class="hero-asset-row">
              <div class="hero-symbol">BTC<span class="hero-symbol-sub">/ USDT</span></div>
              <span class="pill {btc_tone} hero-pill num">{esc(format_pct(btc_pct, 2))}</span>
            </div>
            <div class="hero-value-block">
              <div class="hero-metric num{size_cls}" style="color:var(--ink);">{esc(btc_px)}</div>
              <div class="hero-caption">Binance Spot Price · 24h Rolling Window</div>
              {render_orderflow_pills(btc.get("orderflow"))}
            </div>
          </div>
          <div class="hero-stats cols-3">
            <div>
              <div class="stat-label">24h Spot Vol</div>
              <div class="stat-val compact num">{esc(btc_vol)}</div>
            </div>
            <div>
              <div class="stat-label">Perp OI</div>
              <div class="stat-val compact num">{esc(btc_oi)}</div>
            </div>
            <div>
              <div class="stat-label">Funding 8h-eq</div>
              <div class="stat-val compact num {btc_fund_tone}">{esc(format_pct(btc_fund, 3))}</div>
            </div>
          </div>
        </section>
        """
        anchor_majors = other_majors
        highlight_base = None
    else:
        hero_html = """
        <section class="card card-hero">
          <div class="empty-state">BTC benchmark data unavailable</div>
        </section>
        """
        anchor_majors = other_majors
        highlight_base = None

    # Bottom-left: Major Liquidity anchors (BTC/ETH/SOL when altcoin featured, else ETH/SOL/BNB)
    major_rows = []
    for m in anchor_majors:
        sym = strip_usdt(m.get("symbol", ""))
        px = format_price(m.get("price"))
        pct = float(m.get("priceChangePercent") or 0.0)
        t = tone_class(pct)
        vol = format_compact_usd(m.get("quoteVolume"))
        oi = format_compact_usd(m.get("openInterestUsd"))
        major_rows.append(
            f"""
            <div class="major-row">
              <span class="major-sym">{esc(sym)}</span>
              <div>
                <div class="major-px num">{esc(px)}</div>
                <div class="major-sub num">OI {esc(oi)}</div>
              </div>
              <div class="major-sub num right">Vol {esc(vol)}</div>
              <div class="right"><span class="pill {t} num" style="font-size:12.5px;padding:4px 8px;">{esc(format_pct(pct, 2))}</span></div>
            </div>
            """
        )

    majors_card_html = (
        f"""
        <section class="card card-anchor" style="padding:14px 24px 12px 24px;">
          <div class="kicker"><span class="kicker-mark"></span><span>Major Liquidity Anchors</span></div>
          <div class="major-list">
            {"".join(major_rows)}
          </div>
          {render_macro_strip(data.get("macro_onchain"))}
        </section>
        """
        if major_rows
        else ""
    )

    # Right table: High-Liquidity Altcoins Watchlist (always ranked by 24h Vol; highlight featured row if present)
    watch_rows = []
    if alt_watchlist:
        max_vol = max([float(a.get("quoteVolume") or 0.0) for a in alt_watchlist] + [1.0])
        for idx, item in enumerate(alt_watchlist):
            asset = strip_usdt(item.get("symbol", ""))
            px = format_price(item.get("price"))
            pct = float(item.get("priceChangePercent") or 0.0)
            vol_num = float(item.get("quoteVolume") or 0.0)
            vol_str = format_compact_usd(vol_num)
            t = tone_class(pct)
            bar_pct = max(10.0, min(100.0, (vol_num / max_vol) * 100.0))
            is_highlighted = (
                asset.upper() == highlight_base if highlight_base is not None else idx == 0
            )
            rank_num = f"{idx + 1:02d}"
            rank_badge = (
                f'<span class="rank-top num">{rank_num}</span>'
                if is_highlighted
                else f'<span class="rank num">{rank_num}</span>'
            )
            top_cls = " is-top" if is_highlighted else ""
            bar_cls = "gold" if is_highlighted else "ink"
            watch_rows.append(
                f"""
                <div class="t-row us-cols{top_cls}">
                  <div>{rank_badge}</div>
                  <div class="asset-cell">
                    <span class="asset-name">{esc(asset)}</span>
                    <span class="asset-price num">{esc(px)}</span>
                  </div>
                  <div class="bar-wrap">
                    <div class="bar-fill {bar_cls}" style="width: {bar_pct:.1f}%;"></div>
                  </div>
                  <div class="vol-cell num right">{esc(vol_str)}</div>
                  <div class="right"><span class="pill {t} num">{esc(format_pct(pct, 2))}</span></div>
                </div>
                """
            )
        watch_block = "\n".join(watch_rows)
        total_alt_vol = sum(float(a.get("quoteVolume") or 0.0) for a in alt_watchlist)
        alt_footer = (
            f'<div class="ref-strip">'
            f'<span>Filter: Active Altcoin Spot Pairs &gt; $10M 24h Vol</span>'
            f'<span class="num">Combined Vol <strong style="color:var(--ink);">{esc(format_compact_usd(total_alt_vol))}</strong></span>'
            f'</div>'
        )
    else:
        watch_block = '<div class="empty-state">No high-liquidity altcoins above $10M 24h Spot volume</div>'
        alt_footer = ""

    extra_css = """
    .us-cols {
      grid-template-columns: 40px 132px 1fr 86px 104px;
      gap: 12px;
    }
    """

    body_html = f"""
    <div class="grid-main wide-left">
      <div class="col-stack">
        {hero_html}
        {majors_card_html}
      </div>
      <section class="card card-table">
        <div class="card-head">
          <div class="card-head-title">High-Liquidity Altcoin Watchlist</div>
          <div class="card-head-meta">Pre-US Open · Ranked by 24h Spot Vol</div>
        </div>
        <div class="table-cols us-cols">
          <div>#</div>
          <div>Pair / Spot</div>
          <div>Relative Liquidity</div>
          <div class="right">24h Vol</div>
          <div class="right">24h %</div>
        </div>
        <div class="table-body">
          {watch_block}
        </div>
        {alt_footer}
      </section>
    </div>
    """

    return wrap_html(
        title="US Session Watchlist · Liquidity Focus",
        subtitle="BTC Benchmark, Major Anchors & High-Liquidity Altcoins Ahead of US Open",
        timestamp_utc=timestamp_utc,
        session_tag="US WATCHLIST",
        body_html=body_html,
        extra_css=extra_css,
    )


def render_charts(charts: list[tuple[str, str, str]]) -> None:
    """Render a list of (name, output_path, html_content) at 2x Retina via Playwright."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            context = browser.new_context(
                viewport={"width": VIEWPORT_WIDTH, "height": VIEWPORT_HEIGHT},
                device_scale_factor=DEVICE_SCALE_FACTOR,
                offline=True,
                service_workers="block",
                reduced_motion="reduce",
            )
            page = context.new_page()
            for name, out_path, html_doc in charts:
                page.set_content(html_doc, wait_until="load")
                page.evaluate("() => document.fonts ? document.fonts.ready : Promise.resolve()")
                png_bytes = page.screenshot(
                    type="png",
                    clip={
                        "x": 0,
                        "y": 0,
                        "width": VIEWPORT_WIDTH,
                        "height": VIEWPORT_HEIGHT,
                    },
                    animations="disabled",
                )
                width, height = struct.unpack(">II", png_bytes[16:24])
                if (width, height) != EXPECTED_PIXELS:
                    raise RuntimeError(
                        f"Unexpected PNG dimensions for {name}: got {width}x{height}, "
                        f"expected {EXPECTED_PIXELS[0]}x{EXPECTED_PIXELS[1]}"
                    )
                with open(out_path, "wb") as fh:
                    fh.write(png_bytes)
                print(
                    f"[SUCCESS] Generated {name}: {out_path} "
                    f"({width}x{height}px, {len(png_bytes):,} bytes)"
                )
        finally:
            browser.close()


SLOT_HTML_BUILDERS = {
    "daily_close": build_daily_close_html,
    "futures_pulse": build_futures_pulse_html,
    "us_watchlist": build_us_watchlist_html,
}


def build_slot_html(
    slot: str,
    data: dict,
    featured_symbol: Optional[str] = None,
) -> str:
    """Build Minimal Swiss Card HTML for one fixed slot with optional featured_symbol hero sync."""
    builder = SLOT_HTML_BUILDERS.get(slot)
    if builder is None:
        raise ValueError(f"Unsupported chart slot: {slot}")
    return builder(data, featured_symbol=featured_symbol)


def render_slot_chart(
    slot: str,
    data: dict,
    out_path: str,
    featured_symbol: Optional[str] = None,
) -> str:
    """Render a single fixed-slot PNG atomically with optional featured_symbol hero sync."""
    html_doc = build_slot_html(slot, data, featured_symbol=featured_symbol)
    out_abs = os.path.abspath(out_path)
    out_dir = os.path.dirname(out_abs)
    os.makedirs(out_dir, exist_ok=True)
    tmp_path = os.path.join(out_dir, f".tmp_{slot}_{os.getpid()}.png")
    try:
        render_charts([(slot, tmp_path, html_doc)])
        os.replace(tmp_path, out_abs)
        return out_path
    finally:
        if os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def main() -> None:
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    data_dir = os.path.join(repo_root, "data")
    input_path = os.path.join(data_dir, "latest_market_data.json")

    if not os.path.isfile(input_path):
        print(f"[ERROR] Market data snapshot not found: {input_path}", file=sys.stderr)
        sys.exit(1)

    try:
        with open(input_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"[ERROR] Failed to read {input_path}: {exc}", file=sys.stderr)
        sys.exit(1)

    os.makedirs(data_dir, exist_ok=True)

    charts = [
        (
            "daily_close",
            os.path.join(data_dir, "chart_daily_close.png"),
            build_daily_close_html(data),
        ),
        (
            "futures_pulse",
            os.path.join(data_dir, "chart_futures_pulse.png"),
            build_futures_pulse_html(data),
        ),
        (
            "us_watchlist",
            os.path.join(data_dir, "chart_us_watchlist.png"),
            build_us_watchlist_html(data),
        ),
    ]

    render_charts(charts)


if __name__ == "__main__":
    main()
