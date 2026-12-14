# arXiv Frontier Paper Radar

A zero-dependency, Agent-native CLI tool for tracking frontier arXiv papers.

## Design Principle

- **Hands (Python script)**: Deterministic querying, Atom XML parsing, deduplication, and clean JSON output using only the Python 3 standard library.
- **Brain (AI Agent)**: Semantic translation from Chinese/natural-language intent into high-recall English arXiv queries, Top-N selection, bilingual summaries, and technical glossary extraction.

## Quick Start (v1 MVP)

```bash
python3 arxiv_radar.py --query '"world model" OR "vision-language-action"' --category cs.RO,cs.CV,cs.AI --days 14 --limit 10 --out latest.json
```
