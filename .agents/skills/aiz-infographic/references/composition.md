# Choose the reading path

A template defines content. It must not override a specified canvas, a measured fact or a necessary format. Use the user's language. For guided work offer concise options phrased around what readers will learn.

## Start with a silhouette

Use references/art-direction.md first. For experimental work the following table identifies what evidence to include. It does not prescribe a page grid. Prefer a single organized scene, integrated typography or annotated object when it explains the relationship. Use the standard slots only where they help. For a brand series reuse the palette and type rhythm without automatically repeating the page skeleton.

## Select the dominant relationship

| What a reader needs | First direction | Secondary option |
|---|---|---|
| Understand the change | Editorial finding, evidence, qualifications | Dashboard variance table |
| Review several measures | Dashboard with aligned scales | Bento with a dominant exception |
| See how a system works | Poster plus one annotated visual | Editorial with small inline figure |
| Compare options | Split composition, shared criteria and units | Dashboard small multiples |
| See where resources go | Poster with a proportional distribution | Sorted table for partial lists |
| Locate players | Bento directory by category | Network only with supplied links |
| Follow a sequence | Timeline or step connector | Swimlanes if participants change |
| Make a conditional decision | Flowchart with labeled branches | Compact ordered rules |
| Explain a single object | Anatomical poster with leaders | Editorial profile |
| Read a research story | Editorial with a lead finding | Two or more coordinated pages |

Before generating, settle on one focal point, a visual encoding, a reading sequence and an output size. Each supporting section should add evidence, a useful comparison or context. Repeated cards are appropriate for peers. Avoid repeating a headline number across a row and again in a chart unless the repetition improves decoding. Do not invent KPIs to fill empty slots.

## Placement

Use the selected canvas's Slots table for allowed placement and the snippet's density cap for content. Canvas slot width is authoritative. When a requested combination overflows, recompose at a readable scale. Use `references/elements/connectors.md` for node diagrams. Never place cross-card arrows on a fluid grid. Prefer real diagrams, illustrations, charts and annotated objects when structure carries meaning.

| Canvas | Working width in CSS pixels | Narrow fallback |
|---|---:|---|
| bento-box | 1920, wide grid minimum 1440 | Reflow in reading order, two columns then one |
| dashboard | 1920 | Fewer widgets per row and aligned comparison series |
| editorial | 1280 | Move sidebar content below its related text |
| poster | 1600 landscape, 1920 wide | Centerpiece first, support beneath, or split the diagram |

Use the bundled CSS with the reference class names. For an exact bitmap, derive the logical dimensions from size and scale. Do not squeeze a desktop layout into a phone graphic. A narrow table can use a labeled scrolling region in HTML. PNGs must show every required value at once or across complete pages.

## Art direction and variants

For a request for variants, hold the fact set, definitions and audience constant. Produce distinct previews or alternative HTML files. Example for the same quarterly results

1. **Executive narrative** uses a finding as headline and explains a change with a waterfall.
2. **Operating review** aligns actuals, targets and variances, then highlights the largest deviation.
3. **Mobile story** opens with one result, follows with the bridge, and closes with the budget context.

Show the user what each option emphasizes. A different color pair alone is not a new composition. Preserve locks across revisions. Limit section extraction to the requested content and carry over sources, labels, units and caveats.

## Styles and brands

Explicit style or supplied reference first. Match a primary brand using its dedicated file when applicable. Use neutral styling for multi-brand comparisons unless directed. Available brand styles include `openclaw`, `hermes`, `openai-dark`, `grok-dark`, `vercel-dark`, `claude-light`, `oakmont` and `standard-reserve`. Never infer a brand from generic finance language.

For a reader-facing report try `corporate`, `editorial` or `ash`. For a systems explanation try `blueprint` or `chalkboard`. For a social summary try `glassmorphism`. For operational displays try `signal`, `terminal` or `forge`. Default to `aizfographics-style`. Match references through `references/brand-extraction.md`. Review a new style against `references/styles/_custom-template.md` before reuse.
