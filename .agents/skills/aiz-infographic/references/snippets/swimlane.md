# Swimlane Snippet

Process broken across multiple actors / systems. Horizontal lanes, one actor per lane, time flowing left → right. Use when handoffs matter as much as the steps.

## When to use

- Multi-party transfers (requester, reviewer, treasury)
- Cross-functional processes (product → design → eng → QA → release)
- Request/response choreographies
- Payment processing across departments

## When NOT to use

- Linear single-actor → use `process-flow`.
- Branching trees → use `flowchart`.
- Events without actors → use `timeline`/`roadmap`.
- > 6 lanes → split per-phase.

## Slot fit

| Canvas | Slot | Notes |
|---|---|---|
| poster | centerpiece | Best — swimlanes need wide horizontal space |
| bento-box | card-wide (`1/-1`) | Compact 3-4 lane swimlane, full-bleed |
| dashboard | panel-full (w-12) | Process across the panel |

## Required elements

`connectors.md` (arrows + masked labels mandatory), `text.md`, `layout.md`, `decorative.md`, `icons.md`. Optional `data-widgets.md`, `annotation.md`.

## HTML pattern

Use the same table grid for headers and time cells. A handoff names the item passed, with its receiving step. This example uses a CSS leader in the same column so alignment survives edits. For diagonal transfers, measure the cell edges per `references/elements/connectors.md`. Repeat the payload in text if an arrow is omitted.

```html
<div class="lane-wrap">
  <table class="swimlane">
    <caption>Invoice approval</caption>
    <thead><tr><th scope="col">Actor</th><th scope="col">Submit</th><th scope="col">Check</th><th scope="col">Pay</th></tr></thead>
    <tbody>
      <tr><th scope="row">Requester</th><td>01 Submit</td><td>Invoice</td><td></td></tr>
      <tr><th scope="row">Reviewer</th><td></td><td class="handoff role-focal">02 Check invoice</td><td>Approval</td></tr>
      <tr><th scope="row">Treasury</th><td></td><td></td><td class="handoff">03 Pay on approval</td></tr>
    </tbody>
  </table>
</div>
<style>
.swimlane { width:100%; table-layout:fixed; border-spacing: 8px 24px; }
.swimlane td, .swimlane th { font: 500 14px/1.4 var(--font-body); text-align:left; overflow-wrap:anywhere; }
.swimlane td:not(:empty) { position:relative; padding:12px; background:var(--panel); }
.swimlane .handoff::before, .swimlane .handoff::after {
  content:""; position:absolute; left:50%; transform:translateX(-50%);
}
.swimlane .handoff::before { width:2px; height:16px; top:-24px; background:var(--text-secondary); }
.swimlane .handoff::after { top:-8px; border: 6px solid transparent; border-top: 8px solid var(--text-secondary); }
</style>
```

For narrow slots, render the same handoffs in chronological order as an ordered list with actor, action and transferred item per row. Do not shrink the table to fit if actor names wrap excessively.

## Composition rules

- Apply `.role-focal` to the **single** step representing the highest-coupling/risk handoff. Never two focals.
- Handoff arrows cross lane boundaries only. Arrows inside a lane are redundant with column order.
- Every handoff arrow is labeled with the payload ("INVOICE", "APPROVAL"), not the action. Use the source cell label or mask any label placed on the connector per `connectors.md`.
- External actors (banks or third-party services) use `.role-external` (dashed border).
- Lane order = call order. First actor at the top.
- Density budget: ≤ 6 lanes, ≤ 8 time columns, ≤ 12 populated cells.
- Keep spacing on the 4px grid. Arrow endpoints land on cell edges.

## Anti-patterns

- Two actors in one lane → use `flowchart`.
- Drawing arrows between every time-adjacent cell — only actual handoffs get arrows.
- Encoding meaning in arrow color (all handoffs use the same accent at 60%).
- Omitting the actor column — without left-hand labels it's just a confusing flowchart.
