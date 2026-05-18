"""BibTeX parsing → list[PaperCreate]."""
from __future__ import annotations

import re

import bibtexparser
from bibtexparser.bparser import BibTexParser

from ..schemas import PaperCreate

_BRACES = re.compile(r"[{}]")
_WS = re.compile(r"\s+")


def _clean(text: str | None) -> str | None:
    if text is None:
        return None
    s = _WS.sub(" ", _BRACES.sub("", text)).strip()
    return s or None


def _parse_authors(raw: str | None) -> list[str]:
    if not raw:
        return []
    parts = re.split(r"\s+and\s+", raw, flags=re.IGNORECASE)
    out: list[str] = []
    for p in parts:
        cleaned = _clean(p)
        if not cleaned:
            continue
        # "Last, First" → "First Last"
        if "," in cleaned and cleaned.count(",") == 1:
            last, first = (s.strip() for s in cleaned.split(",", 1))
            if first:
                cleaned = f"{first} {last}"
        out.append(cleaned)
    return out


def _arxiv_id(entry: dict) -> str | None:
    eprint = _clean(entry.get("eprint"))
    if not eprint:
        return None
    archive = (entry.get("archiveprefix") or entry.get("archivePrefix") or "").lower()
    # Treat as arXiv if archivePrefix says so OR the eprint matches arXiv id shape.
    if archive == "arxiv" or re.match(r"^\d{4}\.\d{4,5}(v\d+)?$", eprint):
        return eprint.split("v")[0] if "v" in eprint else eprint
    return None


def parse_bibtex(text: str) -> list[PaperCreate]:
    parser = BibTexParser(common_strings=True)
    parser.ignore_nonstandard_types = False
    parser.homogenize_fields = True
    db = bibtexparser.loads(text, parser=parser)

    papers: list[PaperCreate] = []
    for entry in db.entries:
        title = _clean(entry.get("title"))
        if not title:
            continue
        year_raw = _clean(entry.get("year")) or ""
        year = int(year_raw) if year_raw.isdigit() else None
        venue = _clean(
            entry.get("journal")
            or entry.get("booktitle")
            or entry.get("publisher")
        )
        papers.append(
            PaperCreate(
                title=title,
                authors=_parse_authors(entry.get("author")),
                year=year,
                venue=venue,
                abstract=_clean(entry.get("abstract")),
                url=_clean(entry.get("url")),
                doi=_clean(entry.get("doi")),
                arxiv_id=_arxiv_id(entry),
            )
        )
    return papers
