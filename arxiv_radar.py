#!/usr/bin/env python3
"""
arXiv Frontier Paper Radar (MVP)
--------------------------------
Design principle: Decouple deterministic fetching ("hands") from AI Agent analysis ("brain").
- Zero external dependencies (Python 3 standard library only)
- Unified JSON output schema (`source`, `id`, `title`, `authors`, `published`, `summary`, `url`, `pdf_url`)
- Agent-friendly CLI flags (`--query`, `--category`, `--days`, `--limit`, `--out`)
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

ARXIV_API_URL = "https://export.arxiv.org/api/query"
ATOM_NS = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
FIELD_PREFIX_RE = re.compile(r"\b(?:all|ti|au|abs|co|jr|cat|rn|id):")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def contains_cjk(text: str) -> bool:
    return bool(CJK_RE.search(text))


def build_search_query(query: str, category: str | None = None) -> str:
    """Convert a user/agent English query into valid arXiv search_query syntax."""
    q = query.strip()
    if not FIELD_PREFIX_RE.search(q):
        # Wrap bare words or quoted phrases with `all:`, preserving boolean operators & parentheses.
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


def clean_whitespace(text: str | None) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", text).strip()


def parse_atom_entries(xml_bytes: bytes) -> list[dict]:
    """Parse arXiv Atom XML response into the unified paper schema."""
    root = ET.fromstring(xml_bytes)
    papers: list[dict] = []

    for entry in root.findall("atom:entry", ATOM_NS):
        raw_id = clean_whitespace(entry.findtext("atom:id", default="", namespaces=ATOM_NS))
        # Example raw_id: http://arxiv.org/abs/2612.01234v1 -> arxiv_id: 2612.01234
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


def fetch_arxiv(
    query: str,
    category: str | None = None,
    days: int | None = None,
    limit: int = 15,
    timeout: int = 20,
) -> tuple[str, list[dict]]:
    """Query the arXiv API, deduplicate by base ID, and optionally filter by recency."""
    search_query = build_search_query(query, category)
    fetch_count = max(limit * 3, 30) if days else limit

    params = urllib.parse.urlencode(
        {
            "search_query": search_query,
            "start": 0,
            "max_results": fetch_count,
            "sortBy": "submittedDate",
            "sortOrder": "descending",
        }
    )
    url = f"{ARXIV_API_URL}?{params}"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "arxiv-radar-mvp/0.1 (local personal research tool)"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        xml_bytes = resp.read()

    raw_papers = parse_atom_entries(xml_bytes)

    cutoff: dt.datetime | None = None
    if days is not None and days > 0:
        cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)

    seen: set[str] = set()
    filtered: list[dict] = []
    for paper in raw_papers:
        pid = paper["id"]
        if not pid or pid in seen:
            continue
        seen.add(pid)

        if cutoff is not None and paper["published"]:
            try:
                pub_dt = dt.datetime.fromisoformat(paper["published"].replace("Z", "+00:00"))
                if pub_dt < cutoff:
                    continue
            except ValueError:
                pass

        filtered.append(paper)
        if len(filtered) >= limit:
            break

    return search_query, filtered


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Fetch latest arXiv papers into a clean unified JSON for human or AI Agent reading."
    )
    parser.add_argument(
        "--query",
        required=True,
        help='English search query (supports quotes and AND/OR, e.g. \'"co-packaged optics" OR "silicon photonics"\')',
    )
    parser.add_argument(
        "--category",
        default=None,
        help="Optional arXiv category filter, comma-separated (e.g. physics.optics,cs.AI)",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=None,
        help="Only keep papers published within the last N days",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=10,
        help="Maximum number of papers to return (default: 10)",
    )
    parser.add_argument(
        "--out",
        default=None,
        help="Optional path to save unified JSON output",
    )
    args = parser.parse_args(argv)

    if contains_cjk(args.query):
        print(
            "[Hint] arXiv 仅索引英文论文，检测到中文查询词。\n"
            "请传入英文关键词（如 --query '\"silicon photonics\" OR \"co-packaged optics\"'），\n"
            "或直接用中文告诉 AI Agent，由 Agent 自动扩展英文检索式后调用本脚本。",
            file=sys.stderr,
        )
        return 2

    search_query, papers = fetch_arxiv(
        query=args.query,
        category=args.category,
        days=args.days,
        limit=args.limit,
    )

    payload = {
        "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "source": "arxiv",
        "user_query": args.query,
        "arxiv_search_query": search_query,
        "category": args.category,
        "days": args.days,
        "count": len(papers),
        "papers": papers,
    }

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Saved {len(papers)} papers -> {out_path}")

    print(f"\nQuery: {search_query}")
    print(f"Found: {len(papers)} paper(s)\n")
    for idx, p in enumerate(papers, 1):
        date_str = p["published"][:10] if p["published"] else "unknown"
        cat = p["categories"][0] if p["categories"] else "-"
        print(f"{idx:2d}. [{date_str}] [{cat}] {p['title']}")
        print(f"    ID: {p['id']} | {p['url']}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
