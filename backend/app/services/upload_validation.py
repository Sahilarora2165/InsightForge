"""Validate the upload stream without extracting document content."""

from codecs import getincrementaldecoder
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from flask import abort
from werkzeug.datastructures import FileStorage

from app.core.config import settings


def validate_upload(file: FileStorage, filename: str) -> None:
    extension = Path(filename).suffix.lower().lstrip(".")
    if extension not in settings.allowed_extensions_list:
        abort(400, "File type not allowed")

    stream = file.stream
    stream.seek(0, 2)
    size = stream.tell()
    stream.seek(0)
    if size == 0:
        abort(400, "Empty document")
    if size > settings.MAX_UPLOAD_SIZE:
        abort(413)

    try:
        if extension == "pdf":
            if not stream.read(5).startswith(b"%PDF-"):
                abort(400, "Invalid PDF header")
        elif extension == "docx":
            try:
                with ZipFile(stream) as archive:
                    archive.getinfo("[Content_Types].xml")
                    archive.getinfo("word/document.xml")
            except (BadZipFile, KeyError):
                abort(400, "Invalid DOCX package")
        elif extension in ("txt", "md"):
            decoder = getincrementaldecoder("utf-8")()
            try:
                while block := stream.read(64 * 1024):
                    if b"\x00" in block:
                        abort(400, "Expected a UTF-8 text file")
                    decoder.decode(block)
                decoder.decode(b"", final=True)
            except UnicodeDecodeError:
                abort(400, "Expected a UTF-8 text file")
    finally:
        stream.seek(0)
