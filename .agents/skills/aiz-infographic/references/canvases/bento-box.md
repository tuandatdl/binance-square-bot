# Bento-Box Canvas

Mixed-span grid. One full-width hero strip, then 2-4 rows of cards with varying widths. Cards differ in size, weighted to content density. A grouped overview — best for posters, release recaps, product overviews, ecosystem snapshots, anything with 6-12 heterogeneous sections.

## Slots

| Slot | Purpose | Snippets that fit | Density cap |
|---|---|---|---|
| `hero` | Title + meta + optional inline metrics (full bleed) | hero-strip (built into canvas) | 1 |
| `card-wide` | A column-spanning section, usually `1/3` or `2/4` | Any snippet: `statistical`, `comparison`, `list`, `grid-cards`, `kpi-panel-grid`, `process-flow`, `timeline`, etc. Plus chart variants from `charts.md` and KPI / progress widgets from `data-widgets.md`. | up to 5 wide cards |
| `card-medium` | Single-column card (~25% width on 4-col base) | Compact snippets: `stat-spotlight`, `list`. Plus single chart from `charts.md`. | up to 6 medium cards |
| `card-tall` | Vertical sidebar spanning two rows on the right edge | Lookup tables, top-N lists, ranked items, vertical timeline, mini-roadmap | up to 2 tall cards |
| `footer` | Optional full-bleed close | Source / version / CTA strip | 1 |

Total cells cap: **12** (1 hero + 11 secondary). Past 12, split into a second bento infographic — never shrink cards below readable.

## Page skeleton

```html
<main class="infographic-canvas" data-aiz-version="2">
  <div class="bento-grid">

    <section class="section bento-card s1" id="hero" data-section-id="hero">
      <!-- snippet: hero-strip with eyebrow + title + tagline + kpi-strip -->
    </section>

    <!-- 2-4 rows of mixed-span cards. Each .s<N> class declares its grid placement. -->
    <section class="section bento-card s2" id="panel-1" data-section-id="panel-1"><!-- snippet --></section>
    <section class="section bento-card s3" id="panel-2" data-section-id="panel-2"><!-- snippet --></section>
    <section class="section bento-card s4" id="panel-3" data-section-id="panel-3"><!-- snippet --></section>

    <section class="section bento-card s5" id="panel-4" data-section-id="panel-4"><!-- snippet --></section>
    <section class="section bento-card s6" id="panel-5" data-section-id="panel-5"><!-- snippet --></section>
    <section class="section bento-card s7" id="panel-6" data-section-id="panel-6"><!-- snippet --></section>

    <footer class="section bento-card s8" id="footer" data-section-id="footer"><!-- snippet --></footer>
  </div>
</main>
```

## Grid recipe

```css
.bento-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  grid-auto-rows: auto;
  gap: 16px;
  padding: 32px;
}
.bento-card {
  padding: 28px;
  border-radius: var(--radius-card);
  background:
    linear-gradient(var(--panel), var(--panel)) padding-box,
    linear-gradient(135deg,
      color-mix(in srgb, var(--accent-1) 22%, transparent),
      color-mix(in srgb, var(--accent-1) 44%, transparent)) border-box;
  border: 1px solid transparent;
  box-shadow: 0 0 32px color-mix(in srgb, var(--accent-1) 6%, transparent);
  display: flex; flex-direction: column;
  gap: var(--gap-element);
}
```

Place cards in source order. The sample above uses the following wide placements. Apply only at wide widths and reset for smaller containers.

```css
.bento-grid .s1, .bento-grid .s8 { grid-column: 1 / -1; }
.bento-grid .s2, .bento-grid .s5 { grid-column: span 2; }
```

### Span recipes

| Pattern | Placement |
|---|---|
| Hero / footer (full bleed) | `grid-column: 1 / -1` |
| Two-up row (50/50) | `1 / 3` + `3 / 5` |
| Wide + two small (50/25/25) | `1 / 3` + `3` + `4` |
| Small + wide + small (25/50/25) | `1` + `2 / 4` + `4` |
| Four KPIs | `span 1` × 4 |
| Tall sidebar (spans two rows) | `grid-column: 4; grid-row: N / N+2` |
| Wide + tall sidebar | `1 / 4` (wide) + `4 / -1, row N / N+2` (tall) |

Place each card with explicit `grid-column` / `grid-row` declarations on per-section classes (`.s1`, `.s2`, ...). Never rely on auto-flow — content order rarely matches visual order.

## Sizing

Default wide preset 1920 CSS px. Keep the original four-column arrangement at 1440 and above. For narrower containers recompose into fewer columns, clear explicit placements and preserve DOM reading order. At phone width use a single column. Use `references/production.md` for exact bitmap dimensions.

## Composition rules

- **One hero, always.** Full-bleed first row carries title, eyebrow, optional relevant metrics.
- **Vary card sizes by content weight.** A card with 8 features deserves more columns than a card with 1 stat. If every card is the same size, the user wants a different canvas (poster or a snippet-only grid).
- **No cross-card connectors.** Bento is fluid grid — arrows/leaders between cells will desync. If the content needs connectors, switch canvas.
- **Group adjacent rows by theme.** KPI row → feature row → ecosystem row. The grid is heterogeneous; the reading flow shouldn't be.
- **Accent emphasis cap: 3.** No more than 3 cards (hero counts) get gradient-text titles or accent-fill. Past that, hierarchy collapses.
- **Pixel-locked sections live elsewhere.** If a single card needs internal pixel-locked geometry (e.g., a flowchart snippet inside one card), that snippet handles its own pixel lock — the card is just its container.

## Style inheritance

Inherits `aizfographics-style` by default. Other styles work but bento was designed for the gradient-border + dark-canvas aesthetic — clean-minimal looks under-decorated, blueprint over-decorated.

## When NOT to use bento

- Long-form storytelling → Editorial canvas
- Single subject deep-dive → Poster canvas
- Metrics-only snapshot → Dashboard canvas
- Sequential read-through (timeline, process) → use a single timeline/process snippet inside a poster canvas, or pick a different canvas entirely
- Side-by-side comparison of two options → Poster canvas with a comparison snippet, or a custom split

## Anti-patterns

- 12 identical cells with no hero → that's a grid, not bento. Pick poster + grid-cards snippet.
- Cards spanning random rows without column-edge alignment → reads as broken.
- Mixed card padding (some 16px, some 32px) → keep `--pad-card` consistent.
- Avoid extra metrics that simply repeat the title.
