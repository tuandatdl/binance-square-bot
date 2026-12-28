# Aiz Infographic V2.5

![Library overview](examples/showcase/readme-banner.png)

Create editable HTML infographics, portable charts and checked PNGs from supplied information. Start with [the skill](SKILL.md) and [the working report](examples/performance-review.html). The report uses illustrative amounts.

![Quarterly example](examples/performance-review.png)

## What's new in V2.5

Choose how the reader will explore the subject before picking a template. The [art direction guide](references/art-direction.md) offers 22 composition families, including annotated objects, visual equations, cutaways and illustrated journeys. The Aizfographics defaults pair condensed headlines and uppercase labels with precise numbers, a dark ground and restrained amber emphasis.

Try this prompt with the sample report above.

> Give me three versions of the same quarterly results. Build one around a comparison ledger, one around the operating margin in oversized type and one around a waterfall showing the cost impact. Keep the facts, units and sources identical. Show the three previews together.

For each experimental variant, include the [direction record](references/illustration.md). Compare the files from the skill folder.

~~~sh
python scripts/diversity.py output/ledger.html output/margin.html output/bridge.html
~~~

The checker compares the declared directions and the top-level HTML structure. Inspect the thumbnails side by side to judge visual similarity and brand fidelity. The illustration guide covers hand-authored SVG and supplied artwork. Dedicated 3D and scene renderers are outside this release.

## Install

~~~sh
npx skills add https://github.com/aizzaku/aiz-infographic
~~~

For browser validation and PNG export, follow the local setup below.

## Use

Ask for a board update from quarterly accounts, a comparison of suppliers, a visual guide to a process, a portfolio breakdown or a carousel. Specify the audience, destination and any locked sections. Request two or three creative directions if you want to compare reading paths.

- [Composition and variants](references/composition.md)
- [Finance recipes, evidence and calculations](references/finance.md)
- [Brand profiles and references](references/brand-extraction.md)
- [Exact sizes and carousels](references/compact-mode.md)
- [Production, editing and checks](references/production.md)

## Local setup

Use the local skill folder with a compatible agent. For browser checks use Python 3.10+, Playwright and its Chromium build. When authorized to download dependencies run the following.

~~~sh
python -m pip install "playwright>=1.40.0"
python -m playwright install chromium
~~~

Alternatively, run `bash install.sh` from a checked-out copy to install the published skill and browser dependencies together.

## Try it locally

Run from the skill folder. Use a new destination for a new example.

~~~sh
python evals/finance_example.py output/report.html --creator
python scripts/check.py output/report.html --width 390
python scripts/export.py output/report.html
python scripts/pack.py output/report.html --size 1080x1080 --size 1080x1350 --out output/new-pack
python -m unittest discover -s evals -v
~~~

For hand-authored HTML, run scripts/inject.py on your editable draft before checking. Offline is the default. Use --linked only when authorized to load all referenced assets. Legacy documents without bindings receive limited review. Check factual claims and visual composition yourself before distribution. The test suite checks deterministic behavior. The JSON prompt sets are for separate agent evaluation.

## Design library

![Five layers](examples/showcase/mental-model.png)
![Canvas choices](examples/showcase/canvases-showcase.png)
![Section patterns](examples/showcase/snippets-showcase.png)
![Elements](examples/showcase/elements-showcase.png)
![Palettes](examples/showcase/styles-showcase.png)

## Credits

The installer pattern was inspired by [baoyu-skills](https://github.com/jimliu/baoyu-skills). Distribution uses [skills.sh](https://skills.sh).
