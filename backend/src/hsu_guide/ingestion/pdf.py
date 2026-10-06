from contextlib import closing
from dataclasses import dataclass
from io import BytesIO
import hashlib
import logging
import re
from threading import Lock
import pdfplumber
import pypdfium2 as pdfium
from hsu_guide.api.errors import ApiError

logging.getLogger("pdfminer").setLevel(logging.ERROR)


@dataclass
class Page:
    number: int
    text: str


def inspect_pdf(content, filename, content_type):
    filename = (filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    reason = None
    if not content:
        reason = "PDF 파일은 비어 있을 수 없습니다."
    elif len(content) > 20 * 1024 * 1024:
        raise ApiError(413, "FILE_TOO_LARGE", "업로드 파일 크기 제한을 초과했습니다.")
    elif not filename or len(filename) > 255 or any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in filename):
        reason = "원본 파일명이 올바르지 않습니다."
    elif not filename.lower().endswith(".pdf"):
        reason = "파일 확장자는 .pdf여야 합니다."
    elif (content_type or "").lower() != "application/pdf":
        reason = "파일 content type은 application/pdf여야 합니다."
    elif not content.startswith(b"%PDF-"):
        reason = "파일 내용이 PDF 시그니처로 시작하지 않습니다."
    if reason:
        raise ApiError(400, "INVALID_PDF", reason)
    try:
        with pdfplumber.open(BytesIO(content)) as pdf:
            if pdf.doc.encryption:
                raise ValueError("encrypted")
            if not pdf.pages:
                raise ValueError("no pages")
    except Exception as error:
        raise ApiError(400, "INVALID_PDF", "암호화됐거나 구조가 올바르지 않은 PDF 파일입니다.") from error
    return filename, hashlib.sha256(content).hexdigest()


def _extract_pdfplumber(content):
    pages, raw = [], []
    try:
        with pdfplumber.open(BytesIO(content)) as pdf:
            if pdf.doc.encryption or not pdf.pages:
                raise ValueError("Invalid PDF")
            for i, page in enumerate(pdf.pages):
                x0, top, x1, bottom = page.cropbox

                def in_crop(obj):
                    if obj.get("object_type") != "char":
                        return True
                    return (
                        x0 <= (obj["x0"] + obj["x1"]) / 2 <= x1
                        and top <= (obj["top"] + obj["bottom"]) / 2 <= bottom
                    )

                bounded = page.filter(in_crop)
                text = bounded.extract_text(x_tolerance=3, y_tolerance=3, use_text_flow=True) or ""
                raw.append(text)
                text = (
                    text.replace("\r\n", "\n")
                    .replace("\r", "\n")
                    .replace("\u00a0", " ")
                    .replace("\uf000", " ")
                )
                text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]", " ", text)
                pages.append(Page(i + 1, "\n".join(line.rstrip() for line in text.split("\n")).strip()))
                page.close()
        if not any(c.isalnum() for p in pages for c in p.text):
            raise ApiError(422, "PDF_TEXT_UNAVAILABLE", "PDF에서 텍스트를 추출할 수 없습니다.")
        visible = [c for t in raw for c in t if not c.isspace()]
        bad = sum(
            ord(c) < 32 or 127 <= ord(c) <= 255 and c != "·" or 0xE000 <= ord(c) <= 0xF8FF or c == "\ufffd"
            for c in visible
        )
        cid_chars = sum(len(m[0]) for t in raw for m in re.finditer(r"\(cid:\d+\)", t))
        if visible and max(bad, cid_chars) / len(visible) > 0.2:
            raise ApiError(
                422,
                "PDF_TEXT_UNAVAILABLE",
                "PDF 텍스트가 읽을 수 없는 문자로 추출됩니다.",
                failureReason="PDF_TEXT_UNREADABLE",
            )
        return pages
    except ApiError:
        raise
    except Exception as error:
        raise ApiError(422, "PDF_TEXT_UNAVAILABLE", "PDF에서 텍스트를 추출할 수 없습니다.") from error


# Complex vector artwork in large guidebooks is expensive for pdfminer to parse.
# PDFium extracts text from the CropBox/MediaBox intersection without parsing artwork in Python.
FAST_PDF_THRESHOLD = 2 * 1024 * 1024
# PDFium cannot be called concurrently, even for different documents. Keep object
# creation, use, and cleanup under this process-wide lock; return only Python data.
_PDFIUM_LOCK = Lock()


def _extract_pdfium(content):
    raw = []
    with _PDFIUM_LOCK:
        with pdfium.PdfDocument(content) as doc:
            for i in range(len(doc)):
                with closing(doc[i]) as page:
                    with closing(page.get_textpage()) as text_page:
                        raw.append(text_page.get_text_bounded(errors="replace"))
    return raw


def extract(content):
    if len(content) < FAST_PDF_THRESHOLD:
        return _extract_pdfplumber(content)
    pages, raw = [], []
    try:
        with pdfplumber.open(BytesIO(content)) as structure:
            if structure.doc.encryption:
                raise ApiError(422, "PDF_TEXT_UNAVAILABLE", "암호화된 PDF에서는 텍스트를 추출할 수 없습니다.")
        raw = _extract_pdfium(content)
        for i, text in enumerate(raw):
            text = (
                text.replace("\r\n", "\n")
                .replace("\r", "\n")
                .replace("\u00a0", " ")
                .replace("\uf000", " ")
            )
            text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]", " ", text)
            pages.append(Page(i + 1, "\n".join(line.rstrip() for line in text.split("\n")).strip()))
        visible = [c for t in raw for c in t if not c.isspace()]
        if not any(c.isalnum() for c in visible):
            raise ApiError(422, "PDF_TEXT_UNAVAILABLE", "PDF에서 텍스트를 추출할 수 없습니다.")
        bad = sum(
            ord(c) < 32 or 127 <= ord(c) <= 255 and c != "·" or 0xE000 <= ord(c) <= 0xF8FF or c == "\ufffd"
            for c in visible
        )
        if bad / len(visible) > 0.2:
            raise ApiError(
                422,
                "PDF_TEXT_UNAVAILABLE",
                "PDF 텍스트가 읽을 수 없는 문자로 추출됩니다.",
                failureReason="PDF_TEXT_UNREADABLE",
            )
        return pages
    except ApiError:
        raise
    except Exception as error:
        raise ApiError(422, "PDF_TEXT_UNAVAILABLE", "PDF에서 텍스트를 추출할 수 없습니다.") from error
