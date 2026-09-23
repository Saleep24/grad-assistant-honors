"""Program matching used by the retrieval boost and program-page citations."""

from grad_assistant.agent.nodes import make_retrieve_node
from grad_assistant.core.models import Chunk, RetrievalResult
from grad_assistant.retrieval.programs import (
    _PROGRAM_TERMS,
    PROGRAM_PAGE_URLS,
    chunk_matches_program,
    program_boost,
)

_PHD_PAGE = (
    "The School of Computing Sciences and Computer Engineering offers the "
    "Doctor of Philosophy degree in Computer Science."
)
_MS_PAGE = "The M.S. degree in Computer Science prepares a student for computing careers."
_ENGLISH_PHD = "The PhD with an emphasis in literature requires letters of recommendation."


def test_subject_and_degree_beats_subject_only():
    assert program_boost("cs_phd", _PHD_PAGE) > program_boost("cs_phd", _MS_PAGE) > 0


def test_wrong_subject_gets_no_boost():
    assert program_boost("cs_phd", _ENGLISH_PHD) == 0.0


def test_no_program_no_boost():
    assert program_boost(None, _PHD_PAGE) == 0.0
    assert program_boost("unknown_slug", _PHD_PAGE) == 0.0


def test_chunk_matches_program():
    assert chunk_matches_program("cs_phd", _PHD_PAGE)
    assert not chunk_matches_program("cs_phd", _ENGLISH_PHD)


def test_every_program_has_a_page_url():
    assert set(PROGRAM_PAGE_URLS) == set(_PROGRAM_TERMS)


def test_program_urls_point_at_usm():
    for url in PROGRAM_PAGE_URLS.values():
        assert url.startswith(("https://catalog.usm.edu/", "https://www.usm.edu/"))


class _Retriever:
    def __init__(self, chunks):
        self.chunks = chunks

    async def retrieve(self, query):
        return [RetrievalResult(chunk=c, score=1.0) for c in self.chunks]


async def test_bulletin_citation_resolves_to_non_cs_program_page():
    chunk = Chunk(
        document_id="d1",
        content="The Doctor of Nursing Practice (DNP) requires 65 credit hours.",
        metadata={"url": "file:///bulletin.pdf", "page": 12},
    )
    retrieve = make_retrieve_node(
        _Retriever([chunk]), canonical_source_url="https://catalog.usm.edu/"
    )
    out = await retrieve({"question": "What are the requirements for the nursing DNP program?"})
    assert out["sources"] == [PROGRAM_PAGE_URLS["nursing_dnp"]]
