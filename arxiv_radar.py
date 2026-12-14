#!/usr/bin/env python3
"""
Frontier Paper Radar (v3.0) — Multi-Source (arXiv + OpenAlex)
-------------------------------------------------------------
Design principle: Decouple deterministic fetching ("hands") from AI Agent analysis ("brain").
- Zero external dependencies (Python 3 standard library only, zero required API keys)
- Multi-source unified schema: arXiv (CS/AI preprints) + OpenAlex (IEEE/Optica/Nature journals & citations)
- Cross-source deduplication (arXiv ID + DOI + normalized title)
- Word-boundary relevance scoring & noise filtering (eliminates false positives like `ris` in `Characteristic`)
- Incremental deduplication via `seen_ids.json` (`--only-new`, `--mark-seen`)
- Dynamic topic management (`--add-topic`, `--list-topics`), Markdown digest export (`--md`), PDF download (`--download`)
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

__version__ = "3.0.0"

ARXIV_API_URL = "https://export.arxiv.org/api/query"
OPENALEX_API_URL = "https://api.openalex.org/works"
VALID_SOURCES = ("arxiv", "openalex")
ATOM_NS = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
FIELD_PREFIX_RE = re.compile(r"\b(?:all|ti|au|abs|co|jr|cat|rn|id):")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_TOPICS_FILE = BASE_DIR / "topics.json"
DEFAULT_SEEN_FILE = BASE_DIR / "seen_ids.json"
DEFAULT_PAPERS_DIR = BASE_DIR / "papers"


def contains_cjk(text: str) -> bool:
    return bool(CJK_RE.search(text))


def clean_whitespace(text: str | None) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", text).strip()


def normalize_arxiv_id(raw: str) -> str:
    """Accept bare ID (`2612.19034`, `2612.19034v1`) or full arXiv URL and return base ID."""
    s = raw.strip()
    if "/abs/" in s:
        s = s.rsplit("/abs/", 1)[-1]
    elif "/pdf/" in s:
        s = s.rsplit("/pdf/", 1)[-1]
    s = re.sub(r"\.pdf$", "", s, flags=re.IGNORECASE)
    s = re.sub(r"v\d+$", "", s)
    return s.strip()


def normalize_doi(raw: str | None) -> str:
    if not raw:
        return ""
    s = raw.strip().lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if s.startswith(prefix):
            s = s[len(prefix) :]
    return s.strip()


def normalize_title_key(title: str) -> str:
    """Canonical lowercase alphanumeric key for cross-source title deduplication."""
    return re.sub(r"[^a-z0-9]+", "", title.lower())


def slugify_title(title: str, max_len: int = 60) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", title).strip("_").lower()
    return slug[:max_len].rstrip("_") or "paper"


def term_matches(term: str, text_lower: str) -> bool:
    """Whole-token / phrase boundary matching so `ris` never matches `characteristic`."""
    t = term.strip().lower()
    if not t:
        return False
    pattern = rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])"
    return bool(re.search(pattern, text_lower))


def build_arxiv_search_query(query: str, category: str | None = None) -> str:
    """Convert a user/agent English query into valid arXiv search_query syntax."""
    q = query.strip()
    if not FIELD_PREFIX_RE.search(q):
        tokens = re.findall(r'"[^"]+"|\(|\)|\bANDNOT\b|\bAND\b|\bOR\b|[^\s()]+', q)
        mapped = []
        for tok in tokens:
            if tok in ("(", ")", "AND", "OR", "ANDNOT"):
                mapped.append(tok)
            else:
                mapped.append(f"all:{tok}")
        q = " ".join(mapped)

    if category:
        cats = [c.strip() for c in category.split(",") if c.strip()]
        if len(cats) == 1:
            cat_expr = f"cat:{cats[0]}"
        else:
            cat_expr = "(" + " OR ".join(f"cat:{c}" for c in cats) + ")"
        q = f"({q}) AND {cat_expr}"
    return q


def build_openalex_search_query(query: str) -> str:
    """Convert an arXiv-style or natural English query into clean OpenAlex search text."""
    q = FIELD_PREFIX_RE.sub("", query.strip())
    # OpenAlex supports boolean OR/AND with quotes; clean up any leftover parentheses/extra spaces.
    q = re.sub(r"\bANDNOT\b", "NOT", q)
    return clean_whitespace(q)


def rebuild_openalex_abstract(inverted_index: dict[str, list[int]] | None) -> str:
    """Reconstruct plain-text abstract from OpenAlex abstract_inverted_index."""
    if not inverted_index or not isinstance(inverted_index, dict):
        return ""
    pairs: list[tuple[int, str]] = []
    for word, positions in inverted_index.items():
        if not isinstance(positions, list):
            continue
        for pos in positions:
            pairs.append((pos, word))
    pairs.sort(key=lambda x: x[0])
    return clean_whitespace(" ".join(w for _, w in pairs))


def http_get(url: str, timeout: int = 25, retries: int = 3, backoff: float = 1.5) -> bytes:
    """HTTP GET with polite User-Agent and exponential backoff on transient failures."""
    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": f"arxiv-radar/{__version__} (https://github.com/mmmlikestomato/arxiv-radar)",
                "Accept": "application/json, application/atom+xml, application/pdf, */*",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            last_err = e
            # Retry only on rate limit or server errors; fail fast on 400/403/404.
            if e.code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(backoff * attempt)
                continue
            raise
        except (urllib.error.URLError, TimeoutError) as e:
            last_err = e
            if attempt < retries:
                time.sleep(backoff * attempt)
                continue
            raise
    assert last_err is not None
    raise last_err


def parse_arxiv_atom(xml_bytes: bytes) -> list[dict]:
    """Parse arXiv Atom XML response into the unified v3 paper schema."""
    root = ET.fromstring(xml_bytes)
    papers: list[dict] = []

    for entry in root.findall("atom:entry", ATOM_NS):
        raw_id = clean_whitespace(entry.findtext("atom:id", default="", namespaces=ATOM_NS))
        short_id = raw_id.rsplit("/abs/", 1)[-1]
        base_id = re.sub(r"v\d+$", "", short_id)

        title = clean_whitespace(entry.findtext("atom:title", default="", namespaces=ATOM_NS))
        summary = clean_whitespace(entry.findtext("atom:summary", default="", namespaces=ATOM_NS))
        published = clean_whitespace(entry.findtext("atom:published", default="", namespaces=ATOM_NS))
        updated = clean_whitespace(entry.findtext("atom:updated", default="", namespaces=ATOM_NS))
        doi = normalize_doi(entry.findtext("arxiv:doi", default="", namespaces=ATOM_NS))

        authors = [
            clean_whitespace(a.findtext("atom:name", default="", namespaces=ATOM_NS))
            for a in entry.findall("atom:author", ATOM_NS)
        ]
        categories = [
            c.attrib["term"]
            for c in entry.findall("atom:category", ATOM_NS)
            if "term" in c.attrib
        ]

        pdf_url = ""
        for link in entry.findall("atom:link", ATOM_NS):
            if link.attrib.get("title") == "pdf" or link.attrib.get("type") == "application/pdf":
                pdf_url = link.attrib.get("href", "")
                break
        if not pdf_url and base_id:
            pdf_url = f"https://arxiv.org/pdf/{base_id}.pdf"

        papers.append(
            {
                "source": "arxiv",
                "id": base_id,
                "arxiv_id": base_id,
                "doi": doi,
                "title": title,
                "authors": authors,
                "published": published,
                "updated": updated,
                "venue": "arXiv",
                "cited_by_count": 0,
                "is_oa": True,
                "categories": categories,
                "summary": summary,
                "url": f"https://arxiv.org/abs/{base_id}" if base_id else raw_id,
                "pdf_url": pdf_url,
            }
        )

    return papers


def parse_openalex_works(json_bytes: bytes) -> list[dict]:
    """Parse OpenAlex /works JSON response into the unified v3 paper schema."""
    data = json.loads(json_bytes.decode("utf-8"))
    papers: list[dict] = []

    for w in data.get("results", []):
        raw_id = w.get("id", "")
        work_id = raw_id.rsplit("/", 1)[-1] if raw_id else ""
        title = clean_whitespace(w.get("display_name") or w.get("title") or "")
        if not title or not work_id:
            continue

        doi = normalize_doi(w.get("doi"))
        pub_date = w.get("publication_date") or ""
        published = f"{pub_date}T00:00:00Z" if len(pub_date) == 10 else pub_date

        authors = []
        for authorship in w.get("authorships") or []:
            name = clean_whitespace((authorship.get("author") or {}).get("display_name", ""))
            if name:
                authors.append(name)

        primary_loc = w.get("primary_location") or {}
        src_obj = primary_loc.get("source") or {}
        venue = clean_whitespace(src_obj.get("display_name", "")) or "OpenAlex"

        best_oa = w.get("best_oa_location") or {}
        oa_info = w.get("open_access") or {}
        pdf_url = best_oa.get("pdf_url") or primary_loc.get("pdf_url") or ""
        landing_url = (
            primary_loc.get("landing_page_url")
            or (f"https://doi.org/{doi}" if doi else "")
            or oa_info.get("oa_url")
            or raw_id
        )

        # Detect if this OpenAlex record is actually an arXiv paper (for cross-source dedup)
        arxiv_id = ""
        for candidate in (landing_url, pdf_url, doi):
            if candidate and "arxiv" in candidate.lower():
                m = re.search(r"(\d{4}\.\d{4,5})", candidate)
                if m:
                    arxiv_id = m.group(1)
                    break

        topics = [
            clean_whitespace(t.get("display_name", ""))
            for t in (w.get("topics") or [])[:3]
            if t.get("display_name")
        ]

        summary = rebuild_openalex_abstract(w.get("abstract_inverted_index"))

        papers.append(
            {
                "source": "openalex",
                "id": arxiv_id or work_id,
                "openalex_id": work_id,
                "arxiv_id": arxiv_id,
                "doi": doi,
                "title": title,
                "authors": authors,
                "published": published,
                "updated": w.get("updated_date") or published,
                "venue": venue,
                "cited_by_count": int(w.get("cited_by_count") or 0),
                "is_oa": bool(oa_info.get("is_oa", False)),
                "categories": topics,
                "summary": summary,
                "url": landing_url,
                "pdf_url": pdf_url,
            }
        )

    return papers


def score_paper(
    paper: dict,
    boost_terms: list[str] | None = None,
    exclude_terms: list[str] | None = None,
) -> tuple[int, list[str], list[str]]:
    """
    Deterministic word-boundary relevance scorer:
    - +3 for each boost term in title
    - +1 for each boost term in summary
    - -3 for each exclude term in title or summary
    """
    title_l = paper.get("title", "").lower()
    summary_l = paper.get("summary", "").lower()
    score = 0
    matched: list[str] = []
    excluded: list[str] = []

    for term in boost_terms or []:
        t = term.strip()
        if not t:
            continue
        if term_matches(t, title_l):
            score += 3
            matched.append(f"{t}(title)")
        elif term_matches(t, summary_l):
            score += 1
            matched.append(t)

    for term in exclude_terms or []:
        t = term.strip()
        if not t:
            continue
        if term_matches(t, title_l) or term_matches(t, summary_l):
            score -= 3
            excluded.append(t)

    return score, matched, excluded


def merge_duplicate_papers(existing: dict, incoming: dict) -> dict:
    """When arXiv and OpenAlex return the same paper, merge the richest fields from both."""
    merged = dict(existing)
    # Prefer the longer abstract, non-generic venue, higher citation count, and available PDF URL.
    if len(incoming.get("summary", "")) > len(merged.get("summary", "")):
        merged["summary"] = incoming["summary"]
    if incoming.get("cited_by_count", 0) > merged.get("cited_by_count", 0):
        merged["cited_by_count"] = incoming["cited_by_count"]
    if merged.get("venue") in ("", "arXiv", "OpenAlex") and incoming.get("venue") not in ("", "arXiv", "OpenAlex"):
        merged["venue"] = incoming["venue"]
    if not merged.get("pdf_url") and incoming.get("pdf_url"):
        merged["pdf_url"] = incoming["pdf_url"]
    if not merged.get("doi") and incoming.get("doi"):
        merged["doi"] = incoming["doi"]
    if not merged.get("arxiv_id") and incoming.get("arxiv_id"):
        merged["arxiv_id"] = incoming["arxiv_id"]
    if incoming.get("source") != merged.get("source"):
        merged["source"] = "arxiv+openalex"
    return merged


def deduplicate_cross_source(papers: list[dict]) -> tuple[list[dict], int]:
    """Deduplicate papers across sources using arXiv ID, DOI, and normalized title."""
    deduped: list[dict] = []
    idx_by_key: dict[str, int] = {}
    dup_count = 0

    for paper in papers:
        keys = []
        if paper.get("arxiv_id"):
            keys.append(f"arxiv:{paper['arxiv_id']}")
        if paper.get("doi"):
            keys.append(f"doi:{paper['doi']}")
        if paper.get("id"):
            keys.append(f"id:{paper['id']}")
        tkey = normalize_title_key(paper.get("title", ""))
        if tkey:
            keys.append(f"title:{tkey}")

        hit_idx: int | None = None
        for k in keys:
            if k in idx_by_key:
                hit_idx = idx_by_key[k]
                break

        if hit_idx is not None:
            deduped[hit_idx] = merge_duplicate_papers(deduped[hit_idx], paper)
            for k in keys:
                idx_by_key[k] = hit_idx
            dup_count += 1
        else:
            new_idx = len(deduped)
            deduped.append(dict(paper))
            for k in keys:
                idx_by_key[k] = new_idx

    return deduped, dup_count


def filter_and_rank_papers(
    raw_papers: list[dict],
    *,
    days: int | None = None,
    limit: int = 10,
    seen_ids: set[str] | None = None,
    only_new: bool = False,
    boost_terms: list[str] | None = None,
    exclude_terms: list[str] | None = None,
    min_score: int | None = None,
    sort_by: str = "relevance",
    now_utc: dt.datetime | None = None,
) -> tuple[list[dict], dict]:
    """Cross-source deduplicate, filter by recency/seen/score, and rank."""
    now = now_utc or dt.datetime.now(dt.timezone.utc)
    cutoff = now - dt.timedelta(days=days) if (days is not None and days > 0) else None
    seen_lookup = seen_ids or set()

    unique_papers, cross_dups = deduplicate_cross_source(raw_papers)

    kept: list[dict] = []
    stats = {
        "raw_count": len(raw_papers),
        "merged_duplicates": cross_dups,
        "skipped_seen": 0,
        "skipped_old": 0,
        "skipped_low_score": 0,
    }

    use_scoring = bool(boost_terms or exclude_terms)

    for paper in unique_papers:
        pid = paper.get("id", "")
        if not pid:
            continue

        if only_new and (pid in seen_lookup or paper.get("doi") in seen_lookup):
            stats["skipped_seen"] += 1
            continue

        if cutoff is not None and paper.get("published"):
            try:
                pub_dt = dt.datetime.fromisoformat(paper["published"].replace("Z", "+00:00"))
                if pub_dt < cutoff:
                    stats["skipped_old"] += 1
                    continue
            except ValueError:
                pass

        item = dict(paper)
        if use_scoring:
            sc, matched, excluded = score_paper(item, boost_terms, exclude_terms)
            item["relevance_score"] = sc
            item["matched_terms"] = matched
            item["excluded_terms"] = excluded
            if min_score is not None and sc < min_score:
                stats["skipped_low_score"] += 1
                continue
        else:
            item["relevance_score"] = 0
            item["matched_terms"] = []
            item["excluded_terms"] = []

        kept.append(item)

    if sort_by == "citations":
        kept.sort(
            key=lambda p: (p.get("cited_by_count", 0), p.get("relevance_score", 0), p.get("published", "")),
            reverse=True,
        )
    elif sort_by == "date":
        kept.sort(key=lambda p: (p.get("published", ""), p.get("relevance_score", 0)), reverse=True)
    else:
        kept.sort(
            key=lambda p: (p.get("relevance_score", 0), p.get("cited_by_count", 0), p.get("published", "")),
            reverse=True,
        )

    return kept[:limit], stats


def fetch_from_arxiv(
    query: str,
    *,
    category: str | None = None,
    max_results: int = 35,
    timeout: int = 25,
) -> tuple[str, list[dict]]:
    search_query = build_arxiv_search_query(query, category)
    params = urllib.parse.urlencode(
        {
            "search_query": search_query,
            "start": 0,
            "max_results": min(max_results, 100),
            "sortBy": "submittedDate",
            "sortOrder": "descending",
        }
    )
    xml_bytes = http_get(f"{ARXIV_API_URL}?{params}", timeout=timeout)
    return search_query, parse_arxiv_atom(xml_bytes)


def fetch_from_openalex(
    query: str,
    *,
    days: int | None = None,
    max_results: int = 25,
    sort_by: str = "relevance",
    timeout: int = 25,
) -> tuple[str, list[dict]]:
    oa_search = build_openalex_search_query(query)
    filters = ["type:article|preprint", "language:en"]
    if days is not None and days > 0:
        from_date = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)).strftime("%Y-%m-%d")
        filters.append(f"from_publication_date:{from_date}")

    oa_sort = "cited_by_count:desc" if sort_by == "citations" else "publication_date:desc"
    params_dict: dict[str, str | int] = {
        "search": oa_search,
        "filter": ",".join(filters),
        "sort": oa_sort,
        "per-page": min(max_results, 50),
    }
    api_key = os.environ.get("OPENALEX_API_KEY", "").strip()
    if api_key:
        params_dict["api_key"] = api_key

    params = urllib.parse.urlencode(params_dict)
    json_bytes = http_get(f"{OPENALEX_API_URL}?{params}", timeout=timeout)
    return oa_search, parse_openalex_works(json_bytes)


def render_markdown_digest(payload: dict) -> str:
    """Render a clean, human-readable Markdown briefing from the unified JSON payload."""
    topic = payload.get("topic") or "custom"
    sources = ", ".join(payload.get("sources", []))
    lines = [
        f"# Frontier Paper Digest — `{topic}`",
        "",
        f"- **Fetched At**: {payload.get('fetched_at', '')[:19]} UTC",
        f"- **Sources**: {sources}",
        f"- **Query**: `{payload.get('user_query', '')}`",
        f"- **Papers**: {payload.get('count', 0)} (raw={payload['stats']['raw_count']}, merged_dups={payload['stats']['merged_duplicates']}, skipped_noise={payload['stats']['skipped_low_score']})",
        "",
        "---",
        "",
    ]

    for idx, p in enumerate(payload.get("papers", []), 1):
        date_str = (p.get("published") or "")[:10] or "unknown"
        venue = p.get("venue") or p.get("source")
        cites = p.get("cited_by_count", 0)
        sc = p.get("relevance_score", 0)
        authors = ", ".join((p.get("authors") or [])[:5])
        if len(p.get("authors") or []) > 5:
            authors += " et al."
        summary = p.get("summary") or "_(No abstract returned by upstream source.)_"
        if len(summary) > 500:
            summary = summary[:497].rstrip() + "..."

        lines.append(f"## {idx}. [{p['title']}]({p['url']})")
        meta = f"- **Date**: {date_str} | **Venue**: {venue} | **Source**: `{p['source']}` | **Score**: `{sc:+d}`"
        if cites:
            meta += f" | **Citations**: {cites}"
        lines.append(meta)
        if authors:
            lines.append(f"- **Authors**: {authors}")
        links = f"- **ID**: `{p['id']}`"
        if p.get("pdf_url"):
            links += f" | [PDF]({p['pdf_url']})"
        lines.append(links)
        lines.append("")
        lines.append(f"> {summary}")
        lines.append("")

    return "\n".join(lines)


def load_topics(path: Path = DEFAULT_TOPICS_FILE) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def save_topics(topics: dict, path: Path = DEFAULT_TOPICS_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(topics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_seen_store(path: Path = DEFAULT_SEEN_FILE) -> dict[str, dict]:
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return {pid: {"seen_at": ""} for pid in data}
    return data if isinstance(data, dict) else {}


def save_seen_store(store: dict[str, dict], path: Path = DEFAULT_SEEN_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(store, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def download_paper_pdf(arxiv_id_or_url: str, dest_dir: Path = DEFAULT_PAPERS_DIR) -> tuple[Path, dict | None]:
    """Fetch paper metadata (for readable filename) and download its PDF from arXiv."""
    base_id = normalize_arxiv_id(arxiv_id_or_url)
    meta: dict | None = None
    try:
        meta_xml = http_get(f"{ARXIV_API_URL}?id_list={urllib.parse.quote(base_id)}")
        parsed = parse_arxiv_atom(meta_xml)
        if parsed:
            meta = parsed[0]
    except Exception:
        meta = None

    pdf_url = (meta.get("pdf_url") if meta else None) or f"https://arxiv.org/pdf/{base_id}.pdf"
    if not pdf_url.endswith(".pdf") and "/pdf/" in pdf_url:
        pdf_url = f"{pdf_url}.pdf"

    dest_dir.mkdir(parents=True, exist_ok=True)
    slug = slugify_title(meta["title"]) if (meta and meta.get("title")) else "paper"
    out_path = dest_dir / f"{base_id}_{slug}.pdf"

    pdf_bytes = http_get(pdf_url, timeout=60)
    if not pdf_bytes.startswith(b"%PDF"):
        raise RuntimeError(f"Downloaded content from {pdf_url} does not look like a valid PDF.")
    out_path.write_bytes(pdf_bytes)
    return out_path, meta


def parse_csv_terms(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [t.strip() for t in raw.split(",") if t.strip()]


def parse_sources(raw: str | list[str] | None) -> list[str]:
    if not raw:
        return ["arxiv"]
    items = raw if isinstance(raw, list) else parse_csv_terms(raw)
    result: list[str] = []
    for item in items:
        low = item.lower()
        if low == "all":
            return list(VALID_SOURCES)
        if low not in VALID_SOURCES:
            raise ValueError(f"Unsupported source '{item}'. Choose from: {', '.join(VALID_SOURCES)}, all")
        if low not in result:
            result.append(low)
    return result or ["arxiv"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Frontier Paper Radar v3.0 — Multi-source (arXiv + OpenAlex), word-boundary scoring, dedup, Markdown export."
    )
    parser.add_argument("--version", action="version", version=f"arxiv-radar {__version__}")
    parser.add_argument("--list-topics", action="store_true", help="List preset topics from topics.json")
    parser.add_argument("--add-topic", default=None, help="Save/update a topic preset in topics.json by name")
    parser.add_argument("--description", default="", help="Topic description when using --add-topic")
    parser.add_argument("--topics-file", default=str(DEFAULT_TOPICS_FILE), help="Path to topics.json")
    parser.add_argument("--topic", default=None, help="Use a preset topic (e.g. embodied, phased-array, vlc)")
    parser.add_argument(
        "--sources",
        default=None,
        help="Comma-separated sources: arxiv, openalex, or all (overrides topic default)",
    )
    parser.add_argument("--query", default=None, help="English search query (overrides topic query if both set)")
    parser.add_argument("--category", default=None, help="Comma-separated arXiv categories (e.g. cs.RO,cs.CV)")
    parser.add_argument("--days", type=int, default=None, help="Only keep papers published within the last N days")
    parser.add_argument("--limit", type=int, default=None, help="Maximum papers to return (default: 10)")
    parser.add_argument(
        "--sort",
        choices=("relevance", "date", "citations"),
        default="relevance",
        help="Sort order for final results (default: relevance)",
    )
    parser.add_argument("--boost", default=None, help="Comma-separated terms to boost relevance score")
    parser.add_argument("--exclude", default=None, help="Comma-separated terms to penalize noise")
    parser.add_argument("--min-score", type=int, default=None, help="Drop papers scoring below this threshold")
    parser.add_argument("--only-new", action="store_true", help="Skip papers already recorded in seen_ids.json")
    parser.add_argument("--mark-seen", action="store_true", help="Record returned paper IDs into seen_ids.json")
    parser.add_argument("--seen-file", default=str(DEFAULT_SEEN_FILE), help="Path to seen_ids.json")
    parser.add_argument("--out", default=None, help="Path to save unified JSON output")
    parser.add_argument("--md", default=None, help="Optional path to export a Markdown digest")
    parser.add_argument("--download", default=None, help="Download PDF for an arXiv ID or URL")
    parser.add_argument("--papers-dir", default=str(DEFAULT_PAPERS_DIR), help="Directory for downloaded PDFs")
    args = parser.parse_args(argv)

    topics_path = Path(args.topics_file)
    topics = load_topics(topics_path)

    if args.list_topics:
        if not topics:
            print(f"No topics found in {topics_path}")
            return 0
        print(f"Available topics ({topics_path}):\n")
        for key, cfg in topics.items():
            srcs = ",".join(cfg.get("sources", ["arxiv"]))
            print(f"  - {key:14s} [{srcs}] | {cfg.get('description', '')}")
            print(f"    query: {cfg.get('query', '')} | cat: {cfg.get('category') or '-'}")
        return 0

    if args.add_topic:
        if not args.query:
            parser.error("--add-topic requires --query <english expr>.")
        if contains_cjk(args.query):
            print("[Error] Topic --query must be English.", file=sys.stderr)
            return 2
        new_sources = parse_sources(args.sources or "all")
        topics[args.add_topic] = {
            "description": args.description or args.add_topic,
            "sources": new_sources,
            "query": args.query,
            "category": args.category,
            "days": args.days if args.days is not None else 30,
            "limit": args.limit if args.limit is not None else 10,
            "boost_terms": parse_csv_terms(args.boost),
            "exclude_terms": parse_csv_terms(args.exclude),
        }
        save_topics(topics, topics_path)
        print(f"Saved topic '{args.add_topic}' (sources={new_sources}) -> {topics_path}")
        return 0

    if args.download:
        out_path, meta = download_paper_pdf(args.download, Path(args.papers_dir))
        size_kb = out_path.stat().st_size / 1024
        print(f"Downloaded PDF ({size_kb:.1f} KB) -> {out_path}")
        if meta:
            print(f"Title: {meta['title']}")
        return 0

    topic_cfg: dict = {}
    if args.topic:
        if args.topic not in topics:
            print(
                f"Unknown topic '{args.topic}'. Available: {', '.join(topics.keys()) or '(none)'}",
                file=sys.stderr,
            )
            return 2
        topic_cfg = topics[args.topic]

    query = args.query or topic_cfg.get("query")
    if not query:
        parser.error("Provide --topic <name>, --query <english expr>, --list-topics, --add-topic, or --download <id>.")

    if contains_cjk(query):
        print(
            "[Hint] arXiv / OpenAlex 主要索引英文论文，检测到中文查询词。\n"
            "请传入英文关键词（或使用 --topic embodied / phased-array / vlc），\n"
            "或直接用中文告诉 AI Agent，由 Agent 自动扩展英文检索式后调用本脚本。",
            file=sys.stderr,
        )
        return 2

    sources = parse_sources(args.sources if args.sources is not None else topic_cfg.get("sources", ["arxiv"]))
    category = args.category if args.category is not None else topic_cfg.get("category")
    days = args.days if args.days is not None else topic_cfg.get("days")
    limit = args.limit if args.limit is not None else topic_cfg.get("limit", 10)
    boost_terms = parse_csv_terms(args.boost) or topic_cfg.get("boost_terms", [])
    exclude_terms = parse_csv_terms(args.exclude) or topic_cfg.get("exclude_terms", [])
    min_score = args.min_score
    if min_score is None and (boost_terms or exclude_terms):
        min_score = 0

    raw_papers: list[dict] = []
    source_queries: dict[str, str] = {}
    source_errors: dict[str, str] = {}

    per_source_fetch = max(limit * 3, 25)
    for src in sources:
        try:
            if src == "arxiv":
                q_str, items = fetch_from_arxiv(query, category=category, max_results=per_source_fetch)
                source_queries["arxiv"] = q_str
                raw_papers.extend(items)
            elif src == "openalex":
                q_str, items = fetch_from_openalex(
                    query, days=days, max_results=per_source_fetch, sort_by=args.sort
                )
                source_queries["openalex"] = q_str
                raw_papers.extend(items)
        except Exception as exc:
            source_errors[src] = str(exc)
            print(f"[Warn] Source '{src}' failed: {exc}", file=sys.stderr)

    if not raw_papers and source_errors:
        return 1

    seen_path = Path(args.seen_file)
    seen_store = load_seen_store(seen_path)

    papers, stats = filter_and_rank_papers(
        raw_papers,
        days=days,
        limit=limit,
        seen_ids=set(seen_store.keys()),
        only_new=args.only_new,
        boost_terms=boost_terms,
        exclude_terms=exclude_terms,
        min_score=min_score,
        sort_by=args.sort,
    )

    if args.mark_seen and papers:
        now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
        for p in papers:
            seen_store[p["id"]] = {
                "title": p["title"],
                "source": p["source"],
                "topic": args.topic or "custom",
                "seen_at": now_iso,
            }
        save_seen_store(seen_store, seen_path)

    payload = {
        "version": __version__,
        "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "topic": args.topic,
        "sources": sources,
        "user_query": query,
        "source_queries": source_queries,
        "source_errors": source_errors,
        "category": category,
        "days": days,
        "sort": args.sort,
        "only_new": args.only_new,
        "stats": stats,
        "count": len(papers),
        "papers": papers,
    }

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Saved JSON ({len(papers)} papers) -> {out_path}")

    if args.md:
        md_path = Path(args.md)
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(render_markdown_digest(payload), encoding="utf-8")
        print(f"Saved Markdown digest -> {md_path}")

    print(f"\nTopic: {args.topic or 'custom'} | Sources: {', '.join(sources)} | Sort: {args.sort}")
    print(
        f"Returned: {len(papers)} (raw={stats['raw_count']}, merged_dups={stats['merged_duplicates']}, "
        f"skipped_seen={stats['skipped_seen']}, skipped_old={stats['skipped_old']}, "
        f"skipped_noise={stats['skipped_low_score']})\n"
    )
    for idx, p in enumerate(papers, 1):
        date_str = p["published"][:10] if p["published"] else "unknown"
        venue = p.get("venue") or p["source"]
        sc = p.get("relevance_score", 0)
        cites = p.get("cited_by_count", 0)
        cite_str = f" | cites={cites}" if cites else ""
        print(f"{idx:2d}. [score={sc:+d}{cite_str}] [{date_str}] [{p['source']}:{venue}] {p['title']}")
        print(f"    ID: {p['id']} | {p['url']}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
