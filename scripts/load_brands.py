"""Load a brand dataset (e.g. Kaggle "A-Z Medicine Dataset of India") -> brand index or DynamoDB.

Usage:
  .venv/bin/python scripts/load_brands.py data/raw/brands/az_medicines.csv --local data/build/brands.json
  .venv/bin/python scripts/load_brands.py brands.xlsx --table $BRANDS_TABLE

One row per variant ("Telma 40 Tablet", "Telma H Tablet", ...). Output is grouped by
brand FAMILY key (pipeline.normalise.parse_brand) so lookups are one dict/Query hit.

Data-quality guards (rows are kept but FLAGGED; flagged variants resolve to low
confidence and are never substituted):
  truncated      short_composition2 has trailing whitespace: the source split
                 "A + B + C" and kept only A and B (verified on the Kaggle file).
  name_mismatch  the name implies more salts than listed (combo suffixes like
                 H / AM / CT / Trio, or more numbers than components).
  unparsed       a component strength could not be parsed ("NA", "Million spores").
Duplicate rows (same variant + composition + form, different pack) are merged,
keeping the marketed row with the lowest per-unit price.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # project root
from scripts._loader_common import (  # noqa: E402
    SkipRow, Summary, batch_write_dynamo, map_headers, read_table, to_float, write_json,
)

from pipeline.models import SaltComponent  # noqa: E402
from pipeline.normalise import (  # noqa: E402
    compose_form, normalise_salt, parse_brand, parse_form, parse_strength, try_signature,
)
from pipeline.repository import NAMES_PK  # noqa: E402

HEADER_SYNONYMS = {
    "id": ["id", "productid", "sku"],
    "name": ["name", "brandname", "productname", "medicinename", "brand"],
    "price": ["price", "mrp", "pricers", "priceinr", "priceinrs"],
    "discontinued": ["isdiscontinued", "discontinued"],
    "manufacturer": ["manufacturername", "manufacturer", "company", "marketer"],
    "type": ["type", "category"],
    "pack_label": ["packsizelabel", "packsize", "pack", "packing", "packlabel"],
    "composition1": ["shortcomposition1", "composition1", "composition", "saltcomposition",
                     "shortcomposition", "salts"],
    "composition2": ["shortcomposition2", "composition2"],
}
REQUIRED = ["name", "composition1"]

# Brand-name suffix tokens that each imply at least one extra salt.
COMBO_SUFFIXES = {"h", "hz", "am", "at", "ct", "mt", "d", "gp", "pg", "mf", "av", "ln", "cv",
                  "dsr", "ls"}
COMBO_SUFFIXES_3 = {"trio", "triple"}
_COMP_RE = re.compile(r"^(?P<salt>.*?)\s*\((?P<strength>[^()]*)\)\s*$")
_PACK_COUNT = re.compile(r"\bof\s+(\d+)\s+(?:tablets?|capsules?|tabs?|caps?)\b", re.I)


def parse_component(raw: str) -> tuple[SaltComponent, bool]:
    """'Telmisartan (40mg)' -> (component, parsed_ok)."""
    text = raw.strip()
    m = _COMP_RE.match(text)
    salt_text, strength_text = (m.group("salt"), m.group("strength")) if m else (text, "")
    salt = normalise_salt(salt_text)
    if not salt:
        raise SkipRow("empty salt name")
    st = parse_strength(strength_text)
    if st is None or st.unit is None:
        return SaltComponent(salt=salt), False
    return SaltComponent(salt=salt, strength_value=st.value, strength_unit=st.unit), True


def brand_form(name: str, pack_label: str) -> str:
    """Base from the name tail, else the pack label. Release: name tail > pack label > brand tokens."""
    key = parse_brand(name)
    tail = parse_form(key.form_text)
    pack = parse_form(pack_label)
    fam = parse_form(key.family)
    base = tail.base or pack.base
    release = tail.release or pack.release or fam.release
    if tail.ambiguous and not tail.base:
        return ""
    return compose_form(base, release)


def row_flags(name: str, comps: list[SaltComponent], comp2_raw: str, all_parsed: bool) -> list[str]:
    flags = []
    if comp2_raw.strip() and comp2_raw != comp2_raw.rstrip():
        flags.append("truncated")
    key = parse_brand(name)
    toks = key.family.split()[1:]
    expected = 1 + sum(1 for t in toks if t in COMBO_SUFFIXES) + 2 * sum(1 for t in toks if t in COMBO_SUFFIXES_3)
    if expected > len(comps) or len(key.numbers) > len(comps):
        flags.append("name_mismatch")
    if not all_parsed:
        flags.append("unparsed")
    return flags


def parse_row(row: dict, cols: dict) -> dict:
    name = (row.get(cols["name"]) or "").strip()
    if not name:
        raise SkipRow("missing name")
    c1 = row.get(cols["composition1"]) or ""
    c2 = row.get(cols["composition2"]) or "" if "composition2" in cols else ""
    raws = [c for c in (c1, c2) if c.strip()]
    if not raws:
        raise SkipRow("no composition")
    # a single composition cell may hold "A (x) + B (y)" in other datasets
    pieces = [p for r in raws for p in re.split(r"\s\+\s", r) if p.strip()]
    parsed = [parse_component(p) for p in pieces]
    comps = [c for c, _ in parsed]
    if len({c.salt for c in comps}) != len(comps):
        raise SkipRow("duplicate salt in composition")
    pack_label = row.get(cols["pack_label"], "") if "pack_label" in cols else ""
    form = brand_form(name, pack_label)
    if not form:
        raise SkipRow("no recognisable dosage form")
    family = parse_brand(name).family
    if not family:
        raise SkipRow("empty brand name after normalisation")
    m = _PACK_COUNT.search(pack_label or "")
    disc = str(row.get(cols.get("discontinued", ""), "")).strip().lower() in ("true", "1", "yes")
    flags = row_flags(name, comps, c2, all(ok for _, ok in parsed))
    if disc:
        flags.append("discontinued")
    return {
        "family": family,
        "brand": name,
        "form": form,
        "components": comps,
        "price": to_float(row.get(cols["price"])) if "price" in cols else None,
        "pack_size": int(m.group(1)) if m else None,
        "manufacturer": (row.get(cols["manufacturer"]) or "").strip() if "manufacturer" in cols else "",
        "flags": flags,
        "id": (row.get(cols["id"]) or "").strip() if "id" in cols else "",
    }


def _dedupe_key(r: dict):
    key = parse_brand(r["brand"])
    sig = try_signature(r["components"], r["form"]) or repr(
        [(c.salt, c.strength_value, c.strength_unit) for c in r["components"]]) + r["form"]
    return (r["family"], key.numbers, sig, tuple(sorted(f for f in r["flags"] if f != "discontinued")))


def _pref(r: dict):
    up = r["price"] / r["pack_size"] if r["price"] and r["pack_size"] else None
    return ("discontinued" in r["flags"], up is None, up or 0.0)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", type=Path)
    dest = ap.add_mutually_exclusive_group(required=True)
    dest.add_argument("--local", type=Path, help="write compact brand index JSON here")
    dest.add_argument("--table", help="DynamoDB table name to batch-write")
    ap.add_argument("--show-skipped", type=int, default=3)
    args = ap.parse_args(argv)

    headers, rows = read_table(args.source)
    cols = map_headers(headers, HEADER_SYNONYMS, REQUIRED)
    summary = Summary()
    best: dict[tuple, dict] = {}
    for row in rows:
        try:
            r = parse_row(row, cols)
        except SkipRow as e:
            summary.skip(str(e), (row.get(cols["name"]) or "")[:80], args.show_skipped)
            continue
        summary.parsed += 1
        k = _dedupe_key(r)
        if k not in best or _pref(r) < _pref(best[k]):
            best[k] = r
    summary.print("brands")

    flag_counts: dict[str, int] = {}
    families: dict[str, list] = {}
    for r in best.values():
        for f in r["flags"]:
            flag_counts[f] = flag_counts.get(f, 0) + 1
        families.setdefault(r["family"], []).append(r)
    print(f"  {len(best)} variants after merging duplicate packs, {len(families)} brand families")
    print(f"  flagged (kept, never substituted): {flag_counts}")

    if args.local:
        compact = {fam: [[r["brand"], r["form"],
                          [[c.salt, c.strength_value, c.strength_unit] for c in r["components"]],
                          r["price"], r["pack_size"], ",".join(r["flags"])] for r in rs]
                   for fam, rs in sorted(families.items())}
        write_json(args.local, {"_meta": {"source": args.source.name, "variants": len(best),
                                          "families": len(families),
                                          "format": "families: {family: [[brand, form, [[salt, value, unit]], "
                                                    "price, pack_size, flags_csv]]}"},
                                "families": compact}, compact=True)
        return 0

    items = []
    for fam, rs in families.items():
        for i, r in enumerate(rs):
            items.append({
                "family": fam, "vid": f"{r['id'] or i}", "brand": r["brand"], "form": r["form"],
                "components": [c.model_dump(exclude_none=True) for c in r["components"]],
                "price": r["price"], "pack_size": r["pack_size"], "manufacturer": r["manufacturer"],
                "discontinued": "discontinued" in r["flags"],
                "flags": [f for f in r["flags"] if f != "discontinued"],
            })
    names = sorted(families)
    chunk, size, n = [], 0, 0
    for name in names:                    # fuzzy name list in ~300 KB items under one partition
        chunk.append(name)
        size += len(name) + 4
        if size > 300_000:
            items.append({"family": NAMES_PK, "vid": f"chunk#{n:04d}", "names": chunk})
            chunk, size, n = [], 0, n + 1
    if chunk:
        items.append({"family": NAMES_PK, "vid": f"chunk#{n:04d}", "names": chunk})
    batch_write_dynamo(args.table, items)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
