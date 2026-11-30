"""CLI: python -m pipeline.cli path/to/prescription.pdf [--ocr-json lines.json] [--whatsapp] [--json]

--ocr-json   skip Textract and use saved OCR lines (works fully offline)
--real-data  use data/build/*.json (from the loader scripts) instead of the seed data
--no-llm     rules only, no Gemini/Bedrock fallback
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m pipeline.cli")
    ap.add_argument("file", nargs="?", help="prescription PDF / image (needs AWS credentials for Textract)")
    ap.add_argument("--ocr-json", help="saved OCR lines JSON (offline)")
    ap.add_argument("--real-data", action="store_true")
    ap.add_argument("--no-llm", action="store_true")
    ap.add_argument("--whatsapp", action="store_true", help="print the WhatsApp text reply")
    ap.add_argument("--json", action="store_true", help="print the web JSON")
    a = ap.parse_args(argv)
    if not a.file and not a.ocr_json:
        ap.error("give a file or --ocr-json")

    if a.real_data:
        os.environ.setdefault("BRANDS_JSON", str(ROOT / "data/build/brands.json"))
        os.environ.setdefault("GENERICS_JSON", str(ROOT / "data/build/generics.json"))
    if a.no_llm:
        os.environ["LLM_PROVIDER"] = "none"

    from .core import process_lines, process_prescription
    from .formatters import format_web, format_whatsapp
    from .ocr import OcrLine

    if a.ocr_json:
        lines = [OcrLine(**d) for d in json.loads(Path(a.ocr_json).read_text())]
        result = process_lines(lines)
    else:
        p = Path(a.file)
        mime = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        result = process_prescription(p.read_bytes(), mime)

    if a.json:
        print(json.dumps(format_web(result), indent=2, ensure_ascii=False))
    else:
        print("\n\n---\n\n".join(format_whatsapp(result)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
