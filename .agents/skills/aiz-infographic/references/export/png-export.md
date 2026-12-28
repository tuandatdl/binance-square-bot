# Checked PNG export

See references/production.md for commands. Use Python 3.10+, Playwright and Chromium. Run scripts/export.py on the saved HTML. Use --size 1080x1350 for final pixels, --width 390 for a reading-width test or the default flow canvas at 2x. Use --out for a separate directory and --json for diagnostics. Default mode blocks external requests. Use --linked only when expressly authorized.

The exporter freezes the viewer, removes creator tools, opens expandables and validates the prepared page before capture. It does not rewrite HTML. Review the PNG visually. If a check fails, correct the source and retry. A previously exported PNG may be stale.
