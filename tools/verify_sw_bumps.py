#!/usr/bin/env python3
"""If a rate JSON changes in a PR, both service-worker cache versions must bump."""
from __future__ import annotations
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = ("rates.json", "studio/rates.json")
WORKERS = ("sw.js", "studio/sw.js")


def old_at(base, path):
    r = subprocess.run(["git", "show", f"{base}:{path}"], cwd=ROOT,
                       text=True, capture_output=True, check=False)
    if r.returncode:
        raise ValueError(f"Не могу прочитати {base}:{path}: {r.stderr.strip()}")
    return r.stdout


def cache_version(text, file):
    match = re.search(r"\bconst\s+VERSION\s*=\s*['\"]([^'\"]+)['\"]", text)
    if not match:
        raise ValueError(f"{file}: VERSION није пронађен")
    return match.group(1)


def verify(base):
    changed = any(old_at(base, p) != (ROOT / p).read_text(encoding="utf-8") for p in FILES)
    if not changed:
        print("Стопе нису мијењане; ревизија кеша није потребна.")
        return
    for path in WORKERS:
        old = old_at(base, path)
        new = (ROOT / path).read_text(encoding="utf-8")
        a, b = cache_version(old, path), cache_version(new, path)
        if a == b:
            raise ValueError(f"{path}: VERSION мора бити промијењен ({a} -> нова ознака)")
        if "'rates.json'" not in new:
            raise ValueError(f"{path}: rates.json није наведен у ASSETS кешу")
        if "url.searchParams.has('check')" not in new:
            raise ValueError(f"{path}: провјера ?check= мора заобићи кеш")
        print(f"OK: {path}: кеш {a} -> {b}")


def main(argv):
    if len(argv) != 2:
        print("Употреба: verify_sw_bumps.py <git base-ref>", file=sys.stderr)
        return 2
    try:
        verify(argv[1])
        return 0
    except (OSError, ValueError) as e:
        print("GREŠKA:", e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
