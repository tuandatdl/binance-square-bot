# oakmont — Cream Parchment Finance Style

Source: the Oakmont Vault banner (`HPeKHClX0AELCyG.jpg`). Every base color below was sampled from
that file with Pillow, not eyeballed.
Concept: old-money brokerage on parchment. Warm cream field inside a hard navy frame, antique gold
as the only accent, all-serif typography. Inspired by a printed prospectus.

```
canvas-fit: [bento-box, poster, editorial]
```

## When to use

- Oakmont Vault reports on capital, credit and risk
- Explicit requests for this visual style
- Any piece that must sit next to the Oakmont banner without a visual break

## CSS variables

```css
:root {
  /* shared tokens: structural CSS reads these, never a literal family or border color */
  --system-display: Georgia, serif;
  --system-body: Georgia, serif;
  --accent-text: #776114;
  --font-display: 'Playfair Display', Georgia, serif;
  --font-body:    'Lora', Georgia, serif;
  --font-mono:    'Lora', Georgia, serif;
  --border:       var(--border-default);

  /* canvas — sampled cream field */
  --canvas:        #F6F0E4;
  --panel:         #FBF7EE;   /* raised card, lighter than the field */
  --elevated:      #EFE7D7;   /* nested surfaces, table stripes */
  --ink-band:      #151329;   /* full-bleed navy strip + canvas frame */

  /* accent — sampled gold */
  --accent-1:      #D4AD24;
  --accent-2:      #A07C1A;   /* deeper gold, gradient partner only */
  --accent-dim:    rgba(212,173,36,0.14);
  --accent-muted:  rgba(212,173,36,0.06);
  --on-accent:     #151329;   /* navy on gold, never cream */

  /* text — sampled navy */
  --text-primary:   #151329;
  --text-secondary: #4A4763;
  --text-muted:     #666172;
  --on-ink:         #F6F0E4;  /* cream on the navy band */

  /* borders — warm, never cool gray */
  --border-default: #DED4C0;
  --border-accent:  rgba(212,173,36,0.32);

  /* semantic */
  --positive:      #2D704E;   /* legible green derived from the banner mint */
  --positive-tint: #C3EBD0;   /* sampled banner mint, decorative marks only */
  --negative:      #B2382F;   /* warm red, risk sections */

  /* spacing — 4px grid */
  --gap-section:   40px;
  --gap-element:   24px;
  --gap-card:      16px;
  --pad-container: 32px;
  --pad-card:      28px;

  /* radius */
  --radius-card: 8px;
  --radius-pill: 4px;
  --radius-btn:  8px;
}
```

## Typography

For portable output use the approved system stacks via `data-font-fallback`, or embed supplied fonts with permission. The remote font example below is for explicitly approved linked output only.

Two fonts, both serif. This is the fingerprint of the style and matches the banner exactly.

```html
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Playfair+Display:ital,wght@0,400;0,700;0,900;1,400&family=Lora:ital,wght@0,400;0,600;0,700;1,400&display=swap">
```

| Role | Font | Weight | Case | Size | Notes |
|------|------|--------|------|------|-------|
| Hero title | Playfair Display | 700 | Title Case | 64-76px | line-height 1.06, solid `--text-primary` (or `--on-ink` on the band) |
| Section title | Playfair Display | 700 | Title Case | 30-34px | gold rule beneath, never gradient text |
| Card title | Playfair Display | 700 | Title Case | 20px | line-height 1.2 |
| Eyebrow / label | Lora | 700 | UPPERCASE | 11px | letter-spacing 0.16em, `--text-muted` or `--accent-text` |
| Body | Lora | 400 | Sentence | 15px | line-height 1.6, `--text-secondary` |
| KPI numeral | Playfair Display | 700 | n/a | 44-56px | `--text-primary`, tabular feel |
| KPI label | Lora | 700 | UPPERCASE | 12px | letter-spacing 0.14em, `--text-muted` |
| Table cell | Lora | 400 | Sentence | 14px | numerals in Playfair 700 |
| Caption / footnote | Lora | 400 italic | Sentence | 12px | `--text-muted`, matches the banner's italic URL |

**Title case, not uppercase.** The banner's headline is title case. Only eyebrows, KPI labels, and
badges go uppercase, and always with wide letter-spacing.

**No sans-serif anywhere.** Playfair Display and Lora only.

## Decorative DNA

### Canvas frame (signature)

The banner is framed on all four edges by a hard navy border. Every canvas repeats it.

```css
.infographic-canvas {
  background: var(--canvas);
  border: 8px solid var(--ink-band);
  position: relative;
  overflow: hidden;
}
```

### Navy band (hero and closing statement)

```css
.ink-band {
  background: var(--ink-band);
  color: var(--on-ink);
  margin: -8px -8px 0;      /* bleeds past the frame */
  padding: 48px var(--pad-container);
}
.ink-band .kpi-value { color: var(--accent-1); }
```

### Ghost grid

Faint navy ruling under the whole field, echoing the banner's line-art plane.

```css
.infographic-canvas::before {
  content: '';
  position: absolute; inset: 0;
  background-image:
    linear-gradient(to right,  rgba(21,19,41,0.04) 1px, transparent 1px),
    linear-gradient(to bottom, rgba(21,19,41,0.04) 1px, transparent 1px);
  background-size: 56px 56px;
  pointer-events: none;
  z-index: 0;
}
```

### Mint corner ornaments

Use an empty, aria-hidden decorative element behind content. Do not add a number, percentage, trend arrow or currency symbol.

```css
.ghost-tick {
  position: absolute;
  color: var(--positive-tint);
  font: 400 44px/1 'Playfair Display', serif;
  pointer-events: none;
  user-select: none;
  z-index: 0;
}
.ghost-tick::before { content: '\25C7'; font-size: 0.5em; margin-right: 0.24em; }
```

### Cards

Hairline warm border and a gentle shadow. **No gradient borders** — this is a light style.

```css
.bento-card {
  position: relative;
  z-index: 1;
  background: var(--panel);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  padding: var(--pad-card);
  box-shadow: 0 2px 10px rgba(21,19,41,0.06);
}
```

### Gold rule (primary emphasis technique)

Replaces gradient text. A short gold bar under each section title.

```css
.rule-gold {
  width: 48px; height: 3px;
  background: linear-gradient(90deg, var(--accent-1), var(--accent-2));
  border-radius: 2px;
}
```

Full-perimeter or none — never a single thick edge border on a card.

### Badges

```css
.badge {
  background: var(--accent-dim);
  border: 1px solid var(--border-accent);
  border-radius: var(--radius-pill);
  color: var(--accent-text);
  font: 700 12px/1 'Lora', serif;
  text-transform: uppercase;
  letter-spacing: 0.14em;
  padding: 4px 12px;
}
```

### Dividers

```css
.divider { border: none; border-top: 1px solid var(--border-default); margin: 0; }
```

### Footer

```css
.footer {
  border-top: 1px solid var(--border-default);
  padding-top: 16px;
  font: 400 italic 12px/1.4 'Lora', serif;
  color: var(--text-muted);
}
```

## Component DNA

```
hero:        navy full-bleed band, cream title, gold KPI numerals, cream eyebrow
cards:       cream panel, warm hairline, soft shadow, 28px padding
titles:      solid navy Playfair, 48px gold rule beneath
numerals:    Playfair 700, gold only inside the navy band, navy on cream
connectors:  1px solid var(--border-default) with a gold arrowhead
tables:      alternating var(--elevated) rows, no vertical rules
risk blocks: --negative for the label and rule only, body stays --text-secondary
icons:       Phosphor Bold, gold or navy glyph, never in a badge or container
```

## Layout rules

```
alignment:    left-aligned
canvas-feel:  printed prospectus — generous margins, quiet field, one loud band
hero:         navy band with title + 3-4 gold KPI numerals
grid:         4-column bento at 1920px, then two columns and a single column on phones
sections:     separated by gap, not by rules; rules belong under titles
accent cap:   gold on labels, rules, numerals, and thin fills only. Never a large gold area.
```

## Style verification checklist

- [ ] Canvas is `#F6F0E4` with an 8px `#151329` frame
- [ ] Exactly two fonts: Playfair Display and Lora, both serif
- [ ] Headers are title case, not uppercase; only eyebrows and labels go uppercase
- [ ] No gradient text anywhere; section emphasis is the gold rule
- [ ] No gradient borders; cards use `1px solid var(--border-default)`
- [ ] Gold appears on rules, labels, and numerals only, never as a large fill
- [ ] Only nonnumeric ornaments behind content
- [ ] No invented logos or image URLs; no financial data as decoration

## Forbidden

No dark canvas. No sans-serif. No gradient text. No gradient borders. No cool grays. No neon. No
uppercase headlines. No emoji. No large gold fills. No invented third-party logo assets. No second
accent hue — `--accent-2` is a darker gold, not a different color.
