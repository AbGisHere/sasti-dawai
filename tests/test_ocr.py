import io

import pytest
from reportlab.pdfgen import canvas

from pipeline.ocr import OcrError, count_pdf_pages, ocr_document


def make_pdf(pages: int) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for i in range(pages):
        c.drawString(72, 700, "page %d" % (i + 1))
        c.showPage()
    c.save()
    return buf.getvalue()


def block(text, conf, top=0.1, left=0.05, page=None, btype="LINE"):
    b = {"BlockType": btype, "Text": text, "Confidence": conf,
         "Geometry": {"BoundingBox": {"Top": top, "Left": left, "Width": 0.5, "Height": 0.02}}}
    if page:
        b["Page"] = page
    return b


class FakeTextract:
    def __init__(self, statuses=("SUCCEEDED",)):
        self.sync_calls, self.start_calls, self.get_calls = [], [], []
        self.statuses = list(statuses)

    def detect_document_text(self, **kw):
        self.sync_calls.append(kw)
        return {"Blocks": [
            {"BlockType": "PAGE"},
            block("Tab Telma 40 1-0-1", 98.7, 0.2, 0.1),
            block("word", 99, btype="WORD"),
            block("Date: 01/01/2025", 91.2, 0.1, 0.1),
        ]}

    def start_document_text_detection(self, **kw):
        self.start_calls.append(kw)
        return {"JobId": "job-1"}

    def get_document_text_detection(self, **kw):
        self.get_calls.append(kw)
        if "NextToken" in kw:
            return {"JobStatus": "SUCCEEDED", "Blocks": [block("p2 line", 90, page=2)]}
        status = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
        resp = {"JobStatus": status, "Blocks": []}
        if status == "SUCCEEDED":
            resp["Blocks"] = [block("p1 line", 97, page=1)]
            resp["NextToken"] = "tok"
        return resp


def test_count_pdf_pages():
    assert count_pdf_pages(make_pdf(1)) == 1
    assert count_pdf_pages(make_pdf(3)) == 3
    assert count_pdf_pages(b"%PDF-1.4 garbage") == 1


def test_image_uses_sync_bytes():
    fake = FakeTextract()
    lines = ocr_document(b"\xff\xd8jpegbytes", "image/jpeg", client=fake)
    assert fake.sync_calls == [{"Document": {"Bytes": b"\xff\xd8jpegbytes"}}]
    assert not fake.start_calls
    assert [l.text for l in lines] == ["Tab Telma 40 1-0-1", "Date: 01/01/2025"]  # LINE blocks only
    assert lines[0].confidence == 98.7 and lines[0].page == 1
    assert (lines[0].top, lines[0].left) == (0.2, 0.1)


def test_single_page_pdf_uses_sync_even_without_s3():
    fake = FakeTextract()
    lines = ocr_document(make_pdf(1), "application/pdf", client=fake)
    assert len(fake.sync_calls) == 1 and not fake.start_calls and len(lines) == 2


def test_multipage_pdf_uses_async_with_pagination():
    fake = FakeTextract(statuses=("IN_PROGRESS", "IN_PROGRESS", "SUCCEEDED"))
    slept = []
    lines = ocr_document(make_pdf(2), "application/pdf", "my-bucket", "uploads/rx.pdf",
                         client=fake, sleep=slept.append, poll_interval=0.5)
    assert not fake.sync_calls
    assert fake.start_calls == [{"DocumentLocation": {"S3Object": {"Bucket": "my-bucket", "Name": "uploads/rx.pdf"}}}]
    assert len(slept) == 2 and slept == [0.5, 0.5]
    assert [(l.text, l.page) for l in lines] == [("p1 line", 1), ("p2 line", 2)]
    assert any("NextToken" in c for c in fake.get_calls)


def test_multipage_pdf_without_s3_is_a_clear_error():
    fake = FakeTextract()
    with pytest.raises(OcrError, match="s3_bucket"):
        ocr_document(make_pdf(2), "application/pdf", client=fake)
    assert not fake.sync_calls and not fake.start_calls


def test_async_failure_and_timeout():
    with pytest.raises(OcrError, match="failed"):
        ocr_document(make_pdf(2), "application/pdf", "b", "k", client=FakeTextract(("FAILED",)),
                     sleep=lambda s: None)
    t = iter([0, 1, 2, 3, 4, 5, 6])
    with pytest.raises(OcrError, match="timed out"):
        ocr_document(make_pdf(2), "application/pdf", "b", "k", client=FakeTextract(("IN_PROGRESS",)),
                     sleep=lambda s: None, clock=lambda: next(t), timeout=3)


def test_unsupported_mime():
    with pytest.raises(OcrError, match="Unsupported"):
        ocr_document(b"hello", "text/plain", client=FakeTextract())


def test_region_from_env(monkeypatch):
    seen = {}
    import boto3
    monkeypatch.setattr(boto3, "client", lambda svc, region_name=None: seen.update(svc=svc, region=region_name) or FakeTextract())
    monkeypatch.delenv("TEXTRACT_REGION", raising=False)
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    ocr_document(b"x", "image/png")
    assert seen == {"svc": "textract", "region": "ap-south-1"}
    monkeypatch.setenv("TEXTRACT_REGION", "us-east-1")
    ocr_document(b"x", "image/png")
    assert seen["region"] == "us-east-1"
