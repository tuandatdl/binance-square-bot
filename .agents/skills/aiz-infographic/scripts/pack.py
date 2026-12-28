"""Export a responsive master or ordered carousel pages at one or more exact bitmap sizes."""
import argparse
import json
from pathlib import Path

from export import export_png, parse_size


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pages", type=Path, nargs="+", help="HTML files in reading order")
    parser.add_argument("--size", type=parse_size, required=True, action="append")
    parser.add_argument("--out", type=Path, required=True, help="new directory for this pack")
    parser.add_argument("--scale", type=float, default=1)
    parser.add_argument("--max-fonts", type=int, default=2)
    parser.add_argument("--allow", default="")
    args = parser.parse_args()
    if args.out.exists():
        parser.error("Choose a new pack directory to preserve previous versions.")
    if len(set(args.size)) != len(args.size):
        parser.error("Duplicate size")
    args.out.mkdir(parents=True)
    records = []
    for size in args.size:
        folder = args.out / ("%dx%d" % size)
        for index, page in enumerate(args.pages, 1):
            try:
                file, diag = export_png(page, folder, scale=args.scale, size=size,
                                        max_fonts=args.max_fonts, allow=args.allow)
                final = file.with_name(f"{index:02d}-{file.name}")
                if final.exists():
                    raise ValueError(f"Name collision: {final}")
                file.rename(final)
                records.append({"source": page.name, "page": index, "file": final.relative_to(args.out).as_posix(),
                                "pixels": diag.result["stats"]["pixels"], "checks": diag.result["findings"]})
            except Exception as exc:
                parser.exit(1, f"Partial draft only. {page.name} {size} failed: {exc}\n")
    (args.out / "manifest.json").write_text(json.dumps(records, indent=2), encoding="utf-8")
    print(f"Captured {len(records)} images. Review the PNGs and manifest before delivery.")


if __name__ == "__main__":
    main()
