"""Paper metadata fetchers.

Resolves a free-form query into structured paper metadata by trying, in order:
  1. arXiv (if query looks like an arXiv id or arxiv URL)
  2. CrossRef (if query looks like a DOI or DOI URL)
  3. Semantic Scholar by title (free text)
"""
from __future__ import annotations

import re
from xml.etree import ElementTree as ET

import httpx

from ..schemas import FetchResult, ReferenceCandidate

USER_AGENT = "PaperGraph/0.1 (mailto:contact@papergraph.local)"
TIMEOUT = httpx.Timeout(15.0, connect=5.0)

ARXIV_ABS_RE = re.compile(r"arxiv\.org/(?:abs|pdf)/([\w\-./]+?)(?:v\d+)?(?:\.pdf)?(?:[?#].*)?$", re.I)
ARXIV_ID_RE = re.compile(r"^(?:arxiv:)?(\d{4}\.\d{4,5}|[a-z\-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?$", re.I)
DOI_URL_RE = re.compile(r"^(?:https?://)?(?:dx\.)?doi\.org/(.+)$", re.I)
DOI_RE = re.compile(r"^10\.\d{4,9}/[^\s]+$")


def _looks_like_arxiv(q: str) -> str | None:
    q = q.strip()
    m = ARXIV_ABS_RE.search(q)
    if m:
        return m.group(1)
    m = ARXIV_ID_RE.match(q)
    if m:
        return m.group(1)
    return None


def _looks_like_doi(q: str) -> str | None:
    q = q.strip()
    m = DOI_URL_RE.match(q)
    if m:
        return m.group(1)
    if DOI_RE.match(q):
        return q
    return None


async def fetch_arxiv(arxiv_id: str) -> FetchResult | None:
    url = "https://export.arxiv.org/api/query"
    params = {"id_list": arxiv_id, "max_results": 1}
    try:
        async with httpx.AsyncClient(
            timeout=TIMEOUT, headers={"User-Agent": USER_AGENT}, follow_redirects=True
        ) as client:
            r = await client.get(url, params=params)
    except httpx.HTTPError:
        return None
    if r.status_code != 200:
        return None
    ns = {"a": "http://www.w3.org/2005/Atom"}
    root = ET.fromstring(r.text)
    entry = root.find("a:entry", ns)
    if entry is None:
        return None
    title_el = entry.find("a:title", ns)
    title = (title_el.text or "").strip() if title_el is not None else arxiv_id
    summary_el = entry.find("a:summary", ns)
    abstract = (summary_el.text or "").strip() if summary_el is not None else None
    authors = [
        (a.findtext("a:name", default="", namespaces=ns) or "").strip()
        for a in entry.findall("a:author", ns)
    ]
    authors = [a for a in authors if a]
    published = entry.findtext("a:published", default="", namespaces=ns)
    year = int(published[:4]) if published[:4].isdigit() else None
    abs_link = next(
        (
            link.get("href")
            for link in entry.findall("a:link", ns)
            if link.get("rel") == "alternate"
        ),
        f"https://arxiv.org/abs/{arxiv_id}",
    )
    doi_el = entry.find("{http://arxiv.org/schemas/atom}doi")
    doi = (doi_el.text or "").strip() if doi_el is not None and doi_el.text else None
    return FetchResult(
        title=title,
        authors=authors,
        year=year,
        venue="arXiv",
        abstract=abstract,
        url=abs_link,
        doi=doi,
        arxiv_id=arxiv_id,
        source="arxiv",
    )


async def fetch_crossref(doi: str) -> FetchResult | None:
    url = f"https://api.crossref.org/works/{doi}"
    try:
        async with httpx.AsyncClient(
            timeout=TIMEOUT, headers={"User-Agent": USER_AGENT}, follow_redirects=True
        ) as client:
            r = await client.get(url)
    except httpx.HTTPError:
        return None
    if r.status_code != 200:
        return None
    msg = r.json().get("message") or {}
    titles = msg.get("title") or []
    title = titles[0].strip() if titles else doi
    authors = [
        " ".join(p for p in [a.get("given"), a.get("family")] if p).strip()
        for a in msg.get("author", [])
    ]
    authors = [a for a in authors if a]
    year_parts = (msg.get("issued") or {}).get("date-parts") or [[None]]
    year = year_parts[0][0] if year_parts and year_parts[0] else None
    venue = None
    for key in ("container-title", "publisher"):
        v = msg.get(key)
        if v:
            venue = v[0] if isinstance(v, list) else v
            break
    abstract = msg.get("abstract")
    if abstract:
        abstract = re.sub(r"<[^>]+>", "", abstract).strip()
    return FetchResult(
        title=title,
        authors=authors,
        year=year,
        venue=venue,
        abstract=abstract,
        url=msg.get("URL") or f"https://doi.org/{doi}",
        doi=doi,
        source="crossref",
    )


async def fetch_semantic_scholar(query: str) -> FetchResult | None:
    url = "https://api.semanticscholar.org/graph/v1/paper/search"
    params = {
        "query": query,
        "limit": 1,
        "fields": "title,authors,year,venue,abstract,url,externalIds",
    }
    try:
        async with httpx.AsyncClient(
            timeout=TIMEOUT, headers={"User-Agent": USER_AGENT}, follow_redirects=True
        ) as client:
            r = await client.get(url, params=params)
    except httpx.HTTPError:
        return None
    if r.status_code != 200:
        return None
    data = r.json().get("data") or []
    if not data:
        return None
    p = data[0]
    ext = p.get("externalIds") or {}
    return FetchResult(
        title=(p.get("title") or "").strip() or query,
        authors=[a.get("name", "") for a in (p.get("authors") or []) if a.get("name")],
        year=p.get("year"),
        venue=p.get("venue"),
        abstract=p.get("abstract"),
        url=p.get("url"),
        doi=ext.get("DOI"),
        arxiv_id=ext.get("ArXiv"),
        semantic_scholar_id=p.get("paperId"),
        source="semantic_scholar",
    )


async def fetch_s2_by_id(lookup_id: str) -> FetchResult | None:
    """Fetch a paper directly from Semantic Scholar by external ID.

    `lookup_id` is in S2's lookup format: e.g. `ARXIV:2507.10613`, `DOI:10.x/y`,
    or a raw S2 paperId. Used as a fallback when the primary source (arXiv,
    CrossRef) is slow or down.
    """
    url = f"https://api.semanticscholar.org/graph/v1/paper/{lookup_id}"
    params = {"fields": "title,authors,year,venue,abstract,url,externalIds"}
    try:
        async with httpx.AsyncClient(
            timeout=TIMEOUT, headers={"User-Agent": USER_AGENT}, follow_redirects=True
        ) as client:
            r = await client.get(url, params=params)
    except httpx.HTTPError:
        return None
    if r.status_code != 200:
        return None
    p = r.json()
    title = (p.get("title") or "").strip()
    if not title:
        return None
    ext = p.get("externalIds") or {}
    return FetchResult(
        title=title,
        authors=[a.get("name", "") for a in (p.get("authors") or []) if a.get("name")],
        year=p.get("year"),
        venue=p.get("venue"),
        abstract=p.get("abstract"),
        url=p.get("url"),
        doi=ext.get("DOI"),
        arxiv_id=ext.get("ArXiv"),
        semantic_scholar_id=p.get("paperId"),
        source="semantic_scholar",
    )


async def fetch_metadata(query: str) -> FetchResult | None:
    """Resolve a query to paper metadata, trying sources in priority order.

    Each source is tried independently and a transient failure (timeout, 5xx,
    rate-limit) falls through to the next — so a flaky arXiv or CrossRef
    doesn't break paper add when S2 has the same paper indexed.
    """
    arxiv_id = _looks_like_arxiv(query)
    if arxiv_id:
        result = await fetch_arxiv(arxiv_id)
        if result:
            return result
        # arXiv flaked — ask S2 by the same ID instead of giving up.
        result = await fetch_s2_by_id(f"ARXIV:{arxiv_id}")
        if result:
            return result
        # Both ID lookups failed. Do NOT fall through to free-text search:
        # passing the arXiv ID as a search query returns whatever paper happens
        # to mention that ID in its abstract, silently corrupting the user's
        # graph with a different paper.
        return None

    doi = _looks_like_doi(query)
    if doi:
        result = await fetch_crossref(doi)
        if result:
            return result
        result = await fetch_s2_by_id(f"DOI:{doi}")
        if result:
            return result
        return None

    return await fetch_semantic_scholar(query)


def _s2_lookup_id(s2_id: str | None, doi: str | None, arxiv_id: str | None) -> str | None:
    if s2_id:
        return s2_id
    if doi:
        return f"DOI:{doi}"
    if arxiv_id:
        return f"ARXIV:{arxiv_id}"
    return None


async def _fetch_s2_related(
    lookup_id: str, kind: str, inner_field: str, limit: int
) -> list[ReferenceCandidate]:
    url = f"https://api.semanticscholar.org/graph/v1/paper/{lookup_id}/{kind}"
    params = {
        "limit": min(limit, 1000),
        "fields": "title,authors,year,venue,abstract,externalIds,url",
    }
    try:
        async with httpx.AsyncClient(
            timeout=TIMEOUT, headers={"User-Agent": USER_AGENT}, follow_redirects=True
        ) as client:
            r = await client.get(url, params=params)
    except httpx.HTTPError:
        return []
    if r.status_code != 200:
        return []
    items = r.json().get("data") or []
    out: list[ReferenceCandidate] = []
    for it in items:
        inner = it.get(inner_field) or {}
        title = (inner.get("title") or "").strip()
        if not title:
            continue
        ext = inner.get("externalIds") or {}
        out.append(
            ReferenceCandidate(
                title=title,
                authors=[a.get("name", "") for a in (inner.get("authors") or []) if a.get("name")],
                year=inner.get("year"),
                venue=inner.get("venue"),
                abstract=inner.get("abstract"),
                url=inner.get("url"),
                doi=ext.get("DOI"),
                arxiv_id=ext.get("ArXiv"),
                semantic_scholar_id=inner.get("paperId"),
            )
        )
    return out


async def fetch_s2_references(lookup_id: str, limit: int = 100) -> list[ReferenceCandidate]:
    """Fetch papers cited *by* the given paper from Semantic Scholar."""
    return await _fetch_s2_related(lookup_id, "references", "citedPaper", limit)


async def fetch_s2_citations(lookup_id: str, limit: int = 100) -> list[ReferenceCandidate]:
    """Fetch papers that cite the given paper from Semantic Scholar."""
    return await _fetch_s2_related(lookup_id, "citations", "citingPaper", limit)
