# standard-reserve — Brand Style

Warm near-black canvas, cream typography, rose-gradient titles, four fixed role colors. Hairline role-tinted boxes instead of gradient borders. Derived from Aiz's STANDARD RESERVE overview sheet and Launch Day card.

## When to use

- Any STANDARD RESERVE infographic (organization overview, launch sequence, monetary policy, auctions).
- Branded content where four entity roles need persistent color identity across multiple sheets.
- Dense diagram-heavy pages where gradient borders would muddy the hairline grid.

## CSS variables

```css
:root {
  /* shared tokens: structural CSS reads these, never a literal family or border color */
  --system-display: system-ui, sans-serif;
  --system-body: system-ui, sans-serif;
  --accent-text: var(--accent-1);
  --font-display: 'Archivo Narrow', 'Arial Narrow', sans-serif;
  --font-body:    'Inter', system-ui, sans-serif;
  --font-mono:    'JetBrains Mono', ui-monospace, monospace;
  --border:       color-mix(in srgb, var(--text-primary) 12%, transparent);

  /* canvas */
  --canvas:   #14100F;
  --panel:    #1C1715;
  --elevated: #241D1A;

  /* text */
  --text-primary:   #F0E7DE;
  --text-secondary: #B8ABA2;
  --text-muted:     #938882;
  --on-accent:      #14100F;

  /* accent pair */
  --accent-1: #E8A0B4;
  --accent-2: #D4737F;

  /* role colors (fixed, do not rotate with the accent pair) */
  --c-charter: #E0846A;
  --c-bank:    #C79BDC;
  --c-branch:  #C4704A;
  --c-token:   #E8903C;

  /* semantic */
  --positive: #7FC98A;
  --negative: #E15E7B;

  /* spacing */
  --gap-section:   32px;
  --gap-element:   16px;
  --gap-card:      12px;
  --pad-container: 20px;

  /* radius */
  --radius-card: 8px;
  --radius-pill: 4px;
  --radius-btn:  8px;
}
```

Hex values were read off the source images by eye, not pixel-sampled. Replace with exact brand hexes when available.

## Typography

For portable output use the approved system stacks via `data-font-fallback`, or embed supplied fonts with permission. The remote font example below is for explicitly approved linked output only.

Exactly two fonts.

```html
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Archivo+Narrow:wght@500;600;700&family=Inter:wght@400;500;600;700&display=swap">
```

| Role | Font | Weight | Case | Size | Tracking |
|---|---|---|---|---|---|
| Hero title | Archivo Narrow | 700 | UPPER | 64-80px | 0.02em |
| Section title | Archivo Narrow | 700 | UPPER | 22-28px | 0.06em |
| Node value | Archivo Narrow | 700 | UPPER | 30-36px | 0.01em |
| Node label | Inter | 700 | UPPER | 11-13px | 0.08em |
| Body | Inter | 400 | Sentence | 13-15px | normal |
| Caption | Inter | 400 | Sentence | 11-12px | normal |

Body `line-height: 1.45`. Hero `line-height: 1`.

Gradient text on the hero title only, rose `--accent-1` to `--accent-2` at 30deg. Never on section titles, never on body.

## Role color system

Four fixed roles carried across every STANDARD RESERVE sheet so a reader learns the code once.

| Role | Instrument | Applies to |
|---|---|---|
| Charter | `--c-charter` | Mandate, eligibility and founding interests |
| Institution | `--c-bank` | Treasury, reserves, policy and liquidity |
| Instrument | `--c-token` | Issuance, tax, distributions and redemptions |
| Branch | `--c-branch` | Branches, expansion licenses, auctions |

Rose `--accent-1` is structural, not a role: hero title, spine, connectors, legend rules. Never tint a content node rose.

## Decorative DNA

### Hairline role box (primary container)

```css
.role-box {
  background: var(--panel);
  border: 1px solid color-mix(in srgb, var(--c-role) 45%, transparent);
  border-radius: var(--radius-card);
}
.role-box.is-focal {
  background: color-mix(in srgb, var(--c-role) 10%, var(--panel));
  border-color: color-mix(in srgb, var(--c-role) 70%, transparent);
}
```

Set `--c-role` per section. Max one focal per section.

### Gradient border (reserved)

Only the poster centerpiece container and the hero surface. Never on nodes, never on support cards.

```css
border: 1px solid transparent;
background:
  linear-gradient(var(--panel), var(--panel)) padding-box,
  linear-gradient(135deg,
    color-mix(in srgb, var(--accent-1) 22%, transparent),
    color-mix(in srgb, var(--accent-1) 44%, transparent)) border-box;
```

### Tagged header (cream banner tab)

The signature section label. Inverted from the default `tagged-header.md` variant: cream fill, canvas-colored text, with a hairline rule running right from the tab.

```css
.tagged-header {
  --notch: 12px;
  display: inline-flex; align-items: center;
  padding: 8px 24px 8px 12px;
  background: var(--text-primary);
  border-radius: 3px 0 0 3px;
  clip-path: polygon(0 0, calc(100% - var(--notch)) 0, 100% 50%, calc(100% - var(--notch)) 100%, 0 100%);
}
.tagged-header__label {
  font: 700 13px/1 'Inter', sans-serif;
  text-transform: uppercase; letter-spacing: 0.08em;
  color: var(--canvas);
}
```

### Glow

`text-shadow: 0 0 12px color-mix(in srgb, var(--accent-1) 20%, transparent)` on the hero title. Nowhere else.

### Background

Solid `--canvas`. Optional 3% noise overlay. No vignette, no grid overlay.

## Component DNA

- **Hero:** full-bleed left-aligned. Eyebrow in `--accent-1`, gradient title, tagline in `--text-secondary`, hairline rule below.
- **Badges:** `border-radius: var(--radius-pill)`, role color at 12% fill, 35% border, role-colored label.
- **Cards:** hairline only. No shadow. No gradient border.
- **Connectors:** 1px strokes, `color-mix(in srgb, var(--accent-1) 55%, transparent)`. Recurring or looping paths dashed `4 4`. Every label carries an opaque `--canvas` masking rect.
- **Footer:** `--text-muted`, Inter 400, 11px, split left takeaway / right attribution.
- **Icons:** Phosphor Bold, never wrapped in a container.

## Design decisions

- Dark canvas by default. No light variant.
- Accent pair plus four fixed role colors.
- Uppercase headers and labels. Sentence case body.
- Gradient text on the hero title only.
- Hairline borders. Gradient borders reserved for the centerpiece.
- Restrained glow on the hero title only.
- Noise overlay optional, no scan lines, no grid.
- Phosphor Bold icon weight.

## When NOT to use

- Non-STANDARD-RESERVE content. The four role colors mean nothing elsewhere.
- Light-mode or print-first deliverables.
- Pieces needing more than four semantic entity colors.
