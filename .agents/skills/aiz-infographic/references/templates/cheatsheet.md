# Reference guide

Dense quick-reference guide. Every pixel earns its place. Scannable at a glance, rewarding on a careful read.

## When to use

User mentions any of: cheatsheet, quick reference, pocket guide, tips, how to X, quick guide, reference card, key rules, strategy guide, condensed how-to, TL;DR.

## Canvas

`bento-box` (see `references/canvases/bento-box.md`) — hero strip + mixed-span tip cards. Heavier rules get wider cards; quick lookups become tall sidebar cards; reference tables become full-bleed footer cards.

## Snippets

**Snippets:** `comparison` (reference table at bottom), optional `list` (numbered variant, when tips are ordered).

**Element patterns:** `callout-card` from `references/elements/callout-card.md` (for at most two key tips; the `.tip-card` CSS class below is the local skin for this template).

**Canvas fallback:** if the user explicitly asks for the old uniform-grid look, swap to `bento-box` with `grid-cards` snippet replacing the mixed-span pattern.

## Default style

`aizfographics-style`

## Required elements

- `text.md` — all atoms
- `layout.md` — canvas, grid recipes, kpi-strip
- `decorative.md` — gradient borders, small angled dividers between content blocks
- `icons.md` — optional icons when useful
- `data-widgets.md` — big-number, progress bar, kpi-card
- `comparison.md` — feature-table for reference lookups

## Reading order

Use a descriptive title followed by the fastest lookup path. Group peer items by the user's categories. Keep a glossary alphabetical unless there is a stronger supplied order. Use the same label structure within a group. Include a reference table only if the reader benefits from comparing attributes. Add units, evidence and a version where applicable. A qualitative guide needs no metrics.

## Tip card pattern

```html
<div class="tip-card">
  <div class="tip-icon"><i class="ph-bold ph-lightning"></i></div>
  <div class="tip-title">Check units</div>
  <p class="tip-body">Compare figures only after checking currency, scale and period.</p>
</div>

<style>
.tip-card {
  padding: 12px 14px;
  background:
    linear-gradient(var(--panel), var(--panel)) padding-box,
    linear-gradient(135deg,
      color-mix(in srgb, var(--accent-1) 16%, transparent),
      color-mix(in srgb, var(--accent-1) 32%, transparent)) border-box;
  border: 1px solid transparent;
  border-radius: var(--radius-card);
  display: flex; flex-direction: column; gap: 8px;
}
.tip-icon {
  color: var(--accent-text, var(--text-primary));
  font-size: 20px;
}
.tip-title {
  font: 700 14px/1.2 var(--font-body);
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--text-primary);
}
.tip-body {
  font: 400 12px/1.4 var(--font-body);
  color: var(--text-secondary);
  margin: 0;
}
</style>
```

## Numbered list variant (when tips are ordered)

```html
<ol class="num-list">
  <li>
    <span class="num">01</span>
    <div>
      <h4 class="card-title">Identify the baseline</h4>
      <p class="body">Check the period before comparing values.</p>
    </div>
  </li>
  <!-- repeat -->
</ol>
```

## Reference table

Use the `.feature-table` from `comparison.md`, densified:

- Row padding 8px
- Font size 12px
- 2–4 columns typical (name | value | modifier | notes)

## Content expectations

Require a topic and a set of named items, terms, rules or tips. Group related items where useful. Keep numeric thresholds and exceptions attached to the relevant entry. No fixed item count or required icon. Use `references/canvases/bento-box.md` for an overview or the explicitly requested canvas. A comparison or small list can occupy one poster.

## Signals variant

The optional companion uses the same lookup principle with claim, evidence and source per card. Follow `references/templates/_signals.md` for verification, density and opt-in behavior.
