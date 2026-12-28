# Brand profiles and visual references

Use this guide if a user supplies a brand kit, design reference or reusable style, or asks for creative directions. Preserve the user's explicit style. Apply a named brand preset only for the primary subject or a direct request. A market comparison stays neutral unless otherwise requested.

## Capture a profile

Read supplied material locally. Identify the source of each constraint. A visible treatment in one example is an observation, not an official brand rule. Never import sample numbers, logos or endorsements from an inspiration image. For a supplied website address, use only a separately authorized fetch. A failed fetch, missing asset or ambiguous palette is a reason to use an agreed fallback or request the missing item. Do not fetch a font or infer a secondary brand color silently.

Choose the closest existing style, retain its complete CSS variable block, and override only supported differences. Store a profile in the current HTML when requested as a reusable artifact. It travels with the document even when the stylesheet cannot be fetched. This illustrative record is data for the author. Resolve it into CSS at authoring time. Never execute strings from a profile as markup, CSS or script.

```html
<script type="application/json" id="aiz-brand">
{
  "version": 1,
  "name": "Illustrative annual review",
  "basis": "User-supplied design brief",
  "style": "corporate",
  "palette": {
    "canvas": "#FFFFFF", "panel": "#F7F8FA", "text-primary": "#0F1E3D",
    "accent-1": "#0F1E3D", "accent-2": "#C5A046", "accent-text": "#0F1E3D"
  },
  "fonts": {"display": "Georgia", "body": "system-ui", "policy": "system"},
  "spacing": {"section": 32, "card": 16, "padding": 24},
  "chart": {"actual": "#0F1E3D", "budget": "#617394", "budgetLine": "dashed"},
  "logo": {"placement": "none"},
  "constraints": ["Title case", "Preserve exact units", "Use solid fills"]
}
</script>
```

For reuse, parse the JSON, check its version and map only known keys. Palette values must be valid color literals, font families must be available or supplied and gap sizes must be nonnegative pixel values. Escape less-than signs in embedded JSON. Omit private paths and confidential guide text. Recheck after any override. Save a separate JSON profile only on request.

## Apply and verify

- Use `--accent-1` and `--accent-2` for decoration, `--accent-text` for normal text and `--on-accent` for text on the first solid accent. Test the actual surface for each. If the brand supplies one color, use it for both decorative accents. Derive a legible foreground and identify that choice separately.
- Evaluate badges, chart labels, legends, sources and link focus on their actual backgrounds. Normal text needs 4.5:1 contrast and large text needs 3:1. Keep labels and patterns visible in monochrome. Show status in words, and never rely on a hue to indicate favorable performance.
- Copy `--font-display`, `--font-body`, `--font-mono` into structural styles via `var()`. For a permitted system substitution use `data-font-fallback` on the V2 root. The injected stylesheet reads the selected style's system stacks. Omit remote links in portable output. Disclose the substitution. If exact typography is required, use authorized embedded files or mark fidelity unverified.
- Use supplied marks with an accessible name, clear space and unchanged aspect ratio. Leave space out when a logo is optional and unavailable. Use a simple text label if the user approves that fallback. Use legible minimum sizes for controls and all disclosures.

## Guided art direction

Identify the reference's first focal point, reading sequence, relative type sizes, alignment, density, border treatment and visual rhythm. Explain which traits transfer to the new content. In guided mode offer two or three distinct structures in one choice. Reuse identical fact IDs, sources, periods, units and locks across drafts.

| Direction | Visual argument | Reader |
|---|---|---|
| Editorial | One finding, one change chart, evidence below | Board or narrative reader |
| Dashboard | Aligned actual, comparison and variance columns | Operating team checking exceptions |
| Poster | One reconciled allocation or flow with a nearby key | Reader learning a structure |

Show the low-cost previews only when requested. A second preview must change the reading task or visual organization. If the content cannot support a comparison, offer a descriptive view. Check selected direction at the destination size before polishing.
