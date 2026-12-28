# Evidence-backed insights

## Before composition

Use this review for a quantitative brief, a research finding or a requested companion. A definition or ordinary guide can proceed without a derived finding.

1. Draft candidates from the supplied data. For each, record the proposed wording, source IDs, relevant rows, period, scope and units. For a calculation include the operation and its input IDs. For a comparison identify the common baseline and peer set. For an explanation identify what directly supports the mechanism. An association alone cannot establish cause.
2. Independently reconstruct each candidate from the sources. Recompute from unrounded quantities and check labels, coverage, currency, dates, scale, denominator and scenario. Read `references/finance.md` for financial work. Keep only statements whose full meaning survives the check. If two sources conflict, identify both and withhold the disputed claim. Keep estimates, forecasts and illustrations explicitly qualified.
3. Choose by relevance to the reader, strength of evidence and magnitude. A single supported insight can lead the main graphic. Otherwise use a descriptive heading. Keep counterevidence and important limitations. Never remove a qualifier to fit a title.
4. Bind the chosen finding to the same data as the chart, table and caption. Re-evaluate the wording after edits. A change of sign, scope or period can invalidate an otherwise correct sentence.

## Companion sheet

Produce only on explicit request or caller opt-in. Require at least three distinct supported findings. If fewer qualify, explain the shortfall and reuse valid findings in the main graphic as appropriate. Never fill gaps with invented comparisons. Use supplied benchmarks or explicitly authorized research, including a precise locator and date for each source.

## Canvas

Use a grouped `bento-box` in the `cheatsheet` insight variant. Inherit the parent's style, output constraints, source labels and editing policy. Respect the requested reading size.

## Snippets

One `grid-cards` group per available lens. Group by calculation, comparison or documented explanation. Use at most three findings per group and nine in total. Skip empty groups. Stack cards on a phone.

## Required elements

`text.md`, `layout.md` and the fact bindings in `charts.md`. Each card needs a short claim, a visible calculation or comparison, and a meaningful source locator. Reuse stable IDs and include the transitive inputs in the sheet's own data block. Decorative icons and repeated headline metrics add no evidence.

```html
<section id="finding-share" data-section-id="finding-share" class="section signal-card">
  <h2>Training share</h2>
  <p>Training accounted for <span data-fact="training-share">10%</span> of costs.</p>
  <p>Training expense divided by total costs.</p>
  <p data-source="budget">Illustrative budget, expenses table, training row</p>
</section>
```

Use the main validation and export path for `<name>-signals.html` and its PNG. If merging is requested, create `<name>-merged.html`, reuse the existing fact IDs, resolve section-ID collisions and recheck all outputs. Preserve the parent unless separately authorized to replace it.
