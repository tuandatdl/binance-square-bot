# Quantitative charts

## Choose by question

Use the smallest visual that reveals the relationship. Respect the source unit, scale, period and precision. Read `references/finance.md` for financial work. Use the injected SVG renderer first. Advanced patterns below require a separate implementation and explicit dependency handling.

| Question | Preferred figure | Preconditions |
|---|---|---|
| What changed over time? | `line`, `area` for continuous volume, `column` for discrete periods | Ordered periods, documented cadence, no invented points |
| How do categories rank? | `bar` or `column` | Same unit and basis. Keep signed values and a zero baseline |
| How did a balance change? | `waterfall` with a reconciliation table | Opening plus signed movements equals closing |
| How does each peer change? | `slope` or a two-column table | Paired observations with the same definition |
| Do two measures co-vary? | `scatter` | Matched pairs and labeled axes. Never infer causation |
| What shares make up a total? | `segmented` for two, many or uneven shares, `pie` for three to five clear slices, `donut` on request | Reconciled, disjoint, complete whole |
| How would shares look as 100 cells? | `waffle` | Reconciled whole with exact labels visible alongside rounded cell counts |
| Is the set incomplete or overlapping? | Independent bars or table | Show coverage or overlap. Never scale the selected items to 100% |
| How close is a measure to its goal? | Bullet bar, progress ring or `progress-bars.md` | Target and scope known. Show any excess, never clamp it silently |
| Where did resources move? | `sankey-flow` snippet or a table | Sourced endpoints and quantities in a common unit |
| Does hierarchy matter? | Treemap with labeled values or grouped bars | Explicit grouping. Avoid tiny unreadable rectangles |
| Are three measures important? | Bubble with size legend or two linked comparisons | Area proportional to the third measure, common scale |
| Does a scored profile matter? | Radar or a comparison table | Same documented scoring basis for all dimensions |
| Is this a conceptual diagram? | Pyramid, wave or arc with explicit schematic caption | Keep decorative shape separate from measured amounts |

## V2 markup and data

Add a single `#aiz-data` block per document. Keep stable fact IDs through revisions. Bind every repeated label with `data-fact`, use visible `data-source` attribution and provide a text summary or linked data table for each figure. This example is illustrative.

```html
<main class="infographic-canvas" data-aiz-version="2">
  <section id="mix" data-section-id="mix" class="section">
    <h1>Operating budget</h1>
    <p>Payroll <span data-fact="pay">60%</span>, services <span data-fact="svc">40%</span>.</p>
    <figure data-chart="segmented" data-ids="pay,svc" data-labels="Payroll,Services"
            aria-label="Payroll and services as shares of the operating budget"></figure>
    <p data-source="budget">Illustrative budget, Table A</p>
  </section>
</main>
<script type="application/json" id="aiz-data">
{
  "version": 2,
  "sources": {"budget":{"label":"Illustrative budget","locator":"Table A"}},
  "facts": {
    "pay":{"value":"60","unit":"%","source":"budget"},
    "svc":{"value":"40","unit":"%","source":"budget"}
  },
  "groups":[{"id":"costs","kind":"whole","members":["pay","svc"]}]
}
</script>
```

Run `scripts/inject.py` to insert `assets/charts.js`. Do not copy the chart runtime into each section. Check the prepared HTML and the final bitmap. The following attribute examples each need corresponding facts and sources.

```html
<figure data-chart="line" data-ids="a,b,c,d" data-labels="Jan,Feb,Mar,Apr"
        data-scale-group="sales" aria-label="Retail sales by month"></figure>
<figure data-chart="column" data-ids="e,f,g,h" data-labels="Jan,Feb,Mar,Apr"
        data-scale-group="sales" aria-label="Wholesale sales by month"></figure>
<figure data-chart="waterfall" data-ids="opening,inflow,cost,closing"
        data-labels="Opening,Receipts,Payments,Closing" aria-label="Cash reconciliation"></figure>
<figure data-chart="slope" data-x-ids="p1,p2" data-ids="q1,q2"
        data-labels="East,West" aria-label="Revenue in two periods by region"></figure>
<figure data-chart="scatter" data-x-ids="x1,x2,x3" data-ids="y1,y2,y3"
        data-labels="A,B,C" aria-label="Cost versus volume by branch"></figure>
```

- Match labels to IDs by position. Give matching charts on a common scale the same `data-scale-group`. If explicit `data-min` and `data-max` are used, include all values and zero for bars. Compare only compatible units and scales.
- `waterfall` requires an ordered `bridge` group with the same members as the figure. Sign cash outflows and cost effects consistently. Do not count the ending balance as another movement.
- `pie`, `donut`, `segmented` and `waffle` require a `whole` group with exactly those members in that order. A cells view distributes remaining cells by largest fractional remainders after flooring, preserving the original values and the legend-to-mark mapping. A sub-1% category can have zero cells. Use another figure when it matters.
- Use an explicit missing value for unavailable observations. Leave a gap, retain the difference between missing and zero and use a table if a chosen chart cannot preserve this distinction.
- For existing V1 files only, the `.xy-chart` adapter accepts `data-type`, `data-values` and `data-labels`. A legacy presentation check cannot establish source accuracy.

## Rules

- Use the fact's declared precision, scale, prefix, suffix and grouping consistently. Preserve significant small values. A source at 0.001 precision must not collapse to zero. Preserve shares as supplied even when independently rounded labels sum to 99.9%. State that rounding when material. Never assign the difference to an arbitrary category.
- Compute geometry from unrounded source data. Zero means no bar. Never inflate a short mark, pad the inside of a proportional segment or merge small categories without disclosing the grouping. Move labels outside the marks.
- Use a single hue ladder for a distribution unless the selected style supplies a better accessible encoding. Match legend order and swatches exactly. Add text labels, patterns or boundaries when color alone cannot distinguish adjacent marks. Retain the same series mapping across all comparisons.
- Redraw for the actual container. Use readable type from the selected style. Keep important values, caveats, comparison periods and units visible without interaction. If labels collide, switch orientation, shorten nonessential labels or use a table.
- Keep proportions static. For custom scripted graphics wait for fonts, render without animation, then set `data-canvas-ready="true"` only after marks exist. Use unique IDs for gradients and clip paths. For raw canvas, set the backing dimensions to CSS dimensions times device pixel ratio and scale the drawing context accordingly.

## Supplementary recipes

The following fragments illustrate visual treatment. Bind all numeric inputs, units and labels to the fact record. Do not use the example numbers as source data. Use the built-in renderer for ordinary line, area, column, ranked bar, proportional and waffle charts.

## Progress ring

```html
<svg class="progress-ring" viewBox="0 0 120 120" width="120" height="120">
  <circle cx="60" cy="60" r="50" fill="none"
          stroke="color-mix(in srgb, var(--text-primary) 8%, transparent)"
          stroke-width="10"/>
  <circle cx="60" cy="60" r="50" fill="none" stroke="var(--accent-1)"
          stroke-width="10"
          stroke-linecap="round"
          stroke-dasharray="219.9 314.16"
          stroke-dashoffset="0"
          transform="rotate(-90 60 60)"/>
  <text x="60" y="66" text-anchor="middle"
        font-family="var(--font-display)" font-size="28"
        fill="var(--accent-1)">70%</text>
</svg>
```

`dasharray = percent * 2 * π * r`. For r=50, circumference ≈ 314.16.


## Supplemental plots and dependencies

The built-in renderer requires no CDN. Radar, bubble and treemap examples below are optional, separate patterns. A portable file must inline approved local copies of Chart.js 4 for radar or bubble, or D3 7 for treemap. Use linked assets only with explicit authorization and disclose them. If dependencies are unavailable, use a comparison table, a two-dimensional scatter with a separate size column, or grouped bars. Do not silently retrieve dependencies. Provide a visible source table alongside every custom chart. Set its values from the same fact IDs and use distinct element IDs when repeating the example.

## Radar / Spider chart (Chart.js)

**Use case:** Compare two services across 5–8 labelled dimensions (quality, availability, speed, cost, usability). The polygon shape makes relative strengths/weaknesses immediately legible.

**Max datasets:** 3 (beyond that, fill areas overlap illegibly).

```html
<!-- Requires Chart.js in <head> -->
<div style="max-width: 400px; margin: 0 auto;">
  <canvas id="radar-1" width="400" height="400"></canvas>
</div>
<script>
document.addEventListener('DOMContentLoaded', function() {
  function resolveColor(v) {
    const c = document.createElement('canvas'); c.width = c.height = 1;
    const x = c.getContext('2d'); x.fillStyle = v; x.fillRect(0,0,1,1);
    const [r,g,b] = x.getImageData(0,0,1,1).data;
    return { rgb: `rgb(${r},${g},${b})`, rgba: a => `rgba(${r},${g},${b},${a})` };
  }
  const root = getComputedStyle(document.documentElement);
  const c1 = resolveColor(root.getPropertyValue('--accent-1').trim());
  const c2 = resolveColor(root.getPropertyValue('--accent-2').trim());
  const tp = resolveColor(root.getPropertyValue('--text-primary').trim());
  const tm = resolveColor(root.getPropertyValue('--text-muted').trim());

  const el = document.getElementById('radar-1');
  new Chart(el, {
    type: 'radar',
    data: {
      labels: ['Quality', 'Reliability', 'Speed', 'Cost score', 'Ease', 'Support'],
      datasets: [
        {
          label: 'Service A',
          data: [85, 70, 60, 90, 75, 80],
          borderColor: c1.rgb, backgroundColor: c1.rgba(0.2),
          borderWidth: 2, pointBackgroundColor: c1.rgb, pointRadius: 4,
        },
        {
          label: 'Service B',
          data: [60, 90, 80, 65, 55, 70],
          borderColor: c2.rgb, backgroundColor: c2.rgba(0.2),
          borderWidth: 2, pointBackgroundColor: c2.rgb, pointRadius: 4,
        }
      ]
    },
    options: {
      animation: false,
      responsive: true,
      scales: {
        r: {
          min: 0, max: 100,
          ticks: { display: false },
          grid: { color: tm.rgba(0.25) },
          pointLabels: {
            color: tp.rgb,
            font: { family: root.getPropertyValue('--font-body').trim(), size: 11, weight: '700' },
          },
          angleLines: { color: tm.rgba(0.25) },
        }
      },
      plugins: {
        legend: {
          position: 'bottom',
          labels: {
            color: tp.rgb,
            font: { family: root.getPropertyValue('--font-body').trim(), size: 11 },
            boxWidth: 12, padding: 16,
          }
        }
      }
    }
  });
  el.dataset.canvasReady = 'true';
});
</script>
```

---

## Bubble chart (Chart.js)

**Use case:** Three-variable comparison with sales, margin and number of orders. Use a common area scale and show a legend with the source unit. Shows outliers and clusters across 3 dimensions at once.

**Max bubbles per dataset:** 12 (beyond that, labels and circles overlap).

```html
<!-- Requires Chart.js in <head> -->
<div style="width: 100%;">
  <canvas id="bubble-1" width="560" height="320"></canvas>
</div>
<script>
document.addEventListener('DOMContentLoaded', function() {
  function resolveColor(v) {
    const c = document.createElement('canvas'); c.width = c.height = 1;
    const x = c.getContext('2d'); x.fillStyle = v; x.fillRect(0,0,1,1);
    const [r,g,b] = x.getImageData(0,0,1,1).data;
    return { rgb: `rgb(${r},${g},${b})`, rgba: a => `rgba(${r},${g},${b},${a})` };
  }
  const root = getComputedStyle(document.documentElement);
  const c1 = resolveColor(root.getPropertyValue('--accent-1').trim());
  const c2 = resolveColor(root.getPropertyValue('--accent-2').trim());
  const tp = resolveColor(root.getPropertyValue('--text-primary').trim());
  const tm = resolveColor(root.getPropertyValue('--text-muted').trim());

  const point = (x, y, orders) => ({x, y, orders, r: Math.sqrt(orders / Math.PI)});
  const el = document.getElementById('bubble-1');
  new Chart(el, {
    type: 'bubble',
    data: {
      datasets: [
        {
          label: 'Service A',
          // Sales in USD millions, margin in percent, order count
          data: [point(2.4, 18, 900), point(4.1, 12, 400)],
          backgroundColor: c1.rgba(0.7), borderColor: c1.rgb, borderWidth: 2,
        },
        {
          label: 'Service B',
          data: [point(1.2, 28, 625), point(3.6, 9, 225)],
          backgroundColor: c2.rgba(0.7), borderColor: c2.rgb, borderWidth: 2,
        }
      ]
    },
    options: {
      animation: false,
      responsive: true,
      scales: {
        x: {
          title: { display: true, text: 'Sales (USD M)', color: tm.rgb, font: { family: root.getPropertyValue('--font-body').trim(), size: 11 } },
          ticks: { color: tm.rgb, font: { family: root.getPropertyValue('--font-body').trim(), size: 12 } },
          grid: { color: tm.rgba(0.15) },
        },
        y: {
          title: { display: true, text: 'Margin %', color: tm.rgb, font: { family: root.getPropertyValue('--font-body').trim(), size: 11 } },
          ticks: { color: tm.rgb, font: { family: root.getPropertyValue('--font-body').trim(), size: 12 } },
          grid: { color: tm.rgba(0.15) },
        }
      },
      plugins: {
        legend: {
          position: 'bottom',
          labels: { color: tp.rgb, font: { family: root.getPropertyValue('--font-body').trim(), size: 11 }, boxWidth: 12 }
        },
        tooltip: {
          callbacks: { label: ctx => `${ctx.dataset.label}: Sales USD ${ctx.raw.x}M · Margin ${ctx.raw.y}% · Orders ${ctx.raw.orders}` }
        }
      }
    }
  });
  el.dataset.canvasReady = 'true';
});
</script>
```

---

## Treemap (D3, SVG)

**Use case:** Hierarchical allocation where area encodes magnitude — more expressive than a donut when there are 6+ categories or when relative size matters more than exact angles.

**Max leaves:** 16. Beyond that, small cells become illegible.

```html
<!-- Requires D3 in <head> -->
<div id="treemap-1" style="width: 100%; aspect-ratio: 16 / 9;"></div>
<script>
document.addEventListener('DOMContentLoaded', function() {
  function resolveColor(v) {
    const c = document.createElement('canvas'); c.width = c.height = 1;
    const x = c.getContext('2d'); x.fillStyle = v; x.fillRect(0,0,1,1);
    const [r,g,b] = x.getImageData(0,0,1,1).data;
    return `rgb(${r},${g},${b})`;
  }
  const root = getComputedStyle(document.documentElement);
  const c1 = resolveColor(root.getPropertyValue('--accent-1').trim());
  const c2 = resolveColor(root.getPropertyValue('--accent-2').trim());
  const tp = root.getPropertyValue('--text-primary').trim();

  const data = {
    name: 'root',
    children: [
      { name: 'Payroll', value: 40 },
      { name: 'Materials', value: 25 },
      { name: 'Services',      value: 20 },
      { name: 'Rent', value: 15 },
    ]
  };

  const wrap = document.getElementById('treemap-1');
  const W = wrap.clientWidth || 640;
  const H = Math.round(W * 9 / 16);

  const colorScale = d3.scaleOrdinal()
    .range([1, .84, .68, .52, .36, .2].map(t =>
      d3.interpolateRgb(root.getPropertyValue('--canvas').trim(), c1)(t)));

  const hierarchy = d3.hierarchy(data).sum(d => d.value);
  d3.treemap().size([W, H]).padding(4).round(true)(hierarchy);

  const svg = d3.select(wrap).append('svg')
    .attr('width', W).attr('height', H).style('display', 'block');

  const cell = svg.selectAll('g')
    .data(hierarchy.leaves()).join('g')
    .attr('transform', d => `translate(${d.x0},${d.y0})`);

  cell.append('rect')
    .attr('width',  d => d.x1 - d.x0)
    .attr('height', d => d.y1 - d.y0)
    .attr('rx', 6)
    .attr('fill', d => colorScale(d.data.name))
    .attr('fill-opacity', 0.88);

  cell.filter(d => (d.x1 - d.x0) > 64 && (d.y1 - d.y0) > 40)
    .append('text')
    .attr('x', 12).attr('y', 28)
    .attr('fill', '#ffffff')
    .attr('font-family', root.getPropertyValue('--font-body').trim())
    .attr('font-weight', '700').attr('font-size', '13')
    .text(d => d.data.name);

  cell.filter(d => (d.x1 - d.x0) > 64 && (d.y1 - d.y0) > 56)
    .append('text')
    .attr('x', 12).attr('y', 50)
    .attr('fill', 'rgba(255,255,255,0.8)')
    .attr('font-family', root.getPropertyValue('--font-body').trim())
    .attr('font-size', '22')
    .text(d => `${d.data.value}%`);

  wrap.dataset.canvasReady = 'true';
});
</script>
```

---

## Arrow-flag horizontal bar

Horizontal bar where the right edge terminates in a chevron / flag holding the value. Replaces a separate value column.

Each row has a fixed label column on the left, then a track that **reserves padding-right room for the flag** so it never overflows the container at 100% values.

```html
<div class="aflag-list">
  <div class="aflag-row">
    <span class="aflag-label">West</span>
    <div class="aflag-track">
      <div class="aflag-bar" style="--pct: 90%;"><span class="aflag-flag">90%</span></div>
    </div>
  </div>
  <div class="aflag-row">
    <span class="aflag-label">BNB</span>
    <div class="aflag-track">
      <div class="aflag-bar" style="--pct: 72%; --shade: 75%;"><span class="aflag-flag">72%</span></div>
    </div>
  </div>
</div>

<style>
.aflag-list { display: flex; flex-direction: column; gap: 12px; }
.aflag-row { display: grid; grid-template-columns: 110px 1fr; gap: 16px; align-items: center; }
.aflag-label {
  font: 700 13px/1 var(--font-body);
  letter-spacing: 0.05em; text-transform: uppercase;
  color: var(--text-primary);
}
.aflag-track {
  position: relative;
  height: 22px;
  background: var(--elevated);
  border-radius: 4px;
  padding-right: 64px; /* reserves room for the flag */
}
.aflag-bar {
  position: relative;
  height: 100%; width: var(--pct);
  background: color-mix(in srgb, var(--accent-1) var(--shade, 100%), var(--canvas));
  border-radius: 4px 0 0 4px;
}
.aflag-flag {
  position: absolute; top: 50%; left: 100%;
  transform: translate(0, -50%);
  padding: 4px 14px 4px 10px;
  background: var(--accent-1); color: var(--on-accent);
  font: 700 12px/1 var(--font-body); letter-spacing: 0.04em;
  font-variant-numeric: tabular-nums;
  clip-path: polygon(0 0, calc(100% - 8px) 0, 100% 50%, calc(100% - 8px) 100%, 0 100%);
}
</style>
```

**Rules:**
- Flag chevron is always darkest accent (100%); bar shade can vary per row.
- Bar height: 18-24px. Flag height matches bar height.
- One flag per row, anchored to the bar's right edge.
- Track always has `padding-right` ≥ 56px to keep the flag inside the container at 100% bar values.

---

## Pyramid chart

Use `references/snippets/pyramid.md` for a conceptual hierarchy. State “Schematic, not to scale”. Place the names outside the tapered bands. Compare actual quantities with aligned bars instead of using a trapezoid's area as evidence.

## Wave chart

Use measured points from the line renderer for seasonal or cyclical series. A stylized sine wave is a schematic only. Label it “Illustrative cycle” and omit numerical peaks unless derived from observations. A Bézier control point is not generally on the curve. Use the actual path coordinates for any marker.

## Rainbow arc chart

Concentric half-arcs of varying length, each terminating in a labeled marker. Multi-category radial spread.

**Compute endpoints from sweep angle θ.** Each arc starts at the left horizontal (180°) and sweeps clockwise by its own angle. For an arc of radius `r` centered at `(cx, cy)` starting at `(cx − r, cy)`:

```
endX = cx − r · cos(θ)
endY = cy − r · sin(θ)
```

With `cx=200, cy=240` and sweep angles `180°, 150°, 120°, 90°, 60°` at radii `160, 140, 120, 100, 80`, the endpoints are:

| Arc | r | θ | end |
|---|---|---|---|
| A | 160 | 180° | (360, 240) |
| B | 140 | 150° | (321, 170) |
| C | 120 | 120° | (260, 136) |
| D | 100 | 90°  | (200, 140) |
| E | 80  | 60°  | (160, 171) |

```html
<svg class="rainbow-arc" viewBox="0 0 400 280" width="400" height="280">
  <!-- A: r=160, θ=180° -->
  <path d="M 40 240 A 160 160 0 0 1 360 240" fill="none"
        stroke="var(--accent-1)" stroke-width="14"/>
  <!-- B: r=140, θ=150° -->
  <path d="M 60 240 A 140 140 0 0 1 321 170" fill="none"
        stroke="color-mix(in srgb, var(--accent-1) 75%, var(--canvas))" stroke-width="14"/>
  <!-- C: r=120, θ=120° -->
  <path d="M 80 240 A 120 120 0 0 1 260 136" fill="none"
        stroke="color-mix(in srgb, var(--accent-1) 55%, var(--canvas))" stroke-width="14"/>
  <!-- D: r=100, θ=90° -->
  <path d="M 100 240 A 100 100 0 0 1 200 140" fill="none"
        stroke="color-mix(in srgb, var(--accent-1) 35%, var(--canvas))" stroke-width="14"/>
  <!-- E: r=80, θ=60° -->
  <path d="M 120 240 A 80 80 0 0 1 160 171" fill="none"
        stroke="color-mix(in srgb, var(--accent-1) 22%, var(--canvas))" stroke-width="14"/>

  <!-- terminal markers at each endpoint, same shade as their arc -->
  <g><circle cx="360" cy="240" r="14" fill="var(--accent-1)"/>
     <text x="360" y="245" text-anchor="middle" font-family="var(--font-body)"
           font-weight="700" font-size="13" fill="var(--on-accent)">A</text></g>
  <!-- … one per arc, fill matches the arc's stroke shade … -->
</svg>
```

**Rules:**
- 3-7 arcs. Fewer than 3 isn't worth this chart; more than 7 collides.
- Sort longest-to-shortest, outermost-to-innermost (or vice versa — pick one and stick to it).
- Always pair with a legend mapping marker letter → category name.
- Mono-accent shade ladder per the parts-of-a-whole rule. Marker fill matches its arc's stroke.
- Sweep angles must be ≤ 180° (large-arc-flag stays 0). If you need > 180°, switch to a full ring chart.

---

## Bullet bar (target vs actual)

Horizontal or vertical bar pair where a brighter "actual" fill sits inside a dim "target" track. Optional marker for goal threshold.

```html
<!-- Horizontal -->
<div class="bullet-row">
  <span class="bullet-label">Q1 Revenue</span>
  <div class="bullet-track">
    <div class="bullet-fill" style="width: 78%;"></div>
    <div class="bullet-marker" style="left: 90%;"></div>
  </div>
  <span class="bullet-value">78%</span>
</div>

<style>
.bullet-row { display: grid; grid-template-columns: 140px 1fr 60px; gap: 12px;
              align-items: center; margin-bottom: 10px; }
.bullet-label { font: 700 13px/1 var(--font-body); text-transform: uppercase;
                letter-spacing: 0.05em; color: var(--text-primary); }
.bullet-track { position: relative; height: 16px;
                background: color-mix(in srgb, var(--accent-1) 14%, var(--canvas));
                border-radius: 3px; overflow: hidden; }
.bullet-fill { height: 100%; background: var(--accent-1); border-radius: 3px 0 0 3px; }
.bullet-marker { position: absolute; top: -2px; bottom: -2px; width: 2px;
                 background: var(--text-primary); }
.bullet-value { font: 400 18px/1 var(--font-display); color: var(--accent-text, var(--text-primary));
                font-variant-numeric: tabular-nums; text-align: right; }
</style>
```

**Vertical variant:** swap `width` for `height` on `.bullet-fill`, rotate the grid into a column. Useful for dashboard panels with 4-8 KPIs in a row (like Image 3, BB).

**Rules:**
- Only two color stops: dim target track + bright actual fill. Never add a third.
- Marker (white tick) is optional and only shows when there's a *specific* goal threshold distinct from "100%".
- Cap at 8 bars per chart. More than 8 → use horizontal bar list.
