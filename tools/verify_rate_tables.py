#!/usr/bin/env python3
"""Read-only guard for both PWA rate tables. Never retrieves or invents a rate.

Default: production/release validation (only manually confirmed entries).
--allow-proposals: validation of a *nonpublished* review artifact.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlparse

DATE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")
RATE = re.compile(r"\d{1,3}(?:\.\d{1,4})?\Z")
SHA = re.compile(r"[0-9a-f]{64}\Z")


def parse_date(value, field, errors):
    if not isinstance(value, str) or not DATE.fullmatch(value):
        errors.append(f"{field}: датум мора бити у облику ГГГГ-ММ-ДД")
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        errors.append(f"{field}: непостојећи календарски датум ({value})")
        return None


def secure_url(value, field, errors, allowed_hosts=None):
    try:
        u = urlparse(value or "")
    except (ValueError, TypeError):
        u = None
    if not u or u.scheme != "https" or not u.hostname or u.username or u.password:
        errors.append(f"{field}: недостаје исправна HTTPS адреса")
    elif allowed_hosts and u.hostname not in allowed_hosts:
        errors.append(f"{field}: извор није са одобреног званичног домена")


def validate(data, allow_proposals=False):
    errors = []
    if not isinstance(data, dict):
        return ["JSON коријен мора бити објекат"]
    if data.get("schema_version") != 1:
        errors.append("Непознат schema_version (очекује се 1)")
    if data.get("jurisdiction") != "ME":
        errors.append("Неисправна надлежност (очекује се ME)")
    if not isinstance(data.get("version"), str) or not data["version"].strip():
        errors.append("Недостаје version")

    rows = data.get("rates")
    if not isinstance(rows, list) or not rows:
        return errors + ["rates мора бити непразан низ"]

    spans = []
    seen_unconfirmed = False
    for i, r in enumerate(rows, start=1):
        where = f"rates[{i}]"
        if not isinstance(r, dict):
            errors.append(f"{where}: ред није објекат")
            continue
        a = parse_date(r.get("датум_од"), where + ".датум_од", errors)
        b = parse_date(r.get("датум_до"), where + ".датум_до", errors)
        if a and b:
            if a > b:
                errors.append(f"{where}: датум_од је послије датум_до")
            elif (a.month, a.day, b.year, b.month, b.day) not in (
                (1, 1, a.year, 6, 30), (7, 1, a.year, 12, 31)
            ):
                errors.append(f"{where}: период мора бити потпуно календарско полугође")
            spans.append((a, b, where))

        raw_rate = r.get("стопа")
        if not isinstance(raw_rate, str) or not RATE.fullmatch(raw_rate):
            errors.append(f"{where}: стопа мора бити ненегативан децимални текст, нпр. 8.00")
        else:
            try:
                if not Decimal(raw_rate).is_finite():
                    errors.append(f"{where}: стопа није коначна")
            except InvalidOperation:
                errors.append(f"{where}: стопа није број")

        status = r.get("статус")
        if status not in ("потврђено", "непотврђено"):
            errors.append(f"{where}: непознат статус")
        if status == "непотврђено":
            seen_unconfirmed = True
            if not allow_proposals:
                errors.append(f"{where}: НЕПОТВРЂЕНА стопа не смије у објављену табелу")
        elif seen_unconfirmed:
            errors.append(f"{where}: потврђени период долази послије непотврђеног")

        if not r.get("основ"):
            errors.append(f"{where}: недостаје правни основ/опис извора")
        secure_url(r.get("извор_одлуке"), where + ".извор_одлуке", errors,
                   allowed_hosts={"www.cbcg.me", "cbcg.me"})
        if r.get("извор_службеног_листа"):
            secure_url(r["извор_службеног_листа"], where + ".извор_службеног_листа", errors)
        if not isinstance(r.get("sha256_извора"), str) or not SHA.fullmatch(r["sha256_извора"]):
            errors.append(f"{where}: неисправан/одсутан SHA-256 извора")
        if not r.get("број_одлуке"):
            errors.append(f"{where}: недостаје број одлуке")
        if status == "потврђено":
            for field in ("датум_одлуке", "провјерено_дана"):
                parse_date(r.get(field), where + "." + field, errors)
            if not r.get("службени_лист"):
                errors.append(f"{where}: потврђена ставка нема број Службеног листа")

    # Preserve the actual order in the file: accidental reordering is a data error.
    for (a, b, _), (c, d, label) in zip(spans, spans[1:]):
        if c <= b:
            errors.append(f"{label}: преклапање или промијењен редосљед периода")
        elif c != b + timedelta(days=1):
            errors.append(f"{label}: празнина између {b.isoformat()} и {c.isoformat()}")

    start = parse_date(data.get("покривено_од"), "покривено_од", errors)
    end = parse_date(data.get("покривено_до"), "покривено_до", errors)
    if spans:
        if start != spans[0][0]:
            errors.append("покривено_од није почетак прве стопе")
        if end != spans[-1][1]:
            errors.append("покривено_до није крај посљедње стопе")

    # The current JSON contains a human-readable maximum date as well as metadata.
    # This check prevents the old 31.12.2026 statement surviving a 2027 update.
    for warning in data.get("ограничења", []):
        if not isinstance(warning, str):
            errors.append("ограничења: ставка мора бити текст")
            continue
        for printed in re.findall(r"послије\s+(\d{2}\.\d{2}\.\d{4})", warning):
            if end and printed != end.strftime("%d.%m.%Y"):
                errors.append(f"ограничења: застарјели крај периода {printed}, очекиван {end:%d.%m.%Y}")

    return errors


def inspect_files(root_dir, allow_proposals=False):
    left = root_dir / "rates.json"
    right = root_dir / "studio" / "rates.json"
    errors = []
    try:
        a, b = left.read_bytes(), right.read_bytes()
    except OSError as exc:
        return [f"Не могу прочитати обје табеле: {exc}"]
    if a != b:
        errors.append("ДВИЈЕ ТАБЕЛЕ НИСУ ИДЕНТИЧНЕ (различит садржај датотека)")
    try:
        data = json.loads(a.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        return errors + [f"Није исправан UTF-8 JSON: {exc}"]
    errors.extend(validate(data, allow_proposals=allow_proposals))
    if not errors:
        digest = hashlib.sha256(a).hexdigest()[:16]
        print(f"OK: {len(data['rates'])} периода; покривено до {data['покривено_до']}; "
              f"верзија {data['version']}; SHA256 {digest}…")
        if allow_proposals and any(r["статус"] == "непотврђено" for r in data["rates"]):
            print("ПАЖЊА: само ПРЕДЛОГ, забрањено објављивање прије ручне провјере.")
    return errors


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root-dir", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--allow-proposals", action="store_true")
    args = parser.parse_args(argv)
    errors = inspect_files(args.root_dir, allow_proposals=args.allow_proposals)
    for error in errors:
        print("GREŠKA:", error, file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
