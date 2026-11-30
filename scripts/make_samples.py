"""Generate 4 synthetic printed-style prescriptions (PDF) + simulated Textract output.

Writes tests/fixtures/rx_sample_{1..4}.pdf and rx_sample_{1..4}.ocr.json
(a list of OcrLine dicts) so the CLI and tests can run fully offline.
All names are obviously fictional; every page carries a SAMPLE - SYNTHETIC watermark.

Run:  .venv/bin/python scripts/make_samples.py
"""
from __future__ import annotations

import json
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

OUT = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
W, H = A4
FONT, SIZE, LEADING = "Helvetica", 12, 22
TOP_MARGIN, LEFT = 90, 56

BANNER = "SAMPLE – SYNTHETIC – NOT A REAL PRESCRIPTION"

# (text, simulated Textract confidence). Everything below is fictional.
SAMPLES: dict[int, list[tuple[str, float]]] = {
    1: [
        (BANNER, 99.1),
        ("Dr. Fakename Testington, MBBS, MD (Sample Medicine)", 98.7),
        ("Imaginary Clinic, 12 Nowhere Road, Examplepur", 97.9),
        ("Reg. No: XX-00000    Ph: 0000000000", 96.4),
        ("Date: 12/03/2025", 98.2),
        ("Name: Test Patient One    Age/Sex: 54/M", 97.5),
        ("Rx", 99.0),
        ("1) Tab Telma 40 mg 1-0-0 after food x 30 days", 98.6),
        ("2) Tab Glycomet 500 mg 1-0-1 PC x 30 days", 97.8),
        ("3) Tab Atorva 10 mg HS x 30 days", 98.1),
        ("Advice: low salt, daily walk", 96.0),
        ("Signature: ____________", 90.2),
    ],
    2: [
        (BANNER, 99.0),
        ("Dr. Sample Doctorsingh, MBBS", 98.0),
        ("Fictional Care Centre, Demo Nagar", 96.8),
        ("Reg No: ZZ-11111", 95.5),
        ("Date: 05-04-2025", 97.7),
        ("Patient: Demo Patient Two, 61/F", 96.9),
        ("Rx", 99.2),
        ("Tab. Telma-H 40/12.5", 97.4),
        ("1-0-0 before food x 1 month", 96.3),
        ("Tab Thyronorm 50 mcg", 96.1),
        ("1-0-0 empty stomach cont.", 92.0),
        ("Tab Glycomet SR 500 BD PC", 97.0),
        ("T@b Pan4O 1-0-?", 41.3),
        ("Signature", 88.0),
    ],
    3: [
        (BANNER, 99.2),
        ("Dr. Imaginary Examplekar", 97.8),
        ("Test Health Clinic, Sampleganj", 96.1),
        ("Date: 20/06/2025", 98.0),
        ("Name: Fake Patient Three Age: 47 Sex: M", 95.2),
        ("Rx", 99.4),
        ("T. Pan 40 1-0-0 before breakfast x 15 days", 97.6),
        ("Tab Ecosprin 75 0-0-1 after dinner cont.", 97.3),
        ("Tab Amlong 5 ½-0-½ x 30 days", 96.2),
        ("Tab Rosuvas 10 mg 0-0-1 x 30 days", 98.0),
        ("Tab Dolo 650 SOS for fever", 93.4),
        ("Review after 1 month", 94.0),
    ],
    4: [
        (BANNER, 99.0),
        ("Dr. Notreal Practitioner, MBBS", 98.2),
        ("Madeup Polyclinic, Samplepur - 000000", 95.9),
        ("Date: 01/09/2025", 97.0),
        ("Name: Synthetic Patient Four, 35/F", 96.5),
        ("Rx", 99.1),
        ("1) Tab Zyntrol 20 mg 1 - 0 - 1 AC x 14 days", 97.5),
        ("2) Tab Telma 40 1/2-0-1/2 x 2 wks", 96.7),
        ("3) Cap Fakemox 500mg tds x 5 days", 90.8),
        ("4) Syp Sample-Cough 5mg/5ml 2 tsp TDS", 84.3),
        ("5) Tab Pan 40 OD before food", 97.2),
        ("Signature: ____________", 89.0),
    ],
}


def render(n: int, lines: list[tuple[str, float]]) -> None:
    pdf_path = OUT / f"rx_sample_{n}.pdf"
    c = canvas.Canvas(str(pdf_path), pagesize=A4)
    c.setTitle(f"Synthetic sample prescription {n}")

    # diagonal watermark
    c.saveState()
    c.setFillGray(0.88)
    c.setFont("Helvetica-Bold", 54)
    c.translate(W / 2, H / 2)
    c.rotate(35)
    c.drawCentredString(0, 0, "SAMPLE – SYNTHETIC")
    c.restoreState()

    records = []
    y = H - TOP_MARGIN
    for text, conf in lines:
        c.setFont(FONT, SIZE)
        c.setFillGray(0)
        c.drawString(LEFT, y, text)
        records.append(
            {
                "text": text,
                "confidence": conf,
                "page": 1,
                "top": round((H - y - SIZE) / H, 4),
                "left": round(LEFT / W, 4),
            }
        )
        y -= LEADING
    c.showPage()
    c.save()
    (OUT / f"rx_sample_{n}.ocr.json").write_text(
        json.dumps(records, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for n, lines in SAMPLES.items():
        render(n, lines)
    print(f"wrote {len(SAMPLES)} samples to {OUT}")


if __name__ == "__main__":
    main()
