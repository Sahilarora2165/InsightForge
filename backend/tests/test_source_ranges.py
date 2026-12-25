import fitz
import pytest
from docx import Document

from app.services.ingest import DocumentProcessingError, IngestService


def test_pages_and_exact_ranges(tmp_path):
    path = tmp_path / "two.pdf"
    with fitz.open() as pdf:
        for label in ("First!", "Second?"):
            pdf.new_page().insert_text((40, 40), label)
        pdf.save(path)
    service = IngestService()
    pages, count = service._extract_text(str(path), "pdf")
    chunks = service._chunk_text(pages, path.name)
    assert count == 2 and [c["page"] for c in chunks] == [1, 2]
    with fitz.open(path) as pdf:
        for i, c in enumerate(chunks):
            assert c["text"] == pdf[i].get_text()[c["start"] : c["end"]]


@pytest.mark.parametrize("suffix", ["txt", "md"])
def test_long_unicode_and_sections(tmp_path, suffix):
    path = tmp_path / f"test.{suffix}"
    text = (
        "# Part A\r\n\r\n" + ("€😀ab!?  " * 180) + "\r\n# Second\r\n<|endoftext|> 12.50"
    )
    path.write_bytes(text.encode())
    service = IngestService()
    service.chunk_size, service.chunk_overlap = 35, 6
    pages, _ = service._extract_text(str(path), suffix)
    chunks = service._chunk_text(pages, path.name)
    cursor = 0
    for row in chunks:
        assert row["start"] <= cursor < row["end"]
        cursor = row["end"]
        assert row["text"] == text[row["start"] : cursor]
        assert (
            len(service.tokenizer.encode_ordinary(row["text"]))
            == row["token_count"]
            <= 35
        )
    assert cursor == len(text)
    if suffix == "md":
        assert chunks[-1]["section"] == "# Second"


def test_table_in_reading_order(tmp_path):
    path = tmp_path / "table.docx"
    doc = Document()
    doc.add_heading("Fees", 1)
    table = doc.add_table(rows=2, cols=2)
    for row, values in zip(
        table.rows, [("Code", "USD"), ("A-3", "10.50")], strict=True
    ):
        for cell, value in zip(row.cells, values, strict=True):
            cell.text = value
    doc.add_paragraph("End.")
    doc.save(path)
    service = IngestService()
    pages, _ = service._extract_text(str(path), "docx")
    chunks = service._chunk_text(pages, path.name)
    assert "".join(c["text"] for c in chunks) == "Fees\nCode\tUSD\nA-3\t10.50\nEnd."
    assert chunks[0]["table_header"] == "Code\tUSD"
    assert chunks[0]["section"] == "Fees"


def test_empty_scan(tmp_path):
    path = tmp_path / "scan.pdf"
    with fitz.open() as pdf:
        pdf.new_page().draw_rect((20, 20, 100, 100))
        pdf.save(path)
    with pytest.raises(DocumentProcessingError, match="OCR"):
        IngestService()._extract_text(str(path), "pdf")


def test_partly_scanned_pdf_cannot_silently_drop_page(tmp_path):
    path = tmp_path / "mixed.pdf"
    with fitz.open() as pdf:
        cover = pdf.new_page()
        cover.insert_text((40, 40), "Visible text")
        image = cover.get_pixmap()
        page = pdf.new_page()
        page.insert_image(page.rect, pixmap=image)
        pdf.save(path)
    with pytest.raises(DocumentProcessingError, match="OCR"):
        IngestService()._extract_text(str(path), "pdf")


def test_large_markdown_table_retains_header_and_exact_slices(tmp_path):
    path = tmp_path / "prices.md"
    text = "# Rates\nCode | USD\n--- | ---\n" + "ABC-123 | 1.00\n" * 200
    path.write_text(text)
    service = IngestService()
    blocks, _ = service._extract_text(str(path), "md")
    chunks = service._chunk_text(blocks, path.name)
    assert len(chunks) > 3
    for row in chunks[1:]:
        assert row["section"] == "# Rates"
        assert row["table_header"] == "Code | USD"
        assert row["text"] == text[row["start"] : row["end"]]
