"""Parses one untrusted file. Run as a separate process: see services/documents.py.

Usage: python -m app.tools.document_parser KIND PATH    (prints JSON)
"""

import json
import sys
import zipfile

MAX_PAGES = 500
MAX_CHARS = 2_000_000
MAX_UNZIPPED = 100 * 1024 * 1024
MAX_ENTRIES = 5000


class ParseError(Exception):
    """Message is safe to show to the user."""


def parse_pdf(path: str) -> list[str]:
    import logging

    from pypdf import PdfReader

    logging.getLogger("pypdf").setLevel(logging.ERROR)  # warnings would go to our output
    reader = PdfReader(path)
    if reader.is_encrypted and not reader.decrypt(""):
        raise ParseError("This PDF is password protected.")
    if len(reader.pages) > MAX_PAGES:
        raise ParseError(f"This PDF has more than {MAX_PAGES} pages.")
    pages, total = [], 0
    for page in reader.pages:
        pages.append(page.extract_text() or "")
        total += len(pages[-1])
        if total > MAX_CHARS:
            raise ParseError("This document contains too much text.")
    return pages


def parse_docx(path: str) -> str:
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        if len(entries) > MAX_ENTRIES or sum(e.file_size for e in entries) > MAX_UNZIPPED:
            raise ParseError("This document is too large when unpacked.")
    import docx
    from docx.table import Table

    parts = []
    for block in docx.Document(path).iter_inner_content():
        if isinstance(block, Table):
            parts += [" | ".join(cell.text.strip() for cell in row.cells) for row in block.rows]
        else:
            parts.append(block.text)
    return "\n\n".join(p for p in parts if p.strip())


def parse_text(path: str) -> str:
    with open(path, "rb") as file:
        try:
            return file.read().decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ParseError("Text files must use UTF-8.") from exc


def main(kind: str, path: str) -> dict:
    try:
        if kind == "pdf":
            return {"pages": parse_pdf(path)}
        text = parse_docx(path) if kind == "docx" else parse_text(path)
        if len(text) > MAX_CHARS:
            raise ParseError("This document contains too much text.")
        return {"text": text}
    except ParseError as exc:
        return {"error": str(exc)}
    except Exception:  # noqa: BLE001 - parsers raise anything on hostile files
        return {"error": "This file is damaged or is not the type its name says."}


if __name__ == "__main__":
    # ASCII output, so the console encoding cannot change the text.
    sys.stdout.write(json.dumps(main(sys.argv[1], sys.argv[2])))
