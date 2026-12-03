from io import BytesIO
from pathlib import Path
import re
from zipfile import BadZipFile, LargeZipFile, ZipFile

from docx import Document
from docx.opc.exceptions import PackageNotFoundError
from lxml.etree import XMLSyntaxError
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from ..service import ChatbotError

MAX_DOCUMENT_BYTES = 5 * 1024 * 1024
MAX_EXTRACTED_CHARACTERS = 30_000
MAX_PDF_PAGES = 100
MAX_DOCX_ENTRIES = 1_000
MAX_DOCX_UNCOMPRESSED_BYTES = 25 * 1024 * 1024
SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt"}


def _extract_pdf(content):
    try:
        reader = PdfReader(BytesIO(content), strict=False)
        if reader.is_encrypted:
            raise ChatbotError(
                "encrypted_document",
                "This PDF is password-protected. Remove its password before uploading.",
                400,
            )
        if len(reader.pages) > MAX_PDF_PAGES:
            raise ChatbotError(
                "document_too_long",
                "This PDF has too many pages. Split it into smaller documents and try again.",
                413,
            )
        return "\n\n".join(page.extract_text() or "" for page in reader.pages)
    except ChatbotError:
        raise
    except (PdfReadError, ValueError, OSError, UnicodeDecodeError) as error:
        raise ChatbotError(
            "invalid_document",
            "This PDF could not be read. Check that it is a valid PDF and try again.",
            400,
        ) from error


def _extract_docx(content):
    try:
        with ZipFile(BytesIO(content)) as archive:
            entries = archive.infolist()
            if (
                len(entries) > MAX_DOCX_ENTRIES
                or sum(entry.file_size for entry in entries) > MAX_DOCX_UNCOMPRESSED_BYTES
            ):
                raise ChatbotError(
                    "document_too_large",
                    "The document expands beyond the supported size. Please use a smaller file.",
                    413,
                )
            if "word/document.xml" not in archive.namelist():
                raise ChatbotError(
                    "invalid_document",
                    "This does not appear to be a valid DOCX document.",
                    400,
                )
        document = Document(BytesIO(content))
    except ChatbotError:
        raise
    except (BadZipFile, LargeZipFile, PackageNotFoundError, XMLSyntaxError, ValueError) as error:
        raise ChatbotError(
            "invalid_document",
            "This Word document could not be read. Check that it is a valid DOCX file.",
            400,
        ) from error

    text_blocks = [
        paragraph.text.strip()
        for paragraph in document.paragraphs
        if paragraph.text.strip()
    ]
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells]
            if any(cells):
                text_blocks.append(" | ".join(cells))
    return "\n".join(text_blocks)


def extract_document_text(filename, content):
    if not isinstance(content, bytes) or not content:
        raise ChatbotError(
            "empty_document",
            "The selected file is empty. Choose a document that contains text.",
            400,
        )
    if len(content) > MAX_DOCUMENT_BYTES:
        raise ChatbotError(
            "document_too_large",
            "The file must be 5 MB or smaller.",
            413,
        )

    extension = Path(filename or "").suffix.casefold()
    if extension not in SUPPORTED_EXTENSIONS:
        raise ChatbotError(
            "unsupported_file_type",
            "Upload a PDF, DOCX, or TXT file.",
            400,
        )

    if extension == ".pdf":
        if not content.startswith(b"%PDF-"):
            raise ChatbotError(
                "invalid_document",
                "This file does not appear to be a valid PDF.",
                400,
            )
        text = _extract_pdf(content)
    elif extension == ".docx":
        text = _extract_docx(content)
    else:
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise ChatbotError(
                "invalid_document",
                "TXT files must use UTF-8 text encoding.",
                400,
            ) from error

    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not text:
        raise ChatbotError(
            "no_extractable_text",
            "No selectable text was found. Scanned PDFs need OCR, which is not supported yet.",
            422,
        )
    if len(text) > MAX_EXTRACTED_CHARACTERS:
        raise ChatbotError(
            "document_text_too_long",
            "This document contains too much text to summarize at once. Split it into smaller documents.",
            413,
        )
    return text
