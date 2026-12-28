# Statistical Snippet

Hero KPI strip plus a single primary chart. Use when 3-6 headline numbers anchor the section, with a chart for distribution or trend.

## When to use

- Capital allocation with a chart
- Operating metrics
- Any section where 3-6 KPIs and one hero chart are the core payload

## Slot fit

| Canvas | Slot | Notes |
|---|---|---|
| bento-box | hero (KPIs only, no chart) | KPI strip inline with hero title |
| bento-box | card-wide (`1/-1`) | KPI strip + chart in one full-bleed card |
| editorial | body-column | Inline figure with KPIs + small chart |
| dashboard | kpi-row | KPI strip is the row; chart goes in panel below |
| poster | header-strip | KPIs only, before centerpiece |
| poster | support-card | Single KPI breakdown card |

## Required elements

`charts.md`, `data-widgets.md`, `text.md`, `layout.md`, `decorative.md`

## KPI strip pattern

```html
<section class="kpi-strip" style="--kpi-count: 4;">
  <div class="kpi-card">
    <span class="kpi-value">$42M</span>
    <span class="kpi-label">Revenue</span>
  </div>
  <!-- 3-6 .kpi-card cells -->
</section>

<style>
.kpi-strip {
  display: grid;
  grid-template-columns: repeat(var(--kpi-count, 4), 1fr);
  gap: var(--gap-card);
}
.kpi-card {
  padding: 16px;
  background: var(--panel);
  border: 1px solid color-mix(in srgb, var(--accent-1) 18%, transparent);
  border-radius: var(--radius-card);
  display: flex; flex-direction: column; gap: 4px;
}
.kpi-value {
  font: 400 36px/1 var(--font-display);
  letter-spacing: 0.02em;
  color: var(--text-primary);
}
.kpi-label {
  font: 700 11px/1 var(--font-body);
  text-transform: uppercase; letter-spacing: 0.08em;
  color: var(--text-muted);
}
</style>
```

## Chart with legend

Use the bound `figure` and matching data group in `references/elements/charts.md`. Let the injected renderer build the labels and swatches from the same facts. Provide a visible source and avoid a second manually colored legend. For partial or overlapping values use independent bars or a table.

## Adaptation rules

| Data | Response |
|---|---|
| 3 KPIs | `--kpi-count: 3`, larger chart |
| 4-5 KPIs | `--kpi-count: 4`, drop 5th into supporting card |
| 6+ KPIs | Two rows OR drop lowest-priority |
| 3-5 complete shares | Pie + legend (donut only on request) |
| 2 or 6-8 complete shares | Horizontal segmented bar full-width, legend below |
| Any complete share > 75% | Segmented bar |

## Composition rules

- KPI values use display font; labels use body font uppercase.
- One chart per section, max. If two are needed, split into two snippets.
- Legend always paired with chart, never floating.
- Bind reported or explicitly illustrative values to their source. Omit unknown items or mark them as unavailable.

## Anti-patterns

- All-equal-weight KPIs with no hierarchy → bold the most important value 1.2× larger.
- Donut for > 8 segments → unreadable; switch to bar.
- Pie chart with one segment > 75% → use a bar with a delta call-out instead.
