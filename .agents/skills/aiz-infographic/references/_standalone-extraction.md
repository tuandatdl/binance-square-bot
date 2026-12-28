# Extract sections on request

Use the reviewed HTML as the source. Resolve requests by section name or stable ID. When selection is ambiguous, present available section titles once. A request to extract all sections includes all content sections. Treat headers, legends and sources as shared context unless requested separately.

## Preserve the section

Use unique matching `id` and `data-section-id` attributes on the original blocks at authoring time. The editor does not assign them. If a legacy page lacks IDs, map each selected section in a new draft and leave the master intact. Use safe filename slugs and distinct destinations.

For each selected section, write `output/<subject>-<section>.html` with its own V2 root. Preserve the parent style, width, font policy, chart data, locks, units, labels, notes, legends and public attribution. Promote the section title to the lead heading. Include the parent's title as an eyebrow when useful. Preserve all supporting calculations and source references needed to verify the displayed facts. Do not copy private source material or irrelevant hidden content.

Preserve wording and geometry inside locked sections. If the requested destination cannot contain them, state the conflict. Keep sections complete. A shortened version is a separate request.

## Validate each output

Use the same runtime as the parent. From the skill directory, with a new draft and an unused output name, run the following for editable output. Add `--no-creator-tools` to the injection command for a clean page.

```sh
python scripts/inject.py output/review-allocation.html
python scripts/check.py output/review-allocation.html
python scripts/export.py output/review-allocation.html
```

Check the output against the original section, including all factual IDs and visible evidence. Inspect any warnings and the actual PNG. In a single recap list generated HTML and PNG paths, sizes and verification status. Keep the master unchanged.
