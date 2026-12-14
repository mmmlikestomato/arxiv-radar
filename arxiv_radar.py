#!/usr/bin/env python3
"""
arXiv Frontier Paper Radar (v2.0)
---------------------------------
Design principle: Decouple deterministic fetching ("hands") from AI Agent analysis ("brain").
- Zero external dependencies (Python 3 standard library only)
- Preset topic subscriptions via `topics.json` (`--topic embodied`, `--list-topics`)
- Local relevance scoring & noise filtering (`boost_terms`, `exclude_terms`, `--min-score`)
- Incremental deduplication via `seen_ids.json` (`--only-new`, `--mark-seen`)
- One-command PDF download for deep English reading (`--download <arxiv_id>`)
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

__version__ = "2.0.0"

ARXIV_API_URL = "https://export.arxiv.org/api/query"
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


def slugify_title(title: str, max_len: int = 60) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", title).strip("_").lower()
    return slug[:max_len].rstrip("_") or "paper"


def build_search_query(query: str, category: str | None = None) -> str:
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


def parse_atom_entries(xml_bytes: bytes) -> list[dict]:
    """Parse arXiv Atom XML response into the unified paper schema."""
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
                "versioned_id": short_id,
                "title": title,
                "authors": authors,
                "published": published,
                "updated": updated,
                "categories": categories,
                "summary": summary,
                "url": f"https://arxiv.org/abs/{base_id}" if base_id else raw_id,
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
    Lightweight deterministic relevance scorer:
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
        t = term.strip().lower()
        if not t:
            continue
        hit_title = t in title_l
        hit_summary = t in summary_l
        if hit_title:
            score += 3
            matched.append(f"{term}(title)")
        elif hit_summary:
            score += 1
            matched.append(term)

    for term in exclude_terms or []:
        t = term.strip().lower()
        if not t:
            continue
        if t in title_l or t in summary_l:
            score -= 3
            excluded.append(term)

    return score, matched, excluded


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
    now_utc: dt.datetime | None = None,
) -> tuple[list[dict], dict]:
    """Deduplicate, filter by recency/seen/score, and rank by relevance then recency."""
    now = now_utc or dt.datetime.now(dt.timezone.utc)
    cutoff = now - dt.timedelta(days=days) if (days is not None and days > 0) else None
    seen_lookup = seen_ids or set()

    local_seen: set[str] = set()
    kept: list[dict] = []
    stats = {"raw_count": len(raw_papers), "skipped_seen": 0, "skipped_old": 0, "skipped_low_score": 0}

    use_scoring = bool(boost_terms or exclude_terms)

    for paper in raw_papers:
        pid = paper.get("id", "")
        if not pid or pid in local_seen:
            continue
        local_seen.add(pid)

        if only_new and pid in seen_lookup:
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

    if use_scoring:
        kept.sort(key=lambda p: (p["relevance_score"], p.get("published", "")), reverse=True)

    return kept[:limit], stats


def load_topics(path: Path = DEFAULT_TOPICS_FILE) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def load_seen_store(path: Path = DEFAULT_SEEN_FILE) -> dict[str, dict]:
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return {pid: {"seen_at": ""} for pid in data}
    return data if isinstance(data, dict) else {}


def save_seen_store(store: dict[str, dict], path: Path = DEFAULT_SEEN_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")


def http_get(url: str, timeout: int = 25) -> bytes:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": f"arxiv-radar/{__version__} (local personal research tool)"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def fetch_arxiv(
    query: str,
    *,
    category: str | None = None,
    days: int | None = None,
    limit: int = 10,
    seen_ids: set[str] | None = None,
    only_new: bool = False,
    boost_terms: list[str] | None = None,
    exclude_terms: list[str] | None = None,
    min_score: int | None = None,
    timeout: int = 25,
) -> tuple[str, list[dict], dict]:
    search_query = build_search_query(query, category)
    # Over-fetch when filtering/ranking so top-ranked recent unseen papers don't get truncated prematurely
    multiplier = 4 if (only_new or days or boost_terms or exclude_terms) else 1
    fetch_count = min(max(limit * multiplier, 30), 100)

    params = urllib.parse.urlencode(
        {
            "search_query": search_query,
            "start": 0,
            "max_results": fetch_count,
            "sortBy": "submittedDate",
            "sortOrder": "descending",
        }
    )
    xml_bytes = http_get(f"{ARXIV_API_URL}?{params}", timeout=timeout)
    raw_papers = parse_atom_entries(xml_bytes)
    papers, stats = filter_and_rank_papers(
        raw_papers,
        days=days,
        limit=limit,
        seen_ids=seen_ids,
        only_new=only_new,
        boost_terms=boost_terms,
        exclude_terms=exclude_terms,
        min_score=min_score,
    )
    return search_query, papers, stats


def download_paper_pdf(arxiv_id_or_url: str, dest_dir: Path = DEFAULT_PAPERS_DIR) -> tuple[Path, dict | None]:
    """Fetch paper metadata (for readable filename) and download its PDF from arXiv."""
    base_id = normalize_arxiv_id(arxiv_id_or_url)
    meta: dict | None = None
    try:
        meta_xml = http_get(f"{ARXIV_API_URL}?id_list={urllib.parse.quote(base_id)}")
        parsed = parse_atom_entries(meta_xml)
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="arXiv Frontier Paper Radar v2.0 — topic presets, relevance ranking, incremental dedup, and PDF download."
    )
    parser.add_argument("--version", action="version", version=f"arxiv-radar {__version__}")
    parser.add_argument("--list-topics", action="store_true", help="List preset topics from topics.json")
    parser.add_argument("--topics-file", default=str(DEFAULT_TOPICS_FILE), help="Path to topics.json")
    parser.add_argument("--topic", default=None, help="Use a preset topic from topics.json (e.g. embodied, agents)")
    parser.add_argument("--query", default=None, help="English search query (overrides topic query if both set)")
    parser.add_argument("--category", default=None, help="Comma-separated arXiv categories (e.g. cs.RO,cs.CV,cs.AI)")
    parser.add_argument("--days", type=int, default=None, help="Only keep papers published within the last N days")
    parser.add_argument("--limit", type=int, default=None, help="Maximum papers to return (default: 10)")
    parser.add_argument("--boost", default=None, help="Comma-separated terms to boost relevance score")
    parser.add_argument("--exclude", default=None, help="Comma-separated terms to penalize noise")
    parser.add_argument(
        "--min-score",
        type=int,
        default=None,
        help="Drop papers scoring below this threshold (default: 0 when boost/exclude terms are active)",
    )
    parser.add_argument("--only-new", action="store_true", help="Skip papers already recorded in seen_ids.json")
    parser.add_argument("--mark-seen", action="store_true", help="Record returned paper IDs into seen_ids.json")
    parser.add_argument("--seen-file", default=str(DEFAULT_SEEN_FILE), help="Path to seen_ids.json")
    parser.add_argument("--out", default=None, help="Path to save unified JSON output")
    parser.add_argument(
        "--download",
        default=None,
        help="Download PDF for an arXiv ID or URL (e.g. 2612.19034) into --papers-dir",
    )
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
            print(f"  - {key:12s} | {cfg.get('description', '')}")
            print(f"    query: {cfg.get('query', '')} | cat: {cfg.get('category', '-')}")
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
        parser.error("Provide --topic <name>, --query <english expr>, --list-topics, or --download <id>.")

    if contains_cjk(query):
        print(
            "[Hint] arXiv 仅索引英文论文，检测到中文查询词。\n"
            "请传入英文关键词（或使用 --topic embodied），\n"
            "或直接用中文告诉 AI Agent，由 Agent 自动扩展英文检索式后调用本脚本。",
            file=sys.stderr,
        )
        return 2

    category = args.category if args.category is not None else topic_cfg.get("category")
    days = args.days if args.days is not None else topic_cfg.get("days")
    limit = args.limit if args.limit is not None else topic_cfg.get("limit", 10)
    boost_terms = parse_csv_terms(args.boost) or topic_cfg.get("boost_terms", [])
    exclude_terms = parse_csv_terms(args.exclude) or topic_cfg.get("exclude_terms", [])
    min_score = args.min_score
    if min_score is None and (boost_terms or exclude_terms):
        min_score = 0

    seen_path = Path(args.seen_file)
    seen_store = load_seen_store(seen_path)

    search_query, papers, stats = fetch_arxiv(
        query,
        category=category,
        days=days,
        limit=limit,
        seen_ids=set(seen_store.keys()),
        only_new=args.only_new,
        boost_terms=boost_terms,
        exclude_terms=exclude_terms,
        min_score=min_score,
    )

    if args.mark_seen and papers:
        now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
        for p in papers:
            seen_store[p["id"]] = {
                "title": p["title"],
                "topic": args.topic or "custom",
                "seen_at": now_iso,
            }
        save_seen_store(seen_store, seen_path)

    payload = {
        "version": __version__,
        "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "source": "arxiv",
        "topic": args.topic,
        "user_query": query,
        "arxiv_search_query": search_query,
        "category": category,
        "days": days,
        "only_new": args.only_new,
        "stats": stats,
        "count": len(papers),
        "papers": papers,
    }

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Saved {len(papers)} papers -> {out_path}")

    print(f"\nTopic: {args.topic or 'custom'} | Query: {search_query}")
    print(
        f"Returned: {len(papers)} (raw={stats['raw_count']}, "
        f"skipped_seen={stats['skipped_seen']}, skipped_old={stats['skipped_old']}, "
        f"skipped_noise={stats['skipped_low_score']})\n"
    )
    for idx, p in enumerate(papers, 1):
        date_str = p["published"][:10] if p["published"] else "unknown"
        cat = p["categories"][0] if p["categories"] else "-"
        sc = p.get("relevance_score", 0)
        print(f"{idx:2d}. [score={sc:+d}] [{date_str}] [{cat}] {p['title']}")
        print(f"    ID: {p['id']} | {p['url']}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
