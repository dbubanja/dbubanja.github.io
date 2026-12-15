#!/usr/bin/env python3
"""Make review-only draft tables for BOTH apps from the Studio scanner result.

Runs only in a transient GitHub Actions worker: never git add/commit/push.
Checks that the scanner has NOT modified already verified history.
"""
from __future__ import annotations
import json
import re
import sys
from pathlib import Path


def prepare(root_dir: Path) -> int:
    root = root_dir / "rates.json"
    studio = root_dir / "studio" / "rates.json"
    original = json.loads(root.read_text(encoding="utf-8"))
    draft = json.loads(studio.read_text(encoding="utf-8"))
    old_rows = original["rates"]
    fresh = draft["rates"][len(old_rows):]
    if draft["rates"][:len(old_rows)] != old_rows:
        raise ValueError("Историјске потврђене стопе су промијењене: ручно испитати, одбацује се нацрт")
    if any(r.get("статус") != "непотврђено" for r in fresh):
        raise ValueError("Нови период није означен као непотврђен")
    if not fresh:
        if draft != original:
            raise ValueError("Друга метапромјена без новог периода није очекивана")
        print("Нема кандидата; обје објављене табеле остају непромијењене.")
        return 0

    # Align the CURRENT human-readable end date with the actual maximum in the draft.
    end = draft["покривено_до"]
    yyyy, mm, dd = end.split("-")
    display = f"{dd}.{mm}.{yyyy}"
    changed = False
    for i, limitation in enumerate(draft.get("ограничења", [])):
        if re.search(r"послије\s+\d{2}\.\d{2}\.\d{4}", limitation):
            revised = re.sub(r"(послије\s+)\d{2}\.\d{2}\.\d{4}",
                             lambda m: m.group(1) + display, limitation)
            changed |= revised != limitation
            draft["ограничења"][i] = revised
    if not changed and original["покривено_до"] != end:
        raise ValueError("Не могу ускладити опис ограничења са новом границом")

    # A single candidate, copied byte-for-byte to both app paths, still unpublished.
    body = json.dumps(draft, ensure_ascii=False, indent=2) + "\n"
    studio.write_text(body, encoding="utf-8")
    root.write_text(body, encoding="utf-8")
    print(f"САМО ЛОКАЛНИ ПРЕДЛОГ: {len(fresh)} непотврђених периода за обје апликације.")
    return len(fresh)


def main():
    try:
        return 0 if prepare(Path(__file__).resolve().parents[1]) >= 0 else 1
    except (OSError, KeyError, ValueError, TypeError) as exc:
        print("ПРЕДЛОГ ЈЕ ОДБИЈЕН:", exc, file=sys.stderr)
        return 1

if __name__ == "__main__":
    sys.exit(main())
