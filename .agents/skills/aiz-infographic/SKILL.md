---
name: aiz-infographic
description: Create and edit portable HTML infographics and checked PNGs from supplied data, documents or text. Use for visual reports, comparisons, diagrams, allocation breakdowns, process explainers, cheatsheets, social graphics and carousel pages. Also use for revisions, section extraction and re-export of existing infographics. Skip plain-text analysis, ordinary tables, advice, presentation decks and live dashboards unless a static visual is requested.
---

# Aiz Infographic V2.5

Deliver an editable HTML master and a verified PNG unless the brief asks for a draft, clean HTML, or another subset. Work from supplied evidence. Keep the skill's five layers. Templates suggest content, canvases own space, snippets organize information, elements draw it, and styles supply identity.

## Start with the requested outcome

1. Determine the reader, reading task, destination, required facts and explicit choices. For revisions read the existing HTML and identify locked content first.
2. **One-shot** when the brief is usable or the user requests speed. Pick sensible presentation defaults, omit unsupported optional sections and identify material omissions. A request to skip questions never supplies missing data. If a necessary fact is absent or conflicting, ask narrowly or produce an explicitly limited draft.
3. **Guided** when asked for recommendations or when direction is genuinely open. Offer two or three distinct reading paths in one selection. Use the host's available interaction controls or plain text. The local `references/_gallery.html` shows the four canvases. Open it only if useful and allowed.
4. Favor supplied data and local files. Fetch outside sources, remote assets, brand sites or benchmarks only when authorized. Never imply that a supplied number was independently verified. Do not post or publish.
5. For financial or numeric work read `references/finance.md`. For complex data use the two-pass review in `references/templates/_signals.md` **before** choosing the headline. A single supported insight can lead. For qualitative content choose a descriptive title and a clear sequence instead.

## Art direction before layout

For every new design, read `references/art-direction.md` before selecting a template. Preserve the Aiz identity across themes. Sketch the relationship first. A canvas is a placement aid, never a compulsory masthead, section stack or footer. For illustration-led, experimental or multi-direction requests read `references/illustration.md`. Plan distinct silhouettes before writing HTML. Embed the short direction record described there for each creative variant. Keep the existing data-aiz-version="2" runtime contract.

## Choose a composition

Read `references/composition.md` for routing, variants or competing choices. Explicit user constraints and valid data take priority over a template default. A user-specified canvas wins if it fits. If it cannot fit, explain the conflict and offer reflow, pagination or a different canvas. A named style wins over brand and topic recommendations.

Load only the matching files from `references/`. Do not read the entire library during generation.

| Task | Start with | Typical placement |
|---|---|---|
| Allocation, ownership or spending mix | `templates/allocation-breakdown.md` | Poster or dashboard |
| Organization directory, landscape or sector map | `templates/ecosystem-overview.md` | Bento or poster |
| Performance, funding, budgets or metrics | `templates/report.md` | Dashboard or editorial |
| Eligibility, grant or distribution process | `templates/distribution-guide.md` | Process and dates |
| Portfolio, holdings or product catalog | `templates/collection-showcase.md` | Grouped inventory |
| Outcome and evidence | `templates/case-study.md` | Editorial |
| Reference or pocket guide | `templates/cheatsheet.md` | Grouped reference |
| Concepts or mechanisms | `templates/concept-explainer.md` or `templates/how-it-works.md` | Poster with one centerpiece |
| Game strategy or systems | `templates/game-overview.md` or `templates/game-mechanics.md` | Overview or process |
| Comparison, sequence or other shape | Pick canvas + relevant `snippets/*.md` directly | Match the relationship |

1. For a custom composition use the nearest canvas as a sizing reference only. Read the selected `canvases/{bento-box,editorial,dashboard,poster}.md` and needed snippets. Read only the element references those components need. Use `elements/charts.md` for quantitative geometry and `elements/connectors.md` for exact diagram coordinates.
2. Use `styles/aizfographics-style.md` by default. Keep its dark surface, warm accent pair and strong display hierarchy. Use the selected style's variables and documented variations. See `references/brand-extraction.md` for reference matching and reusable brand profiles.
3. Use `references/compact-mode.md` for a short one-row brief, social page limits and carousels. Compact means fewer ideas, never hidden context or tiny labels.
4. Read `references/production.md` for output modes, sizing, scripts, checks and edits. The installed skill base is the directory containing this file. Resolve scripts from that directory, never from a guessed working directory.

## Authoring contract

- Write a new `output/<subject>.html` relative to the project. Preserve unrelated work and existing masters. Use a new variant file for alternatives. Maintain the subject's language, units, names and supplied qualifications.
- Use `<!doctype html>`, language, UTF-8, viewport, title, inline CSS and a single `<main class="infographic-canvas" data-aiz-version="2">`. Add the canvas class and stable `id` and `data-section-id` values to sections. Use the offline font profile or embedded approved fonts. No automatic external dependencies.
- For data use one `#aiz-data` JSON record, visible `data-source` attribution, bound `data-fact` labels and `data-chart` figures. Review claim wording against the source. Never draw guessed proportions, silently fill missing values, invent an event date, extrapolate causality, or force partial holdings to 100%.
- One primary reading path. Prefer short headings and one idea per caption. Remove redundant panels before reducing size. Keep units, period, source and limitations legible. No emoji, fake statistics, boxed icons or em/en dashes in generated copy. Use inline SVG for local icons. Use 4px spacing increments for layout, never quantize chart geometry.
- Use at least 11 CSS px after transformation, preferably 14px or larger. Target 4.5:1 normal and 3:1 large text contrast. Do not depend on color or hover alone. Use keyboard controls, readable legends and an accessible name on each graphic.
- `scripts/inject.py` adds the packaged responsive, chart, viewer and optional creator assets. Do not duplicate their logic. Older `.canvas` documents remain eligible for limited visual checks. Preserve their original and upgrade a copy.
- Do not silently overwrite an existing approved work, export an unreviewed graphic as final or weaken a critical check. Preserve locked sections and use `--baseline` during revisions.

## Verify and deliver

1. Inject, check the intended sizes and export with the packaged scripts. For responsive work include a 390px check. The exporter checks the same page it captures. Exact sizes are final bitmap pixels. Details in `references/production.md`.
2. Inspect the exported PNG at full size and intended display size. Check reading order, truthful scales, connector endpoints, readability, branding, crowded or blank regions and exact dimensions. Re-run checks after each repair. After two unsuccessful layout repair passes keep a labeled draft and report the remaining issue. Never declare a failed final verified.
3. For creative comparisons run `python "BASE/scripts/diversity.py" output/a.html output/b.html` on all variants together. Resolve repeated structures and compare actual previews at thumbnail scale. Skip forced variation across a deliberately consistent series.
4. Deliver paths, actual dimensions, material assumptions, any warnings and verification limits. If no Playwright is available, use `references/infographic-web-based.md` and identify limited review. Do not assume a particular host has file pickers or supports follow-up.
5. Offer extras only when relevant. For requested standalone pages use `references/_standalone-extraction.md`. For requested social drafts use `references/social-media-copy.md`. For a requested insight companion use `references/templates/_signals.md`. An automated caller may explicitly enable these. Do not append promotions or force another question.
