"""Page numbers flow from PDF extraction through chunking into citations."""

import pymupdf

from grad_assistant.agent.nodes import make_retrieve_node
from grad_assistant.core.models import Chunk, Document, RetrievalResult
from grad_assistant.crawl.pdf_extractor import PDFExtractor
from grad_assistant.ingest.chunker import SemanticChunker

CANONICAL = "https://catalog.usm.edu/index.php?catoid=39"


def _make_pdf(path, pages):
    pdf = pymupdf.open()
    for text in pages:
        page = pdf.new_page()
        page.insert_text((72, 72), text)
    pdf.save(str(path))
    pdf.close()


async def test_extractor_records_page_texts(tmp_path):
    pdf_path = tmp_path / "bulletin.pdf"
    _make_pdf(pdf_path, ["Admission requirements for graduate study.", "Time limits for degrees."])
    docs = await PDFExtractor().load([pdf_path])
    assert len(docs) == 1
    page_texts = docs[0].metadata["page_texts"]
    assert [n for n, _ in page_texts] == [1, 2]
    assert "Admission requirements" in page_texts[0][1]
    assert "Time limits" in page_texts[1][1]


def test_chunker_tags_chunks_with_pages():
    doc = Document(
        url="file:///bulletin.pdf",
        title="Bulletin",
        content="ignored when page_texts present",
        metadata={"page_texts": [
            [4, "# Admissions\nApplicants need a bachelor's degree."],
            [5, "Applicants also need transcripts and letters."],
        ]},
    )
    chunks = SemanticChunker().chunk_document(doc)
    assert [c.metadata["page"] for c in chunks] == [4, 5]
    # the headerless page 5 text continues the Admissions section
    assert all(c.metadata["section"] == "Admissions" for c in chunks)


def test_chunker_without_page_texts_unchanged():
    doc = Document(
        url="https://www.usm.edu/x",
        title="Page",
        content="# Header\nSome web page text.",
        metadata={},
    )
    chunks = SemanticChunker().chunk_document(doc)
    assert len(chunks) == 1
    assert "page" not in chunks[0].metadata


class _Retriever:
    def __init__(self, chunks):
        self.chunks = chunks

    async def retrieve(self, query):
        return [RetrievalResult(chunk=c, score=1.0) for c in self.chunks]


async def test_retrieve_node_cites_bulletin_page():
    chunk = Chunk(
        document_id="d1",
        content="Applicants need transcripts.",
        metadata={"url": "file:///bulletin.pdf", "page": 41},
    )
    retrieve = make_retrieve_node(_Retriever([chunk]), canonical_source_url=CANONICAL)
    out = await retrieve({"question": "What documents do applicants need?"})
    assert out["sources"] == [f"{CANONICAL}#gb-page=41"]


async def test_retrieve_node_without_page_uses_plain_canonical():
    chunk = Chunk(
        document_id="d1",
        content="Applicants need transcripts.",
        metadata={"url": "file:///bulletin.pdf"},
    )
    retrieve = make_retrieve_node(_Retriever([chunk]), canonical_source_url=CANONICAL)
    out = await retrieve({"question": "What documents do applicants need?"})
    assert out["sources"] == [CANONICAL]


async def test_retrieve_node_labels_passages_with_scope():
    chunk = Chunk(
        document_id="d1",
        content="Certificates must be completed within 4 years.",
        metadata={
            "url": "file:///bulletin.pdf",
            "title": "Graduate Bulletin",
            "section": "School of Leadership - Nursing Certificates",
            "page": 88,
        },
    )
    retrieve = make_retrieve_node(_Retriever([chunk]), canonical_source_url=CANONICAL)
    out = await retrieve({"question": "What is the certificate time limit?"})
    assert out["context"].startswith(
        "[Source 1: Graduate Bulletin - School of Leadership - Nursing Certificates, page 88]\n"
    )
    assert "within 4 years" in out["context"]


async def test_retrieve_node_numbers_source_even_without_metadata():
    chunk = Chunk(document_id="d1", content="Plain text.", metadata={})
    retrieve = make_retrieve_node(_Retriever([chunk]), canonical_source_url=CANONICAL)
    out = await retrieve({"question": "q"})
    assert out["context"] == "[Source 1]\nPlain text."


async def test_retrieve_node_unlabeled_when_no_source_resolves():
    chunk = Chunk(document_id="d1", content="Plain text.", metadata={})
    retrieve = make_retrieve_node(_Retriever([chunk]))
    out = await retrieve({"question": "q"})
    assert out["context"] == "Plain text."
    assert out["sources"] == []
