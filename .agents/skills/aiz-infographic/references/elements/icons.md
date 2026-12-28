# Icons — Phosphor + Iconify, Never Emoji

## Hard rule: zero emoji

Not in titles. Not in bullets. Not in buttons. Not in tooltips. If you find yourself reaching for 🎯 📊 🔥 ⚡ 🚀 ✅, use Phosphor instead.

## Primary: Phosphor Icons, Bold weight

For linked output only, with explicit authorization. For portable files use approved inline SVG or omit decorative icons.

```html
<link rel="stylesheet"
  href="https://cdn.jsdelivr.net/npm/@phosphor-icons/web@2.1.2/src/bold/style.css">
```

Usage:

```html
<i class="ph-bold ph-chart-pie"></i>
<i class="ph-bold ph-lightning"></i>
<i class="ph-bold ph-users-three"></i>
<i class="ph-bold ph-coins"></i>
```

1,000+ icons, 6 weights (thin/light/regular/bold/fill/duotone). Bold is default for aizfographics-style.

## Secondary icons

Prefer a local, approved SVG with a matching stroke weight. Use an accessible name for meaningful images and `aria-hidden="true"` for decorative ones. If an asset is unavailable, use a text label. Do not fetch a logo or icon automatically.

## Sizing

| Context | Size |
|---------|------|
| Inline with text | 16–20px |
| Card / badge | 24–32px |
| Hero section feature | 40–48px |
| Decorative accent | 64–96px |

`vertical-align: -0.15em` for inline icons to sit on text baseline.

## Color

Always `currentColor` or an explicit CSS variable. Never hard-coded hex in the icon tag unless using Iconify with an encoded color param.

```html
<i class="ph-bold ph-rocket-launch" style="color: var(--accent-text, var(--text-primary)); font-size: 24px;"></i>
```

## Weight selection by style

| Style | Phosphor weight |
|-------|----------------|
| aizfographics-style | bold |
| clean-minimal | regular |
| blueprint (phase 2) | regular |
| hand-drawn (phase 2) | duotone |
| cyberpunk (phase 2) | fill |

## Hard rule: never wrap icons in bg or borders

Icons render as glyphs, not as buttons. **No background fill, no border, no chip, no circular badge wrapper around any icon — anywhere.** Not on hero feature icons, not on inline-with-text icons, not on KPI card icons, not on legend swatches, not on toolbar icons, not on social-link icons. The icon is the mark; it sits directly on the panel/canvas.

Forbidden:

```html
<!-- WRONG: badge wrapper -->
<span class="icon-badge"><i class="ph-bold ph-coins"></i></span>

<!-- WRONG: bordered tile -->
<div style="border: 1px solid var(--accent-1); padding: 8px;">
  <i class="ph-bold ph-rocket-launch"></i>
</div>

<!-- WRONG: circular bg -->
<i class="ph-bold ph-users-three"
   style="background: var(--panel); border-radius: 50%; padding: 8px;"></i>
```

Correct:

```html
<i class="ph-bold ph-coins" style="color: var(--accent-text, var(--text-primary)); font-size: 32px;"></i>
```

If an icon needs more visual weight, increase its size or change its color — never give it a container. The `--panel` of the card it sits inside is its container.

Exception: a card / KPI tile that *happens to contain* an icon plus text is not an icon wrapper — the icon is one child of a card, not a wrapped icon. The rule forbids wrapping the icon itself in its own dedicated bg/border element.

## Consistency rules

- All icons in a row or grid must be from the same library and same weight.
- Never mix Phosphor + emoji. Never mix thin + bold in the same infographic.
- For logos use the assets supplied for the subject. Preserve the aspect ratio.

## Common Phosphor picks

| Concept | Icon |
|---------|------|
| Percentage / allocation | `ph-chart-pie`, `ph-chart-donut` |
| Time / vesting | `ph-clock`, `ph-calendar`, `ph-hourglass` |
| Lock / vesting cliff | `ph-lock-simple`, `ph-lock-key` |
| Growth / trend | `ph-trend-up`, `ph-arrow-up-right` |
| Community | `ph-users-three`, `ph-chats-circle` |
| Technology / services | `ph-cube`, `ph-tree-structure`, `ph-code` |
| Money / units | `ph-coins`, `ph-currency-circle-dollar`, `ph-wallet` |
| Warning / note | `ph-warning`, `ph-info` |
| Check / success | `ph-check-circle`, `ph-seal-check` |
| Fire / hot | `ph-flame` (not 🔥) |
