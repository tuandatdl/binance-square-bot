# Flowchart Snippet

Branching decision paths or state machines. Unlike `process-flow` (strict sequence), flowchart supports branches, loops, conditionals.

## When to use

- Decision tree ("is this eligible? → if X then Y else Z")
- State machine (idle → active → locked → claimable)
- Conditional processing logic
- Routing logic (request → router → A or B or C)

## Slot fit

| Canvas | Slot | Notes |
|---|---|---|
| poster | centerpiece | Best fit — flowcharts demand space for branches |
| bento-box | card-wide (`1/-1`) | Compact 5-8 node flowchart |

## Required elements

`connectors.md` (straight + curved arrows), `text.md`, `layout.md`, `decorative.md`, `icons.md`.

## Node types

| Shape | Meaning | Class |
|---|---|---|
| Rounded rect | Process step | `.fc-step` |
| Diamond | Decision | `.fc-decision` |
| Rounded pill | Start / end | `.fc-terminal` |
| Rectangle with side bars | Input / output data | `.fc-io` |

## HTML pattern

For a compact binary decision, one SVG places each edge in the same coordinates as its nodes. Give every exit a visible label. This diagram is illustrative.

```html
<svg viewBox="0 0 480 240" role="img" aria-label="If complete approve, otherwise return"
     style="display:block;width:100%;max-width:640px" font-family="var(--font-body)" font-size="24"
     fill="var(--text-primary)" text-anchor="middle">
  <defs><marker id="decision-tip" markerWidth="8" markerHeight="8" refX="8" refY="4" orient="auto">
    <path d="M0 0L8 4L0 8Z" fill="var(--text-secondary)"/>
  </marker></defs>
  <g stroke="var(--accent-1)" fill="var(--panel)">
    <path d="M240 4L416 36L240 68L64 36Z"/>
    <rect x="8" y="176" width="192" height="56" rx="8"/>
    <rect x="280" y="176" width="192" height="56" rx="8"/>
  </g>
  <g stroke="var(--text-secondary)" stroke-width="2" fill="none" marker-end="url(#decision-tip)">
    <path d="M240 68V96H104V176"/><path d="M240 68V96H376V176"/>
  </g>
  <text x="240" y="44">Complete?</text>
  <text x="152" y="144">Yes</text><text x="332" y="144">No</text>
  <text x="104" y="212">Approve</text><text x="376" y="212">Return</text>
</svg>
```

For longer labels or a slot under 240 CSS px, use an accessible branch list. For multi-branch HTML diagrams follow `references/elements/connectors.md` and remeasure after edits.

## Composition rules

- Top-to-bottom or left-to-right. Pick one direction.
- Label every branch — both paths off a decision need labels (Yes/No, Pass/Fail).
- Show merge points with explicit converging arrows.
- 5-12 nodes ideal. Beyond → split into sub-flows.
- Loops use a distinct arrow style (dashed or curved).
- Pixel-lock geometry — see `references/elements/connectors.md` §Pixel-locked sections. Arrow endpoints land on cell edges.

## Anti-patterns

- 15+ nodes in one flowchart — split.
- All nodes the same shape — shape carries semantic meaning.
- Flowchart when the real shape is a tree (use `hierarchical`) or sequence (use `process-flow`).
- "IF"/"THEN" text labels to explain logic — the diamond + branch labels do that work.
