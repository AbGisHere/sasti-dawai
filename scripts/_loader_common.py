"""Shared bits for the tolerant CSV/Excel loaders (header mapping, IO, DynamoDB writes)."""
from __future__ import annotations

import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterator

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:          # scripts/ is not a package; make `pipeline` importable
    sys.path.insert(0, str(ROOT))


def norm_header(h: str) -> str:
    """'price(₹)' -> 'price', 'Generic Name' -> 'genericname', BOMs and spaces dropped."""
    return re.sub(r"[^a-z0-9]+", "", (h or "").replace("﻿", "").lower())


def map_headers(headers: list[str], synonyms: dict[str, list[str]],
                required: list[str]) -> dict[str, str]:
    """field -> original header. Exits loudly (listing headers) if a required field is unmapped."""
    by_norm = {norm_header(h): h for h in headers if h is not None}
    mapping: dict[str, str] = {}
    for field, syns in synonyms.items():
        for s in syns:
            if s in by_norm and by_norm[s] not in mapping.values():
                mapping[field] = by_norm[s]
                break
    unmapped = [h for h in headers if h is not None and h not in mapping.values()]
    missing = [f for f in required if f not in mapping]
    if missing:
        sys.exit(
            "ERROR: could not map required field(s) %s.\n  Headers found: %s\n  Unmapped: %s\n"
            "  Add a synonym in the loader's HEADER_SYNONYMS." % (missing, headers, unmapped))
    if unmapped:
        print(f"note: ignoring unmapped headers: {unmapped}")
    return mapping


def read_table(path: Path) -> tuple[list[str], Iterator[dict[str, Any]]]:
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        ws = wb.active
        rows = ws.iter_rows(values_only=True)
        headers = [str(h) if h is not None else None for h in next(rows)]

        def gen():
            for r in rows:
                yield {h: ("" if v is None else str(v)) for h, v in zip(headers, r) if h}
        return headers, gen()
    f = path.open(encoding="utf-8-sig", newline="")
    reader = csv.DictReader(f)
    return list(reader.fieldnames or []), iter(reader)


def to_float(x: Any):
    try:
        v = float(str(x).replace(",", "").replace("₹", "").strip())
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


class SkipRow(Exception):
    pass


class Summary:
    def __init__(self) -> None:
        self.parsed = 0
        self.skipped: Counter[str] = Counter()
        self.examples: dict[str, list[str]] = defaultdict(list)

    def skip(self, reason: str, example: str, keep: int = 3) -> None:
        self.skipped[reason] += 1
        if len(self.examples[reason]) < keep:
            self.examples[reason].append(example)

    def print(self, title: str) -> None:
        total = self.parsed + sum(self.skipped.values())
        print(f"\n== {title}: {total} rows read, {self.parsed} parsed, "
              f"{sum(self.skipped.values())} skipped")
        for reason, n in self.skipped.most_common():
            print(f"  skipped {n:6d}  {reason}")
            for ex in self.examples[reason]:
                print(f"           e.g. {ex}")


def write_json(path: Path, obj: Any, compact: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        if compact:
            json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
        else:
            json.dump(obj, f, ensure_ascii=False, indent=1)
    print(f"wrote {path} ({path.stat().st_size / 1e6:.2f} MB)")


def batch_write_dynamo(table_name: str, items: list[dict]) -> None:
    import boto3
    from pipeline.repository import to_dynamo
    table = boto3.resource("dynamodb").Table(table_name)
    with table.batch_writer() as bw:
        for it in items:
            bw.put_item(Item=to_dynamo(it))
    print(f"wrote {len(items)} items to DynamoDB table {table_name}")
