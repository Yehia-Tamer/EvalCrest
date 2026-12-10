from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field
from pypdf import PdfReader
from pypdf.errors import PdfReadError


class Chunk(BaseModel):
    """One page of a corpus document, with the source ID the target uses to cite it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source_id: str
    filename: str
    page: int = Field(ge=1)
    text: str


class CorpusError(Exception):
    """The corpus folder can't be read: missing, empty, or a broken PDF."""


def load_corpus(folder: Path) -> list[Chunk]:
    """Read every PDF in a folder into one chunk per non-empty page."""
    if not folder.is_dir():
        raise CorpusError(f"{folder}: not a folder")
    pdfs = sorted(folder.glob("*.pdf"))
    if not pdfs:
        raise CorpusError(f"{folder}: no PDF files")

    chunks: list[Chunk] = []
    for pdf in pdfs:
        try:
            reader = PdfReader(pdf)
        except PdfReadError as e:
            raise CorpusError(f"{pdf.name}: {str(e)}") from e
        for number, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").strip()
            if not text:
                continue
            chunks.append(
                Chunk(source_id=f"{pdf.name}:p{number}", filename=pdf.name, page=number, text=text)
            )

    if not chunks:
        raise CorpusError(f"{folder}: no text found (scanned PDFs need OCR)")
    return chunks
