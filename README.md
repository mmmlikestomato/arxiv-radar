# arXiv Frontier Paper Radar

A zero-dependency, Agent-native CLI tool for tracking frontier Computer Science & AI papers on arXiv.

## Architecture: Decouple "Hands" and "Brain"

- **Hands (`arxiv_radar.py`, Python stdlib only)**: Deterministic arXiv API querying, Atom XML parsing, relevance scoring, incremental deduplication, and PDF downloading — zero API keys, zero external packages.
- **Brain (AI Agent, e.g., Antigravity)**: Converts Chinese or natural-language intent into high-recall English queries, selects the Top-N most valuable papers, writes bilingual briefings, and extracts English technical glossaries.

## Quick Start (v2.0)

### 1. List preset topics
```bash
python3 arxiv_radar.py --list-topics
```

### 2. Run a preset topic with relevance ranking & incremental deduplication
```bash
python3 arxiv_radar.py --topic embodied --only-new --mark-seen --out latest_embodied.json
```

### 3. Run an ad-hoc English query (e.g. driven by an AI Agent)
```bash
python3 arxiv_radar.py \
  --query '"world model" OR "vision-language-action"' \
  --category cs.RO,cs.CV,cs.AI \
  --days 14 \
  --limit 10 \
  --out latest.json
```

### 4. Download a paper PDF for deep English reading
```bash
python3 arxiv_radar.py --download 2612.19034
```

### 5. Run unit tests
```bash
python3 -m unittest test_arxiv_radar.py -v
```

## Changelog
See [CHANGELOG.md](./CHANGELOG.md) for the full v1.0 -> v2.0 evolution.
