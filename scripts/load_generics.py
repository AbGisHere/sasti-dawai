"""Load the PMBJP (Jan Aushadhi) product list -> generics JSON or DynamoDB.

Usage:
  .venv/bin/python scripts/load_generics.py data/raw/pmbjp/pmbjp_products.csv --local data/build/generics.json
  .venv/bin/python scripts/load_generics.py products.xlsx --table $GENERICS_TABLE

The strength is embedded in the generic name, in several styles:
  "Telmisartan Tablets IP 40mg"
  "Telmisartan 40mg and Hydrochlorothiazide 12.5mg Tablets IP"
  "Metformin Hydrochloride 500mg (Prolonged release) and Glimepiride 1mg Tablets IP"
  "Amlodipine + Enalapril Tablet (5/5 Mg)"
Rows that can't be parsed unambiguously are SKIPPED (never guessed) and counted.
DynamoDB layout: pk "signature", sk "drug_code".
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
    _BASE_RES, _RELEASE_RES, _STRENGTH_RE, normalise_salt, parse_form, compose_form,
    parse_strengths, try_signature,
)

HEADER_SYNONYMS = {
    "drug_code": ["drugcode", "code", "productcode", "itemcode", "drugid"],
    "name": ["genericname", "nameofthemedicine", "medicinename", "productname", "drugname",
             "name", "description", "genericnameofmedicine"],
    "unit_size": ["unitsize", "packsize", "packing", "pack", "unit"],
    "mrp": ["mrp", "mrpinrs", "mrprs", "mrpinr", "price", "rate"],
    "group": ["groupname", "group", "category", "therapeuticcategory", "therapeuticgroup"],
    "sr_no": ["srno", "sno", "serialno", "slno"],
}
REQUIRED = ["drug_code", "name"]

_KIT = re.compile(r"\b(combi\s*pack|combo\s*pack|kit)\b", re.I)
_PHARMACOPOEIA = re.compile(r"(?<![a-z])(ip|bp|usp)(?![a-z])")
_SPLIT = re.compile(r",\s+|\s+and\s+|\s*&\s*|\s*\+\s*")


def parse_pack(unit_size: str):
    """"10's" -> 10, "100's in Bottle" -> 100, "1x10" -> 10, liquids -> None."""
    s = (unit_size or "").strip().lower()
    m = re.match(r"^(\d+)\s*x\s*(\d+)", s)
    if m:
        return int(m.group(1)) * int(m.group(2))
    m = re.match(r"^(\d+)\s*['’`]?\s*s\b", s)
    if m:
        return int(m.group(1))
    m = re.match(r"^(\d+)\s*(tablets?|capsules?|tabs?|caps?)\b", s)
    return int(m.group(1)) if m else None


def _strip_form_words(text: str) -> str:
    for rx, _ in _BASE_RES:
        text = rx.sub(" ", text)
    for rx, _ in _RELEASE_RES:
        text = rx.sub(" ", text)
    text = _PHARMACOPOEIA.sub(" ", text)
    text = re.sub(r"\b(?:for|oral|release|tablet|tablets|capsule|capsules)\b", " ", text)
    text = re.sub(r"\(\s*\)", " ", text)
    return re.sub(r"\s+", " ", text).strip(" ,")


def parse_generic_name(name: str) -> tuple[list[SaltComponent], str]:
    """-> (components, canonical form). Raises SkipRow(reason)."""
    if _KIT.search(name):
        raise SkipRow("combination pack / kit")
    fp = parse_form(name)
    if fp.ambiguous:
        raise SkipRow("mixed release types or forms in one product")
    if fp.base is None:
        raise SkipRow("no recognisable dosage form (device/consumable?)")
    form = compose_form(fp.base, fp.release)
    if not form:
        raise SkipRow("release type not valid for this form")

    text = name.lower().replace("µ", "mc").replace("μ", "mc")
    text = re.sub(r"(?<=[a-z])-(?=[a-z])", " ", text)            # prolonged-release, gastro-resistant
    text = _strip_form_words(text)
    pieces = [re.sub(r"^(?:and|with)\b|\b(?:and|with)$", "", p.strip()).strip()
              for p in _SPLIT.split(text) if p and p.strip()]
    pieces = [p for p in pieces if p]
    parsed = []
    for p in pieces:
        strengths = parse_strengths(p)
        salt_text = _STRENGTH_RE.sub(" ", p)
        salt_text = re.sub(r"\b(?:mg|mcg|gm|g|ml|iu|w/w|w/v|per|in)\b|%", " ", salt_text)
        parsed.append((normalise_salt(salt_text), strengths))

    # "Amlodipine + Enalapril Tablet (5/5 Mg)": all strengths sit on the last piece
    if (len(parsed) > 1 and all(not s for _, s in parsed[:-1])
            and len(parsed[-1][1]) == len(parsed)):
        strengths = parsed[-1][1]
        parsed = [(salt, [st]) for (salt, _), st in zip(parsed, strengths)]

    comps: list[SaltComponent] = []
    for salt, strengths in parsed:
        if not salt or re.search(r"\b(?:and|with|per)\b", salt):
            raise SkipRow("could not separate salt names from strengths")
        if len(strengths) != 1:
            raise SkipRow("salt without exactly one strength")
        st = strengths[0]
        if st.unit is None:
            raise SkipRow("strength without unit")
        comps.append(SaltComponent(salt=salt, strength_value=st.value, strength_unit=st.unit))
    units = {"conc" if c.strength_unit and "/" in c.strength_unit else "abs" for c in comps}
    if len(units) > 1:
        raise SkipRow("mixed per-ml and absolute strengths")
    if try_signature(comps, form) is None:
        raise SkipRow("composition not signable (duplicate salt / unknown unit)")
    return comps, form


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", type=Path)
    dest = ap.add_mutually_exclusive_group(required=True)
    dest.add_argument("--local", type=Path, help="write generics JSON here")
    dest.add_argument("--table", help="DynamoDB table name to batch-write")
    ap.add_argument("--show-skipped", type=int, default=3, help="examples per skip reason")
    args = ap.parse_args(argv)

    headers, rows = read_table(args.source)
    cols = map_headers(headers, HEADER_SYNONYMS, REQUIRED)
    summary = Summary()
    out: list[dict] = []
    for row in rows:
        name = (row.get(cols["name"]) or "").strip()
        code = (row.get(cols["drug_code"]) or "").strip()
        try:
            if not name or not code:
                raise SkipRow("missing name or drug code")
            comps, form = parse_generic_name(name)
        except SkipRow as e:
            summary.skip(str(e), name, args.show_skipped)
            continue
        summary.parsed += 1
        out.append({
            "drug_code": code,
            "name": name,
            "form": form,
            "components": [c.model_dump() for c in comps],
            "mrp": to_float(row.get(cols["mrp"])) if "mrp" in cols else None,
            "pack_size": parse_pack(row.get(cols["unit_size"], "")) if "unit_size" in cols else None,
            "group": (row.get(cols["group"]) or "").strip() if "group" in cols else "",
            "signature": try_signature(comps, form),
        })
    summary.print("generics")
    if args.local:
        write_json(args.local, {"_meta": {"source": args.source.name, "parsed": summary.parsed,
                                          "skipped": sum(summary.skipped.values())},
                                "generics": out})
    else:
        batch_write_dynamo(args.table, out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
