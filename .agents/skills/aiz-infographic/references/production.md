# Production and review

Use absolute paths to the skill's scripts, substituting the actual installation directory for BASE. The project owns output. Work on a new path when preserving an existing version. Injection edits the named file in place. Never run on unrelated HTML.

## Commands

```sh
python "BASE/scripts/inject.py" output/brief.html
python "BASE/scripts/check.py" output/brief.html --offline --json
python "BASE/scripts/check.py" output/brief.html --width 390
python "BASE/scripts/export.py" output/brief.html --offline
```

By default flow output uses a 1920px browser and captures the actual root at 2×. A narrower maximum width produces a smaller bitmap. Exact output uses final pixels at 1× unless specified.

```sh
python "BASE/scripts/export.py" output/brief.html --size 1080x1350 --out output/portrait
python "BASE/scripts/pack.py" output/page-1.html output/page-2.html --size 1080x1350 --size 1080x1080 --out output/review-pack
```

The pack takes already authored pages in reading order. Author a single master, then group evidence into separate standalone HTML files if a carousel is requested. Repeat context and the relevant sources on each page. Preserve the union of required facts across the set. A pack directory must be new. A manifest is written only on completion. Review every page. For large type test `--scale 2` with exact sizes, allowing for half the logical dimensions. If the content cannot fit, use fewer sections per page. Never crop.

## HTML modes and assets

- Portable by default. Inline approved local images, licensed fonts, icons and dependencies or choose the style's system stack with `data-font-fallback` on the root. Set `--system-body` and `--system-display` on the root or inherit them from the style. State substitutions. Avoid local-file dependencies for a single-file deliverable. Open a copy in an empty directory with network disabled to confirm portability.
- Use `--linked` only for an explicitly authorized linked file and approved external resources. Disclose dependencies. Do not include an outside script, external image or font link in portable mode. Prefer a local static SVG or table when a specialized library is unavailable.
- Use `inject.py --no-creator-tools` on a new copy for public or embed-ready output. Use `--strip` only for intentional removal of injected features. For locked content mark the original section with `data-locked` and stable IDs, keep an immutable baseline copy, then pass `--baseline output/original.html` to both check and export. The check compares rendered markup. Also visually compare styling and relevant sources.
- Edits to ordinary text use the browser toolbar. For linked facts, recalculate and regenerate. See `references/creator-tools.md` and `references/viewer-features.md`. Review old HTML before upgrading, especially duplicate chart scripts and external links.

## Quality gates

1. Validate direct facts, source references, calculations and relationships. Flag author uncertainty. Programmatic checks do not verify the truth of a source, prose semantics, or a claim that has no binding.
2. Run the checker at the target, at 390px for responsive output and at intermediate widths for complex grids. Resolve hard failures. `--allow single-sided-border` applies only to documented style conventions such as corporate, editorial, obsidian-ledger or signal. `--max-fonts 3` is appropriate for the documented three-family hermes and scrapbook treatments. Never exempt data or required content.
3. Export uses the same prepared page for verification and capture. Check the actual bitmap dimensions. Read all warnings. No Playwright means limited review using the browser fallback, never an automated pass.
4. Open the PNG. Confirm a clear first read, faithful colors and readable text, baseline and proportional marks, diagram joins, no overlap, complete attribution and correct page order. Inspect the final display width. Report any remaining limitations.

Verified status requires successful applicable checks and actual visual review. Unresolved failures stay drafts. A legacy document without bindings can receive only limited data review. The on-disk HTML and the explicitly selected export settings are the source for regeneration.
