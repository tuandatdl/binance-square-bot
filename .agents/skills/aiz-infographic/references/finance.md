# Evidence, finance and data bindings

Use this for any data-bearing graphic. Keep the subject's own vocabulary and definitions. Distinguish an organization, a portfolio, an instrument and a program. Only ask for a ticker, account, funding event, vesting term or distribution mechanism if the brief needs it.

## Evidence review

1. List supplied facts with source location, metric definition, period or as-of date, unit, currency, scale, scope and actual/budget/forecast status as relevant. Separate illustrative, estimated and reported data. Use a short public citation. Exclude private documents, local paths and unnecessary raw information from shared HTML.
2. Identify allowed comparisons. Match durations, accounting basis, coverage and currency. Separate period-end balances from flows. Never sum balances across months or convert nominal currencies without a supplied conversion rate and date. Label differing periods and scenarios.
3. Choose useful findings. Recompute each derived figure independently and inspect direction and materiality. A lower expense and a lower revenue have different meanings. Track favorable, adverse or neutral separately from up/down. If unknown use neutral. A correlation or a sequence of events alone cannot support a causal claim.
4. Preserve explicit source conflicts. Ask only for information that changes the answer. If a number is rounded, never change the raw source to produce a neat total. Present independent bars and state the residual when precision prevents reconciliation. In a timeline distinguish scheduled changes from events that actually occurred.
5. For a decline from 20% to 15%, the difference is −5 percentage points. The relative change is −25%. Give absolute changes for zero or sign-changing baselines. Show the unit, sign, comparison basis and time period with any headline delta.

## Bind the evidence

Place one script with ID `aiz-data` outside the canvas and before the injected runtime. Serialize as JSON and escape literal less-than signs as `\u003c`. Use stable IDs beginning with a letter. Keep numeric values as decimal strings without commas or currency symbols. Use JSON null for unavailable observations. Empty strings are invalid. Do not mix number and string conventions.

```html
<main class="infographic-canvas" data-aiz-version="2" data-font-fallback>
  <section id="mix" data-section-id="mix">
    <h1 data-claim="lead">Operations account for 60% of spending</h1>
    <figure data-chart="segmented" data-ids="operations,investment"
      data-labels="Operations,Investment" aria-label="Annual spending mix"></figure>
  </section>
  <footer data-source="budget">Illustrative annual budget, schedule A</footer>
</main>
<script type="application/json" id="aiz-data">
{
  "version": 2,
  "sources": {"budget":{"label":"Illustrative budget","locator":"Schedule A"}},
  "facts": {
    "operations":{"value":"60","unit":"%","source":"budget"},
    "investment":{"value":"40","unit":"%","source":"budget"}
  },
  "groups":[{"id":"spending","kind":"whole","members":["operations","investment"]}],
  "claims":{"lead":{"text":"Operations account for 60% of spending","facts":["operations"]}}
}
</script>
```

- A source needs a human-readable `label`, a specific `locator` and a visible `data-source="id"` citation. For supplied text use a field or table name. Add date/version details to the label where applicable. A website domain alone is inadequate.
- A fact needs `value`, `unit` and either `source` or `op` and `inputs`. Include `currency`, `scale`, `basis`, `duration`, `scope`, `scenario` and `period` where applicable. Use consistent spellings across comparable facts. Prefer one clear unit such as `USD thousands`. The checker compares recorded metadata. It cannot infer missing dimensions or verify source authenticity.
- Bind every repeated value with `<span data-fact="operations">60%</span>`. Use `data-calc` equivalently for derived values. Add `prefix`, `suffix`, `grouping` or integer `precision` to the fact for consistent display. Percent and pp units append automatically. Suffix overrides these. Provide explicit unit context for other quantities. Never round a nonzero amount to zero.
- For a derived figure record its expected result. The validator recomputes it. Example `{"op":"change","inputs":["current","prior"],"value":"20","unit":"%"}`. Available operations are `sum`, `difference` (first less second), `change` (current versus previous as percent), `share` (first as percent of second) and `ratio`. Inputs need compatible units. For a share, sum or ratio spanning periods or scenarios, add a meaningful `comparison` description only if the comparison is valid. For non-terminating results specify precision. Apply rounding at presentation boundaries. Never execute arbitrary formula strings.
- Bind factual headlines with `data-claim` and a matching claim with exact `text` and supporting `facts` IDs. Put each actual numeric value inside a nested bound span so stale values cannot pass as prose. A causal claim also needs `kind` of `causal` and a source ID in `evidence`. Review semantics independently. The validator checks references and literal agreement, not truth or causal inference.
- Declare `whole` groups only for complete non-overlapping categories. Percentages default to total 100. Amounts require an explicit numeric `total`. A `bridge` lists opening, signed movements and closing in that order. Use `rates`, `partial`, `overlap`, `gross` or `net` for non-additive observations as appropriate. These are never forced into a 100% split.
- A financial edit updates the source record, derived facts, claim text, repeated labels and chart inputs together. If separately supplied totals conflict, do not overwrite the original. Rebuild and revalidate the candidate. See `evals/finance_example.py` for a working programmatic example.

## Finance recipe selector

| Reading task | Recommended composition | Required distinction |
|---|---|---|
| Budget and capital allocation | Segmented bar or ranked spending table | Complete budget versus selected lines |
| Financial performance | Quarter table, headline and signed variance | Actual, budget and forecast |
| Ownership and concentration | Sorted class weights and top-holder summary | Disjoint interests, voting rights and denominator |
| Cash flow and funding movements | Waterfall | Opening + signed movements = closing |
| Peer comparison | Aligned tables and common-scale small multiples | Comparable measurement definitions and period |
| Capital structure and dilution | Before/after ownership table | Outstanding versus assumed future shares |
| Maturity and payments | Dated ladder and event list | Due, vested, issued and settled are distinct |
| Portfolio exposure | Holdings catalog with ranked weights | Overlap, gross and net exposure |
| Revenue mix and cost drivers | Contribution bridge | Signed effects, residual and double counting |
| Financing and valuation | Dated transaction timeline | Capital raised versus implied valuation |
| Returns and yield | Period comparison and fee breakdown | Income, price change, fees and annualization assumptions |
| Liquidity and coverage | Matched balance and obligation bars | Eligible assets and liabilities counted |
| Risk and sensitivity | Scenario matrix | Explicit assumptions, no invented probabilities |
| Governance | Voting and control table | Economic interest versus votes |
| Business or investment thesis | Editorial evidence, risks and counterevidence | Claims, observations and assumptions |

For ordinary product, education and non-financial topics skip finance-specific fields entirely. Use the same evidence discipline when quantitative comparisons are present.
