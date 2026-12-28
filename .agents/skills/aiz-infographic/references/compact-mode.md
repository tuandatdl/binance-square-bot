# Compact graphics, exact sizes and carousels

Use a compact layout on request for a short graphic, a single row or at most three findings. An explicit layout, style, destination or locked section takes priority. Use a descriptive title when the data supports no headline insight.

## Compact layout

One main finding, up to three short supporting items, a source and necessary context. Aim for 50 words and under 12 words per item where possible. Retain dates, units, scope and qualifications even when they take more room. A single chart may replace the cards. Prefer the selected style or the Aiz default. Use a contrasting style only on request.

```html
<main class="infographic-canvas compact" data-aiz-version="2" data-font-fallback>
  <h1 class="compact-hook" id="headline" data-section-id="headline">Sales by region</h1>
  <div class="compact-row">
    <section class="compact-card" id="north" data-section-id="north">
      <h2>North</h2><p>New accounts led growth.</p>
    </section>
    <section class="compact-card" id="south" data-section-id="south">
      <h2>South</h2><p>Renewals remained steady.</p>
    </section>
  </div>
  <footer class="compact-source" id="source" data-section-id="source">Illustrative regional report, Q2</footer>
</main>
```

```css
.infographic-canvas.compact {
  display: flex;
  flex-direction: column;
  max-width: 1080px;
  padding: var(--pad-container);
  gap: var(--gap-section);
}
.compact-hook { margin: 0; font: 700 48px/1.12 var(--font-display); }
.compact-source { align-self: flex-end; }
```

Use the selected style's CSS before this layout. Inject the shared responsive asset. The grid stacks on phones. A strict single-row output requires enough width to read every label. Recompose into one statement with supporting numbers or ask which constraint to change when space is insufficient.

## Exact-size and social graphics

| Requested format | Example final PNG pixels | Reading task |
|---|---|---|
| Square | 1080 × 1080 | One metric and its context |
| Portrait | 1080 × 1350 or 1080 × 1440 | Headline, visual, key and source |
| Vertical | 1080 × 1920 | Sequence or annotated subject |
| Landscape | 1920 × 1080 | Side-by-side comparison |

These are design choices. Honor other requested dimensions. Use the export guide's exact-size controls for final bitmap pixels. A width-only brief remains content-driven. When a 1080px image will display at 390px, a 14px reading target needs about 39 bitmap pixels of type. Check a downscaled preview in addition to the reflowing HTML. Do not fit a desktop layout by shrinking the page. A size failure requires reflow, another page or an approved reduction.

## Multi-format output and carousel

Use the full reviewed HTML as the master. For a requested pack, record a list of formats and produce one companion per size from the same fact IDs and public sources. Group a requested carousel by the reader's questions. An example sequence is the finding, a comparable breakdown and a reconciliation or limitation. Omit empty pages.

- Keep the headline scope, time period, units, page number and source on each applicable page. Keep labels, legends and notes attached to the supporting visual.
- Use one standalone V2 canvas for each page, with a `.carousel-page` wrapper inside it. Give the wrapper a stable unique section ID and preserve original IDs for nested sections. Use ordinal filenames such as `review-01.html` and `review-01.png`. A master preview may stack the wrappers in reading order.
- Validate each page's evidence and its dependencies. Check the union of page facts against the master. Preserve all facts unless the user asks for an abridgment. Avoid double counting repeated context.
- Inject, check and export every file per the PNG guide. Verify all images have identical requested dimensions, no clipped content and a consistent public source. List local deliverables. Sharing is a separate action.

From the skill directory, for example, use the following on two already reviewed page files and a new destination.

```sh
python scripts/pack.py output/review-01.html output/review-02.html --size 1080x1350 --size 1080x1080 --scale 2 --out output/new-pack
```

With a scale of 2 these sizes use 540 × 675 and 540 × 540 CSS pixels. Prefer this setting for mobile when both layouts fit. Confirm the full-size PNG and downscaled preview for each size.
