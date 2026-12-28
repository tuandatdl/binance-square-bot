# Layout — Grid, Containers, Sections

Structural atoms. CSS Grid + Flexbox. Works with any style.

## Canvas wrapper

Every infographic lives inside `.infographic-canvas`:

```html
<main class="infographic-canvas" data-aiz-version="2">
  <section id="hero" data-section-id="hero" class="hero">…</section>
  <section id="body-section" data-section-id="body-section" class="body-section">…</section>
  …
  <footer id="footer" data-section-id="footer" class="footer">…</footer>
</main>
```

```css
.infographic-canvas {
  width: 100%;
  max-width: 1920px;        /* wide preset for auto-height output */
  margin: 0 auto;
  padding: var(--pad-container);
  background: var(--canvas);
  color: var(--text-primary);
  font-family: var(--font-body);
  display: flex;
  flex-direction: column;
  gap: var(--gap-section);
  box-sizing: border-box;
}
```

These logical widths apply to responsive, auto-height output. For fixed pixels use `references/production.md`. Keep IDs stable across edits and avoid nested main elements.

```css
.infographic-canvas.w-1920 { max-width: 1920px; }
.infographic-canvas.w-1280 { max-width: 1280px; }
.infographic-canvas.w-1080 { max-width: 1080px; }
```

## Section containers

```css
.section {
  display: flex;
  flex-direction: column;
  gap: var(--gap-element);
}

.section-header {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--gap-element);
  padding-bottom: 8px;
  border-bottom: 1px solid color-mix(in srgb, var(--text-primary) 8%, transparent);
}
```

## Grid recipes

### 1-column (stacked)

```css
.grid-1 { display: grid; grid-template-columns: 1fr; gap: var(--gap-card); }
```

### 2-column (equal)

```css
.grid-2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--gap-card);
}
```

### 2-column (asymmetric 60/40 or 66/33)

```css
.grid-2-asym { display: grid; grid-template-columns: 2fr 1fr; gap: var(--gap-element); }
.grid-2-wide { display: grid; grid-template-columns: 3fr 2fr; gap: var(--gap-element); }
```

### 3-column

```css
.grid-3 { display: grid; grid-template-columns: repeat(3, 1fr); gap: var(--gap-card); }
```

### Auto-fit (responsive density)

```css
.grid-auto {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: var(--gap-card);
}
```

### Hero with sidebar

```css
.hero-with-side {
  display: grid;
  grid-template-columns: 1fr auto;
  gap: var(--gap-element);
  align-items: center;
}
```

## KPI strip (3–6 equal cells)

```css
.kpi-strip {
  display: grid;
  grid-template-columns: repeat(var(--kpi-count, 4), 1fr);
  gap: var(--gap-card);
}
```

Set `--kpi-count` inline: `style="--kpi-count: 3"`.

## Section dividers

Solid thin line (solid-line is 90% of DNA):

```css
.divider {
  height: 1px;
  background: color-mix(in srgb, var(--text-primary) 8%, transparent);
  margin: 0;
}
```

Accent-tinted:
```css
.divider-accent {
  height: 1px;
  background: linear-gradient(90deg,
    transparent,
    color-mix(in srgb, var(--accent-1) 40%, transparent),
    transparent);
}
```

## Legend strip

A horizontal row of colored/dashed swatches + labels that explains a color encoding, node-role mapping, or chart series. Always placed at the **bottom** of the section it belongs to — separated by a hairline divider, never floating inside the visualization, never above the content.

### Pattern

```html
<section class="section">
  <h2 class="section-title">Approval process</h2>
  <!-- …visualization… -->

  <div class="legend-strip">
    <span class="legend-item">
      <span class="legend-swatch swatch-focal"></span>
      <span class="legend-label">Focal path</span>
    </span>
    <span class="legend-item">
      <span class="legend-swatch swatch-primary"></span>
      <span class="legend-label">Primary nodes</span>
    </span>
    <span class="legend-item">
      <span class="legend-swatch swatch-external"></span>
      <span class="legend-label">External / upstream</span>
    </span>
    <span class="legend-item">
      <span class="legend-swatch swatch-optional"></span>
      <span class="legend-label">Optional</span>
    </span>
  </div>
</section>

<style>
.legend-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 16px 24px;
  padding-top: 12px;
  margin-top: 12px;
  border-top: 1px solid color-mix(in srgb, var(--text-muted) 30%, transparent);
}
.legend-item {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.legend-swatch {
  width: 16px; height: 12px;
  border-radius: 2px;
  display: inline-block;
}
.legend-label {
  font: 700 12px/1 var(--font-body);
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--text-secondary);
}

/* Swatches mirror the role classes in data-widgets.md */
.swatch-focal {
  background:
    linear-gradient(135deg,
      color-mix(in srgb, var(--accent-1) 30%, transparent),
      color-mix(in srgb, var(--accent-1) 50%, transparent));
  border: 1px solid color-mix(in srgb, var(--accent-1) 50%, transparent);
}
.swatch-primary {
  background: var(--panel);
  border: 1px solid color-mix(in srgb, var(--accent-1) 40%, transparent);
}
.swatch-secondary {
  background: var(--panel);
  border: 1px solid color-mix(in srgb, var(--text-muted) 40%, transparent);
}
.swatch-external {
  background: transparent;
  border: 1px dashed color-mix(in srgb, var(--text-muted) 60%, transparent);
}
.swatch-optional {
  background: color-mix(in srgb, var(--panel) 60%, transparent);
  border: 1px dashed color-mix(in srgb, var(--accent-1) 40%, transparent);
}
.swatch-positive {
  background: color-mix(in srgb, var(--positive) 12%, var(--panel));
  border: 1px solid color-mix(in srgb, var(--positive) 50%, transparent);
}
.swatch-negative {
  background: color-mix(in srgb, var(--negative) 12%, var(--panel));
  border: 1px solid color-mix(in srgb, var(--negative) 50%, transparent);
}
</style>
```

### Rules

- **Bottom only.** Never at the top of a section. Legends answer "what did I just see"; they don't prime the viewer.
- **Separated by a hairline divider** using `--text-muted` at 30% — never an accent-colored divider (that competes).
- **Only render when needed.** If every color is self-explanatory (e.g. the only accent is the hero title), no legend. Don't pad sections with a legend for its own sake.
- **Label style**: style body font 700, 12px, uppercase, `--text-secondary`. Same family used for badges.
- **Swatch shape**: 16 × 12 rectangle with 2px radius. Never circles (circles read as status dots, not swatches) and never full-width pills.
- **Order**: most-important → least-important, matching reading order of the visualization above.

## Right-rail named-entity list

Vertical list of named entities (planets, partners, products, people) where each row is: large name → horizontal rule → body copy → thumbnail/icon on the right. Typically lives in the right column of a wide canvas.

```html
<div class="rail-list">
  <div class="rail-list__row">
    <div class="rail-list__copy">
      <div class="rail-list__name">Mercury</div>
      <div class="rail-list__rule"></div>
      <p class="caption">Smallest planet. Closest to the sun. 88-day orbit.</p>
    </div>
    <div class="rail-list__thumb">
      <i class="ph-bold ph-globe-hemisphere-east"></i>
    </div>
  </div>
  <!-- … repeat per entity … -->
</div>

<style>
.rail-list { display: flex; flex-direction: column; gap: 24px; }
.rail-list__row {
  display: grid;
  grid-template-columns: 1fr 72px;
  gap: 16px;
  align-items: center;
}
.rail-list__copy { display: flex; flex-direction: column; gap: 8px; }
.rail-list__name {
  font: 400 32px/1 var(--font-display);
  letter-spacing: 0.05em;
  text-transform: uppercase;
  color: var(--text-primary);
}
.rail-list__rule {
  height: 1px;
  width: 60%;
  background: linear-gradient(90deg, var(--accent-1), transparent);
}
.rail-list__thumb {
  width: 72px; height: 72px;
  display: flex; align-items: center; justify-content: center;
  background: var(--elevated);
  border-radius: 50%;
  border: 1px solid color-mix(in srgb, var(--accent-1) 30%, transparent);
}
.rail-list__thumb i { font-size: 36px; color: var(--accent-text, var(--text-primary)); }
.rail-list__thumb img { width: 56px; height: 56px; border-radius: 50%; }
</style>
```

**When to use:**
- 4-10 named entities that share the same content shape (name + short blurb).
- Wide canvas where the right column has spare vertical room.
- Companion to a main visual on the left (orbital diagram, map, dashboard).

**Thumbnail options:** Phosphor icon, brand logo `<img>`, or placeholder circle. Always circular thumb, always same size across the list.

**Rules:**
- Name caps at 1 word (or 2 short). Names longer than ~10 chars break the rail aesthetic — use a regular card grid instead.
- Body copy ≤ 12 words per row.
- Horizontal rule fades to transparent — don't make it solid edge-to-edge.
- All rows identical height. No "featured" rows.

## Rules

- Never use absolute positioning for core layout. Use grid/flex.
- Every section is a flex column with `gap: var(--gap-element)`.
- Don't nest more than 3 levels of grid. Flatten with utility classes instead.
- For asymmetric balance, prefer 2-col asymmetric over 3-col symmetric.
- When a section uses color-coded nodes/roles, place a legend strip at its bottom (see "Legend strip" above).
