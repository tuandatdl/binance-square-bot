#!/usr/bin/env python3
"""Generate three 1200x675 (16:9) Binance Dark Mode market snapshot charts from
data/latest_market_data.json:
  - data/chart_daily_close.png
  - data/chart_futures_pulse.png
  - data/chart_us_watchlist.png

Uses matplotlib (Agg backend). Never displays competitor exchange names.
"""

import datetime
import json
import os
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, Rectangle

# Binance Dark Mode Palette
BG_COLOR = "#0B0E11"
CARD_COLOR = "#1E2329"
INNER_CARD_COLOR = "#161A1E"
BORDER_COLOR = "#2B3139"
TEXT_PRIMARY = "#EAECEF"
TEXT_SECONDARY = "#848E9C"
ACCENT_GOLD = "#F0B90B"
GREEN = "#0ECB81"
GREEN_BG = "#102E24"
RED = "#F6465D"
RED_BG = "#35161D"
NEUTRAL_BG = "#252B33"

FIG_WIDTH = 12.0
FIG_HEIGHT = 6.75
FIG_DPI = 100  # 1200 x 675 px exact

WATERMARK_TEXT = "Market Data Snapshot | NFA"

plt.rcParams["font.family"] = "sans-serif"
plt.rcParams["font.sans-serif"] = [
    "DejaVu Sans",
    "Liberation Sans",
    "Arial",
    "Helvetica",
    "sans-serif",
]
plt.rcParams["axes.unicode_minus"] = False
plt.rcParams["text.parse_math"] = False


def strip_usdt(symbol: str) -> str:
    """Return base asset name from a USDT pair or -PERP symbol."""
    if symbol.endswith("USDT"):
        return symbol[:-4]
    if symbol.endswith("-PERP"):
        return symbol[:-5]
    return symbol


def format_price(price) -> str:
    """Format price concisely the way active traders read it."""
    if price is None:
        return "N/A"
    p = float(price)
    if p >= 1000:
        return f"${p:,.0f}"
    if p >= 100:
        return f"${p:,.1f}"
    if p >= 1:
        return f"${p:,.2f}"
    if p >= 0.01:
        return f"${p:.4f}"
    return f"${p:.5f}"


def format_compact_usd(value) -> str:
    """Format large USD figures as $2.52B, $505M, $6.11M, or $151K."""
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


def format_pct(value, decimals: int = 2) -> str:
    """Format percentage with explicit + or - sign."""
    if value is None:
        return "N/A"
    v = float(value)
    sign = "+" if v > 0 else ""
    return f"{sign}{v:.{decimals}f}%"


def format_utc_label(timestamp_utc: str) -> str:
    """Format ISO timestamp_utc as 'YYYY-MM-DD HH:MM UTC'."""
    if not timestamp_utc:
        return "UTC N/A"
    try:
        dt = datetime.datetime.fromisoformat(timestamp_utc.replace("Z", "+00:00"))
        return dt.strftime("%Y-%m-%d %H:%M UTC")
    except ValueError:
        return timestamp_utc


def pct_colors(value):
    """Return (fg_color, bg_color) based on sign of value."""
    if value is None or float(value) == 0:
        return TEXT_SECONDARY, NEUTRAL_BG
    if float(value) > 0:
        return GREEN, GREEN_BG
    return RED, RED_BG


def draw_rounded_box(
    ax,
    x: float,
    y: float,
    w: float,
    h: float,
    facecolor: str,
    edgecolor: str = BORDER_COLOR,
    linewidth: float = 1.0,
    rounding: float = 0.015,
    zorder: int = 2,
):
    """Draw a rounded rectangle in normalized [0, 1] canvas coordinates."""
    patch = FancyBboxPatch(
        (x, y),
        w,
        h,
        boxstyle=f"round,pad=0,rounding_size={rounding}",
        facecolor=facecolor,
        edgecolor=edgecolor,
        linewidth=linewidth,
        zorder=zorder,
    )
    ax.add_patch(patch)
    return patch


def create_base_canvas(title: str, subtitle: str, timestamp_utc: str, footer_left: str):
    """Create a 1200x675 dark-mode figure with standardized header and footer."""
    fig = plt.figure(figsize=(FIG_WIDTH, FIG_HEIGHT), dpi=FIG_DPI, facecolor=BG_COLOR)
    ax = fig.add_axes([0.0, 0.0, 1.0, 1.0], facecolor=BG_COLOR)
    ax.set_xlim(0.0, 1.0)
    ax.set_ylim(0.0, 1.0)
    ax.axis("off")

    # Top thin accent bar
    ax.add_patch(Rectangle((0.0, 0.992), 1.0, 0.008, facecolor=ACCENT_GOLD, edgecolor="none", zorder=5))

    # Left vertical gold pill beside title
    draw_rounded_box(ax, 0.036, 0.875, 0.006, 0.075, facecolor=ACCENT_GOLD, edgecolor="none", rounding=0.003, zorder=5)

    # Title & subtitle
    ax.text(
        0.052,
        0.935,
        title,
        color=TEXT_PRIMARY,
        fontsize=21,
        fontweight="bold",
        va="center",
        ha="left",
        zorder=5,
    )
    ax.text(
        0.052,
        0.888,
        subtitle,
        color=TEXT_SECONDARY,
        fontsize=11.5,
        va="center",
        ha="left",
        zorder=5,
    )

    # UTC Timestamp pill (top right)
    utc_text = format_utc_label(timestamp_utc)
    draw_rounded_box(ax, 0.775, 0.892, 0.189, 0.050, facecolor=CARD_COLOR, edgecolor=BORDER_COLOR, linewidth=1.0, rounding=0.012, zorder=4)
    ax.scatter([0.793], [0.917], s=28, color=ACCENT_GOLD, zorder=6)
    ax.text(
        0.806,
        0.917,
        utc_text,
        color=TEXT_PRIMARY,
        fontsize=10.5,
        fontweight="bold",
        va="center",
        ha="left",
        zorder=6,
    )

    # Header divider line
    ax.plot([0.036, 0.964], [0.852, 0.852], color=BORDER_COLOR, linewidth=1.0, zorder=3)

    # Footer divider & text
    ax.plot([0.036, 0.964], [0.075, 0.075], color=BORDER_COLOR, linewidth=0.8, zorder=3)
    ax.text(
        0.036,
        0.040,
        footer_left,
        color=TEXT_SECONDARY,
        fontsize=9.5,
        va="center",
        ha="left",
        zorder=5,
    )
    ax.text(
        0.964,
        0.040,
        WATERMARK_TEXT,
        color=TEXT_SECONDARY,
        fontsize=9.5,
        fontweight="bold",
        va="center",
        ha="right",
        zorder=5,
    )

    return fig, ax


def save_figure(fig, output_path: str) -> None:
    """Save figure at exact 1200x675 px resolution and close."""
    fig.savefig(output_path, dpi=FIG_DPI, facecolor=BG_COLOR)
    plt.close(fig)


def generate_daily_close_chart(data: dict, output_path: str) -> None:
    """Generate data/chart_daily_close.png:
    Left card: 4 Major Pairs 24h % Change horizontal bar chart + Spot Volume.
    Right card: Top Spot Movers (>$50M 24h Spot Vol).
    """
    majors = data.get("major_pairs", [])[:4]
    movers = data.get("top_spot_movers", [])[:5]
    timestamp_utc = data.get("timestamp_utc", "")

    fig, ax = create_base_canvas(
        title="Daily Close — 24h Spot Overview",
        subtitle="Major Pairs 24h % Change & Spot Volume + Top High-Volume Spot Movers",
        timestamp_utc=timestamp_utc,
        footer_left="Source: Binance Spot 24h Ticker",
    )

    # Left Card: Major Pairs
    left_x, left_y, left_w, left_h = 0.036, 0.105, 0.565, 0.718
    draw_rounded_box(ax, left_x, left_y, left_w, left_h, facecolor=CARD_COLOR, edgecolor=BORDER_COLOR, linewidth=1.2, rounding=0.018, zorder=2)
    ax.text(
        left_x + 0.022,
        left_y + left_h - 0.042,
        "MAJOR PAIRS — 24H % & SPOT VOLUME",
        color=ACCENT_GOLD,
        fontsize=11,
        fontweight="bold",
        va="center",
        ha="left",
        zorder=4,
    )
    ax.plot([left_x + 0.020, left_x + left_w - 0.020], [left_y + left_h - 0.075, left_y + left_h - 0.075], color=BORDER_COLOR, linewidth=0.9, zorder=3)

    if majors:
        max_abs_pct = max([abs(float(m.get("priceChangePercent") or 0.0)) for m in majors] + [1.0])
        # Add headroom so bar stays cleanly inside track
        scale_max = max_abs_pct * 1.25

        row_top = left_y + left_h - 0.110
        row_step = 0.145
        bar_area_x = left_x + 0.165
        bar_area_w = 0.255
        zero_x = bar_area_x + bar_area_w * 0.5

        # Subtle vertical zero reference line spanning rows
        ax.plot(
            [zero_x, zero_x],
            [row_top - (len(majors) - 1) * row_step - 0.055, row_top + 0.030],
            color="#3B424D",
            linewidth=1.1,
            linestyle="--",
            zorder=3,
        )
        ax.text(
            zero_x,
            row_top + 0.044,
            "0%",
            color=TEXT_SECONDARY,
            fontsize=8.5,
            va="center",
            ha="center",
            zorder=4,
        )

        for idx, item in enumerate(majors):
            cy = row_top - idx * row_step - 0.025
            asset = strip_usdt(item.get("symbol", ""))
            price = item.get("price")
            pct = float(item.get("priceChangePercent") or 0.0)
            vol = item.get("quoteVolume")
            fg, bg = pct_colors(pct)

            # Row inner card background
            draw_rounded_box(
                ax,
                left_x + 0.018,
                cy - 0.056,
                left_w - 0.036,
                0.112,
                facecolor=INNER_CARD_COLOR,
                edgecolor="#242930",
                linewidth=0.8,
                rounding=0.012,
                zorder=2,
            )

            # Asset & Price (left)
            ax.text(
                left_x + 0.036,
                cy + 0.018,
                asset,
                color=TEXT_PRIMARY,
                fontsize=15.5,
                fontweight="bold",
                va="center",
                ha="left",
                zorder=5,
            )
            ax.text(
                left_x + 0.036,
                cy - 0.022,
                format_price(price),
                color=TEXT_SECONDARY,
                fontsize=11,
                va="center",
                ha="left",
                zorder=5,
            )

            # Bar track
            track_h = 0.032
            draw_rounded_box(
                ax,
                bar_area_x,
                cy - track_h / 2,
                bar_area_w,
                track_h,
                facecolor="#121519",
                edgecolor="none",
                rounding=0.008,
                zorder=3,
            )

            # Diverging bar from zero_x
            half_w = (bar_area_w * 0.46) * (abs(pct) / scale_max)
            half_w = max(half_w, 0.006) if pct != 0 else 0.003
            bx = zero_x if pct >= 0 else zero_x - half_w
            draw_rounded_box(
                ax,
                bx,
                cy - track_h / 2,
                half_w,
                track_h,
                facecolor=fg,
                edgecolor="none",
                rounding=0.006,
                zorder=4,
            )

            # Right side: % pill + Spot Volume
            ax.text(
                left_x + left_w - 0.032,
                cy + 0.018,
                format_pct(pct, 2),
                color=fg,
                fontsize=13.5,
                fontweight="bold",
                va="center",
                ha="right",
                zorder=5,
            )
            ax.text(
                left_x + left_w - 0.032,
                cy - 0.022,
                f"Vol {format_compact_usd(vol)}",
                color=TEXT_SECONDARY,
                fontsize=10.5,
                va="center",
                ha="right",
                zorder=5,
            )

    # Right Card: Top Spot Movers
    right_x, right_y, right_w, right_h = 0.621, 0.105, 0.343, 0.718
    draw_rounded_box(ax, right_x, right_y, right_w, right_h, facecolor=CARD_COLOR, edgecolor=BORDER_COLOR, linewidth=1.2, rounding=0.018, zorder=2)
    ax.text(
        right_x + 0.022,
        right_y + right_h - 0.042,
        "TOP SPOT MOVERS (>$10M ALTCOIN VOL)",
        color=ACCENT_GOLD,
        fontsize=10.2,
        fontweight="bold",
        va="center",
        ha="left",
        zorder=4,
    )
    ax.plot([right_x + 0.020, right_x + right_w - 0.020], [right_y + right_h - 0.075, right_y + right_h - 0.075], color=BORDER_COLOR, linewidth=0.9, zorder=3)

    if movers:
        mover_top = right_y + right_h - 0.135
        mover_step = 0.114
        for idx, item in enumerate(movers):
            cy = mover_top - idx * mover_step
            asset = strip_usdt(item.get("symbol", ""))
            price = item.get("price")
            pct = float(item.get("priceChangePercent") or 0.0)
            vol = item.get("quoteVolume")
            fg, bg = pct_colors(pct)

            draw_rounded_box(
                ax,
                right_x + 0.018,
                cy - 0.044,
                right_w - 0.036,
                0.088,
                facecolor=INNER_CARD_COLOR,
                edgecolor="#242930",
                linewidth=0.8,
                rounding=0.012,
                zorder=2,
            )

            # Rank pill
            draw_rounded_box(
                ax,
                right_x + 0.030,
                cy - 0.019,
                0.034,
                0.038,
                facecolor="#2A2413",
                edgecolor=ACCENT_GOLD,
                linewidth=0.8,
                rounding=0.008,
                zorder=4,
            )
            ax.text(
                right_x + 0.047,
                cy,
                f"#{idx + 1}",
                color=ACCENT_GOLD,
                fontsize=9.5,
                fontweight="bold",
                va="center",
                ha="center",
                zorder=5,
            )

            # Asset + price/vol
            ax.text(
                right_x + 0.078,
                cy + 0.015,
                asset,
                color=TEXT_PRIMARY,
                fontsize=13.5,
                fontweight="bold",
                va="center",
                ha="left",
                zorder=5,
            )
            ax.text(
                right_x + 0.078,
                cy - 0.019,
                f"{format_price(price)}  |  Vol {format_compact_usd(vol)}",
                color=TEXT_SECONDARY,
                fontsize=9.2,
                va="center",
                ha="left",
                zorder=5,
            )

            # % Badge on right
            pill_w = 0.084
            draw_rounded_box(
                ax,
                right_x + right_w - 0.028 - pill_w,
                cy - 0.021,
                pill_w,
                0.042,
                facecolor=bg,
                edgecolor="none",
                rounding=0.009,
                zorder=4,
            )
            ax.text(
                right_x + right_w - 0.028 - pill_w / 2,
                cy,
                format_pct(pct, 2),
                color=fg,
                fontsize=10.5,
                fontweight="bold",
                va="center",
                ha="center",
                zorder=5,
            )

        if len(movers) < 5:
            ax.text(
                right_x + right_w / 2,
                right_y + 0.042,
                f"Showing {len(movers)} altcoin USDT pairs above $10M 24h Spot vol",
                color=TEXT_SECONDARY,
                fontsize=9,
                style="italic",
                va="center",
                ha="center",
                zorder=4,
            )
    else:
        ax.text(
            right_x + right_w / 2,
            right_y + right_h / 2,
            "No altcoin spot pairs > $10M 24h volume",
            color=TEXT_SECONDARY,
            fontsize=11,
            va="center",
            ha="center",
            zorder=4,
        )

    save_figure(fig, output_path)


def generate_futures_pulse_chart(data: dict, output_path: str) -> None:
    """Generate data/chart_futures_pulse.png:
    Symmetrical horizontal bar chart (green positive / red negative) displaying Top 5
    Market Perp Funding (8h-eq %) extremes with Perp OI labels.
    """
    funding_items = data.get("top_futures_funding", [])[:5]
    timestamp_utc = data.get("timestamp_utc", "")

    fig, ax = create_base_canvas(
        title="Futures Pulse — Market Perp Funding Extremes",
        subtitle="Top 5 Skewed Perpetual Pairs (8h-Equivalent Funding %) & Perp Open Interest",
        timestamp_utc=timestamp_utc,
        footer_left="Source: Market Perp Derivatives (8h-equivalent basis scaled from 1h rate)",
    )

    # Main full-width card
    card_x, card_y, card_w, card_h = 0.036, 0.105, 0.928, 0.718
    draw_rounded_box(ax, card_x, card_y, card_w, card_h, facecolor=CARD_COLOR, edgecolor=BORDER_COLOR, linewidth=1.2, rounding=0.018, zorder=2)

    # Column headers inside card
    header_y = card_y + card_h - 0.042
    ax.text(card_x + 0.025, header_y, "PAIR / MARK", color=ACCENT_GOLD, fontsize=10.5, fontweight="bold", va="center", ha="left", zorder=4)
    ax.text(card_x + 0.455, header_y, "MARKET PERP FUNDING (8H-EQ %)", color=ACCENT_GOLD, fontsize=10.5, fontweight="bold", va="center", ha="center", zorder=4)
    ax.text(card_x + card_w - 0.025, header_y, "PERP OI / 1H RATE", color=ACCENT_GOLD, fontsize=10.5, fontweight="bold", va="center", ha="right", zorder=4)

    ax.plot([card_x + 0.020, card_x + card_w - 0.020], [card_y + card_h - 0.072, card_y + card_h - 0.072], color=BORDER_COLOR, linewidth=0.9, zorder=3)

    # Legend pills on top bar region
    bar_x0 = card_x + 0.215
    bar_w = 0.480
    zero_x = bar_x0 + bar_w * 0.50

    if funding_items:
        vals = [float(item.get("fundingRate8hEquivPercent") or 0.0) for item in funding_items]
        max_abs = max([abs(v) for v in vals] + [0.05])
        scale_max = max_abs * 1.50  # Extra room for crisp bar value labels

        # Symmetrical zero line & scale ticks
        top_grid_y = card_y + card_h - 0.098
        bot_grid_y = card_y + 0.058

        ax.plot([zero_x, zero_x], [bot_grid_y, top_grid_y], color="#474D57", linewidth=1.4, zorder=4)
        for frac, lbl in [
            (-0.46, f"-{scale_max:.2f}%"),
            (0.0, "0.00%"),
            (0.46, f"+{scale_max:.2f}%"),
        ]:
            tx = zero_x + bar_w * frac
            if frac != 0.0:
                ax.plot([tx, tx], [bot_grid_y, top_grid_y], color="#262C34", linewidth=0.8, linestyle=":", zorder=2)
            ax.text(
                tx,
                bot_grid_y - 0.024,
                lbl,
                color=TEXT_SECONDARY,
                fontsize=9,
                va="center",
                ha="center",
                zorder=4,
            )

        # Side direction tags
        ax.text(bar_x0 + 0.008, top_grid_y + 0.005, "<  Shorts Pay Longs (Negative)", color=RED, fontsize=8.8, fontweight="bold", va="center", ha="left", zorder=4)
        ax.text(bar_x0 + bar_w - 0.008, top_grid_y + 0.005, "Longs Pay Shorts (Positive)  >", color=GREEN, fontsize=8.8, fontweight="bold", va="center", ha="right", zorder=4)

        row_top = card_y + card_h - 0.155
        row_step = 0.112
        for idx, item in enumerate(funding_items):
            cy = row_top - idx * row_step
            asset = item.get("asset") or strip_usdt(item.get("symbol", ""))
            mark_px = item.get("markPrice")
            rate_8h = float(item.get("fundingRate8hEquivPercent") or 0.0)
            rate_1h = float(item.get("lastFundingRatePercent") or 0.0)
            oi_usd = item.get("openInterestUsd")
            fg, bg = pct_colors(rate_8h)

            # Row background band
            draw_rounded_box(
                ax,
                card_x + 0.018,
                cy - 0.044,
                card_w - 0.036,
                0.088,
                facecolor=INNER_CARD_COLOR,
                edgecolor="#242930",
                linewidth=0.8,
                rounding=0.012,
                zorder=2,
            )

            # Rank pill + Asset + Mark Price
            draw_rounded_box(
                ax,
                card_x + 0.030,
                cy - 0.018,
                0.032,
                0.036,
                facecolor="#2A2413",
                edgecolor=ACCENT_GOLD,
                linewidth=0.8,
                rounding=0.008,
                zorder=4,
            )
            ax.text(
                card_x + 0.046,
                cy,
                f"#{idx + 1}",
                color=ACCENT_GOLD,
                fontsize=9.5,
                fontweight="bold",
                va="center",
                ha="center",
                zorder=5,
            )
            ax.text(
                card_x + 0.075,
                cy + 0.015,
                asset,
                color=TEXT_PRIMARY,
                fontsize=14,
                fontweight="bold",
                va="center",
                ha="left",
                zorder=5,
            )
            ax.text(
                card_x + 0.075,
                cy - 0.019,
                f"Mark {format_price(mark_px)}",
                color=TEXT_SECONDARY,
                fontsize=9.5,
                va="center",
                ha="left",
                zorder=5,
            )

            # Bar track
            track_h = 0.036
            draw_rounded_box(
                ax,
                bar_x0,
                cy - track_h / 2,
                bar_w,
                track_h,
                facecolor="#121519",
                edgecolor="none",
                rounding=0.007,
                zorder=3,
            )

            # Symmetrical bar extending left (negative) or right (positive) from zero_x
            bar_len = (bar_w * 0.45) * (abs(rate_8h) / scale_max)
            bar_len = max(bar_len, 0.008) if rate_8h != 0 else 0.003
            bx = zero_x if rate_8h >= 0 else zero_x - bar_len
            draw_rounded_box(
                ax,
                bx,
                cy - track_h / 2,
                bar_len,
                track_h,
                facecolor=fg,
                edgecolor="none",
                rounding=0.006,
                zorder=5,
            )

            # Funding value label placed cleanly next to bar end (or opposite side if very wide)
            rate_label = format_pct(rate_8h, 2)
            if rate_8h < 0:
                if bx - 0.010 > bar_x0 + 0.075:
                    ax.text(bx - 0.010, cy, rate_label, color=fg, fontsize=10.5, fontweight="bold", va="center", ha="right", zorder=6)
                else:
                    ax.text(zero_x + 0.012, cy, rate_label, color=fg, fontsize=10.5, fontweight="bold", va="center", ha="left", zorder=6)
            else:
                if bx + bar_len + 0.010 < bar_x0 + bar_w - 0.075:
                    ax.text(bx + bar_len + 0.010, cy, rate_label, color=fg, fontsize=10.5, fontweight="bold", va="center", ha="left", zorder=6)
                else:
                    ax.text(zero_x - 0.012, cy, rate_label, color=fg, fontsize=10.5, fontweight="bold", va="center", ha="right", zorder=6)

            # Right zone: Perp OI & 1h Funding Rate
            ax.text(
                card_x + card_w - 0.032,
                cy + 0.016,
                f"Perp OI: {format_compact_usd(oi_usd)}",
                color=TEXT_PRIMARY,
                fontsize=11.5,
                fontweight="bold",
                va="center",
                ha="right",
                zorder=5,
            )
            ax.text(
                card_x + card_w - 0.032,
                cy - 0.019,
                f"1h: {format_pct(rate_1h, 3)}/1h",
                color=TEXT_SECONDARY,
                fontsize=9.8,
                va="center",
                ha="right",
                zorder=5,
            )
    else:
        ax.text(
            0.5,
            0.46,
            "No perpetual funding data available",
            color=TEXT_SECONDARY,
            fontsize=13,
            va="center",
            ha="center",
            zorder=4,
        )

    save_figure(fig, output_path)


def generate_us_watchlist_chart(data: dict, output_path: str) -> None:
    """Generate data/chart_us_watchlist.png:
    2x2 grid of Dark Mode overview cards for the 4 major pairs (BTC, ETH, SOL, BNB)
    showing rounded price, 24h % change, 24h Spot Volume, and Perp OI.
    """
    majors = data.get("major_pairs", [])[:4]
    timestamp_utc = data.get("timestamp_utc", "")

    fig, ax = create_base_canvas(
        title="Pre-US Session Watchlist — Major Pairs",
        subtitle="Spot Price, 24h Change, Spot Volume & Market Perp Open Interest",
        timestamp_utc=timestamp_utc,
        footer_left="Source: Binance Spot & Market Perp Derivatives",
    )

    # 2x2 grid layout
    margin_x = 0.036
    gap_x = 0.024
    gap_y = 0.030
    card_w = (1.0 - 2 * margin_x - gap_x) / 2.0  # 0.452
    top_area = 0.822
    bot_area = 0.105
    card_h = (top_area - bot_area - gap_y) / 2.0  # 0.3435

    positions = [
        (margin_x, bot_area + card_h + gap_y),  # Top-left: BTC
        (margin_x + card_w + gap_x, bot_area + card_h + gap_y),  # Top-right: ETH
        (margin_x, bot_area),  # Bottom-left: SOL
        (margin_x + card_w + gap_x, bot_area),  # Bottom-right: BNB
    ]

    for idx, item in enumerate(majors):
        if idx >= 4:
            break
        cx, cy = positions[idx]
        asset = strip_usdt(item.get("symbol", ""))
        price = item.get("price")
        pct = float(item.get("priceChangePercent") or 0.0)
        spot_vol = item.get("quoteVolume")
        perp_oi = item.get("openInterestUsd")
        fund_8h = item.get("fundingRate8hEquivPercent")
        fg, bg = pct_colors(pct)

        # Card shell
        draw_rounded_box(
            ax,
            cx,
            cy,
            card_w,
            card_h,
            facecolor=CARD_COLOR,
            edgecolor=BORDER_COLOR,
            linewidth=1.2,
            rounding=0.018,
            zorder=2,
        )

        # Subtle directional accent bar on top-left edge
        draw_rounded_box(
            ax,
            cx + 0.018,
            cy + card_h - 0.072,
            0.005,
            0.044,
            facecolor=ACCENT_GOLD,
            edgecolor="none",
            rounding=0.002,
            zorder=4,
        )

        # Pair title
        ax.text(
            cx + 0.033,
            cy + card_h - 0.050,
            f"{asset}",
            color=TEXT_PRIMARY,
            fontsize=19,
            fontweight="bold",
            va="center",
            ha="left",
            zorder=5,
        )
        ax.text(
            cx + 0.033 + (0.0155 * len(asset) + 0.012),
            cy + card_h - 0.052,
            "/ USDT",
            color=TEXT_SECONDARY,
            fontsize=11.5,
            va="center",
            ha="left",
            zorder=5,
        )

        # 24h % Change Pill (top right of card)
        pill_w = 0.105
        pill_h = 0.048
        draw_rounded_box(
            ax,
            cx + card_w - 0.022 - pill_w,
            cy + card_h - 0.074,
            pill_w,
            pill_h,
            facecolor=bg,
            edgecolor="none",
            rounding=0.010,
            zorder=4,
        )
        ax.text(
            cx + card_w - 0.022 - pill_w / 2,
            cy + card_h - 0.050,
            format_pct(pct, 2),
            color=fg,
            fontsize=13,
            fontweight="bold",
            va="center",
            ha="center",
            zorder=5,
        )

        # Large Rounded Spot Price
        ax.text(
            cx + 0.024,
            cy + card_h - 0.155,
            format_price(price),
            color=TEXT_PRIMARY,
            fontsize=31,
            fontweight="bold",
            va="center",
            ha="left",
            zorder=5,
        )

        # Inner stats strip (bottom half of card)
        stats_y = cy + 0.024
        stats_h = 0.112
        draw_rounded_box(
            ax,
            cx + 0.018,
            stats_y,
            card_w - 0.036,
            stats_h,
            facecolor=INNER_CARD_COLOR,
            edgecolor="#242930",
            linewidth=0.8,
            rounding=0.012,
            zorder=3,
        )

        # 3 clean stat columns inside the strip
        col_xs = [cx + 0.034, cx + 0.180, cx + 0.315]
        # Dividers between stat columns
        ax.plot([cx + 0.162, cx + 0.162], [stats_y + 0.020, stats_y + stats_h - 0.020], color=BORDER_COLOR, linewidth=0.8, zorder=4)
        ax.plot([cx + 0.298, cx + 0.298], [stats_y + 0.020, stats_y + stats_h - 0.020], color=BORDER_COLOR, linewidth=0.8, zorder=4)

        # Col 1: 24h Spot Vol
        ax.text(col_xs[0], stats_y + 0.078, "24H SPOT VOL", color=TEXT_SECONDARY, fontsize=8.5, fontweight="bold", va="center", ha="left", zorder=5)
        ax.text(col_xs[0], stats_y + 0.036, format_compact_usd(spot_vol), color=TEXT_PRIMARY, fontsize=13.5, fontweight="bold", va="center", ha="left", zorder=5)

        # Col 2: Perp OI
        ax.text(col_xs[1], stats_y + 0.078, "PERP OI", color=TEXT_SECONDARY, fontsize=8.5, fontweight="bold", va="center", ha="left", zorder=5)
        ax.text(col_xs[1], stats_y + 0.036, format_compact_usd(perp_oi), color=TEXT_PRIMARY, fontsize=13.5, fontweight="bold", va="center", ha="left", zorder=5)

        # Col 3: Funding 8h-eq
        f_fg, _ = pct_colors(fund_8h)
        if fund_8h is not None and abs(float(fund_8h)) < 0.005:
            f_fg = TEXT_PRIMARY
        ax.text(col_xs[2], stats_y + 0.078, "FUNDING (8H-EQ)", color=TEXT_SECONDARY, fontsize=8.5, fontweight="bold", va="center", ha="left", zorder=5)
        ax.text(col_xs[2], stats_y + 0.036, format_pct(fund_8h, 3), color=f_fg, fontsize=12.5, fontweight="bold", va="center", ha="left", zorder=5)

    save_figure(fig, output_path)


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

    outputs = [
        ("daily_close", os.path.join(data_dir, "chart_daily_close.png"), generate_daily_close_chart),
        ("futures_pulse", os.path.join(data_dir, "chart_futures_pulse.png"), generate_futures_pulse_chart),
        ("us_watchlist", os.path.join(data_dir, "chart_us_watchlist.png"), generate_us_watchlist_chart),
    ]

    for name, out_path, fn in outputs:
        fn(data, out_path)
        size_bytes = os.path.getsize(out_path)
        print(f"[SUCCESS] Generated {name}: {out_path} ({size_bytes:,} bytes)")


if __name__ == "__main__":
    main()
