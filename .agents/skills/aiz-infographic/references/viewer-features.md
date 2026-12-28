# Viewer Features

Interactive touches that stay in the delivered HTML: hover tooltips, animated counters, scroll reveals, expandable sections. The PNG exporter freezes all of them in their final state.

**Do not write the CSS or JS by hand.** It lives in `assets/viewer-features.html` and is inserted by `scripts/inject.py` (see `references/creator-tools.md`). Your job is only the markup below.

## 1. Animated counters

Add `data-counter-to` to any element whose text is a number. The text content is the final value, written exactly as it should read. Prefix, suffix, separators and decimals are preserved.

```html
<div class="big-number-value" data-counter-to>$28.4B</div>
<div class="kpi-value" data-counter-to>1,000,000,000</div>
<div class="kpi-value" data-counter-to>340%</div>
```

Use on every KPI. Skip for ranges ("3-6 mo") and for text that is not one number.

## 2. Scroll reveals

Automatic. Every `.section` and `.bento-card` fades in as it enters the viewport. Nothing to add. Content stays visible if scripting is blocked.

## 3. Hover tooltips

For chart segments, an SVG `<title>` is enough:

```html
<g class="chart-segment">
  <circle cx="100" cy="100" r="80" />
  <title>Operations, 40% of budget</title>
</g>
```

For KPI cards and timeline nodes, add `data-tip` and a `.tooltip` child:

```html
<div class="kpi-card" data-tip>
  ...
  <span class="tooltip">Source, method, exact value.</span>
</div>
```

Tooltips only on charts and KPIs. They are never visible in the PNG.

## 4. Expandable sections

For dense cheatsheets and long reports:

```html
<section class="section expandable" data-expanded="true">
  <div class="section-header">
    <h2 class="section-title">Allocation detail</h2>
    <span class="expand-indicator"><i class="ph-bold ph-caret-down"></i></span>
  </div>
  <div class="section-body">
    <!-- content -->
  </div>
</section>
```

The click handler is provided. The exporter opens every expandable before capture.



Reduced motion disables reveals and counters. Keep critical data visible without hover. Generate light mode only when the selected style supplies an accessible palette.
