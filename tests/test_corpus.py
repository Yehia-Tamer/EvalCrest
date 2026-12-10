import shutil
from pathlib import Path

import pytest

from evalcrest.corpus import CorpusError, load_corpus
from evalcrest.targets.studybuddy import map_sources

FIXTURE = Path(__file__).parent / "fixtures" / "three_pages.pdf"


def test_non_empty_pages_become_chunks(tmp_path: Path) -> None:
    shutil.copy(FIXTURE, tmp_path / "three_pages.pdf")

    chunks = load_corpus(tmp_path)

    assert [c.source_id for c in chunks] == ["three_pages.pdf:p1", "three_pages.pdf:p3"]


def test_text_is_extracted(tmp_path: Path) -> None:
    shutil.copy(FIXTURE, tmp_path / "three_pages.pdf")

    chunks = load_corpus(tmp_path)

    assert "F = ma" in chunks[1].text


def test_id_matches_adapter(tmp_path: Path) -> None:
    shutil.copy(FIXTURE, tmp_path / "three_pages.pdf")

    chunks = load_corpus(tmp_path)

    assert (
        map_sources([{"source_type": "pdf", "filename": "three_pages.pdf", "page": 3}])[0].source_id
        == chunks[1].source_id
    )


def test_files_load_in_name_order(tmp_path: Path) -> None:
    shutil.copy(FIXTURE, tmp_path / "b.pdf")
    shutil.copy(FIXTURE, tmp_path / "a.pdf")

    chunks = load_corpus(tmp_path)

    assert chunks[0].filename == "a.pdf"


def test_non_pdf_files_are_ignored(tmp_path: Path) -> None:
    shutil.copy(FIXTURE, tmp_path / "three_pages.pdf")
    shutil.copy(FIXTURE, tmp_path / "notes.txt")

    chunks = load_corpus(tmp_path)

    assert len(chunks) == 2


def test_missing_folder_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(CorpusError, match="not a folder"):
        load_corpus(tmp_path / "nope")


def test_folder_without_pdfs_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(CorpusError, match="no PDF files"):
        load_corpus(tmp_path)


def test_broken_pdf_is_rejected(tmp_path: Path) -> None:
    (tmp_path / "bad.pdf").write_bytes(b"not a pdf")

    with pytest.raises(CorpusError) as exc_info:
        load_corpus(tmp_path)

    assert "bad.pdf" in str(exc_info.value)
