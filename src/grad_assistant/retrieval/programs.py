"""Program term tables and catalog page URLs shared by retrieval and citation.

The term tables let retrieval and citation recognise which program a chunk
belongs to without any metadata support from ingestion. The URL map upgrades
citations from the catalog root to the actual program page; extend it one
line at a time as program page URLs are confirmed.
"""

from __future__ import annotations

_PHD_TERMS = ["ph.d", "phd", "doctor of philosophy", "doctoral"]

_PROGRAM_TERMS: dict[str, tuple[list[str], list[str]]] = {
    "cs_phd": (["computer science", "computing sciences"], _PHD_TERMS),
    "cs_ms": (["computer science", "computing sciences"], ["m.s.", "master"]),
    "psych_phd": (["psychology"], _PHD_TERMS),
    "psych_ms": (["psychology"], ["m.s.", "master"]),
    "mba": (["business administration", "mba"], []),
    "nursing_dnp": (["nursing"], ["dnp", "doctor of nursing"]),
    "nursing_phd": (["nursing"], _PHD_TERMS),
    "education_phd": (["education"], ["ph.d", "phd", "ed.d", "doctorate", "doctoral"]),
}

PROGRAM_PAGE_URLS: dict[str, str] = {
    "cs_phd": "https://catalog.usm.edu/preview_program.php?catoid=40&poid=19471",
    "cs_ms": "https://catalog.usm.edu/preview_program.php?catoid=40&poid=19472",
    # catalog.usm.edu is WAF-gated to scripts, so non-CS entries use live usm.edu pages
    "psych_phd": "https://www.usm.edu/graduate-programs/psychology-clinical.php",
    "psych_ms": "https://www.usm.edu/graduate-programs/counseling-psychology.php",
    "mba": "https://www.usm.edu/graduate-programs/business-administration.php",
    "nursing_dnp": "https://www.usm.edu/graduate-programs/nursing-clinical.php",
    "nursing_phd": "https://www.usm.edu/graduate-programs/nursing-leadership.php",
    "education_phd": "https://www.usm.edu/graduate-programs/educational-administration.php",
}


def chunk_matches_program(program: str | None, content: str) -> bool:
    return program_boost(program, content) > 0


def program_boost(program: str | None, content: str) -> float:
    """0 for no match, 1.0 for subject match, 2.5 for subject and degree."""
    if not program or program not in _PROGRAM_TERMS:
        return 0.0
    subjects, degrees = _PROGRAM_TERMS[program]
    text = content.lower()
    if not any(s in text for s in subjects):
        return 0.0
    if degrees and any(d in text for d in degrees):
        return 2.5
    return 1.0
