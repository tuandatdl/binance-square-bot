#!/usr/bin/env bash
# Standalone installer. The embedded helper also runs under Windows Python.
set -eu
if command -v python3 >/dev/null 2>&1; then
  py=python3
elif command -v python >/dev/null 2>&1; then
  py=python
else
  echo "Python 3.10+ required. For skill only, use npx skills add https://github.com/aizzaku/aiz-infographic" >&2
  exit 1
fi
"$py" - <<'PYTHON'
import shutil
import subprocess
import sys


def install(find=shutil.which, run=subprocess.call):
    npx = find("npx")
    if not npx or run([npx, "skills", "add", "https://github.com/aizzaku/aiz-infographic"]):
        print("Skill installation failed. Check Node.js and npx.", file=sys.stderr)
        return 1
    if (sys.version_info < (3, 10)
            or run([sys.executable, "-m", "pip", "install", "playwright>=1.40.0"])
            or run([sys.executable, "-m", "playwright", "install", "chromium"])):
        print("Partial installation. Check Python 3.10+, Playwright and Chromium.", file=sys.stderr)
        return 2
    print("Full installation. Skill, Playwright and Chromium installed.")
    return 0


if __name__ == "__main__":
    sys.exit(install())
PYTHON
