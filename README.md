# Frontier Paper Radar (`arxiv-radar` v3.0)

A zero-dependency, Agent-native, **multi-source** CLI tool for tracking frontier academic papers across **arXiv** and **OpenAlex** (covering IEEE, Optica, Nature, SPIE, and more).

## Architecture: Decouple "Hands" and "Brain"

- **Hands (`arxiv_radar.py`, pure Python 3 stdlib)**: Deterministic multi-source querying (`arXiv` + `OpenAlex`), cross-source deduplication, word-boundary relevance scoring, incremental seen-ID tracking, Markdown digest export, and PDF downloading — zero required API keys, zero `pip install`.
- **Brain (AI Agent, e.g., Antigravity)**: Converts Chinese or natural-language intent into high-recall English queries, curates Top-N papers, writes bilingual briefings, and extracts domain English glossaries.

## Quick Start (v3.0)

### 1. List preset topics
```bash
python3 arxiv_radar.py --list-topics
```

### 2. Multi-source scan (arXiv + OpenAlex) with Markdown digest & incremental dedup
```bash
python3 arxiv_radar.py --topic vlc --only-new --mark-seen --out latest_vlc.json --md latest_vlc.md
python3 arxiv_radar.py --topic phased-array --sources all --limit 10 --md latest_phased_array.md
python3 arxiv_radar.py --topic embodied --sort relevance --limit 10
```

### 3. Add a new topic preset from CLI
```bash
python3 arxiv_radar.py \
  --add-topic silicon-photonics \
  --description "Silicon Photonics & CPO" \
  --sources all \
  --query '"silicon photonics" OR "co-packaged optics"' \
  --boost "silicon photonics,co-packaged optics,microring,mzm"
```

### 4. Sort by citation count (great for finding seminal papers via OpenAlex)
```bash
python3 arxiv_radar.py --topic vlc --sources openalex --days 365 --sort citations --limit 10
```

### 5. Download an arXiv PDF for deep English reading
```bash
python3 arxiv_radar.py --download 2612.19034
```

### 6. Run unit tests
```bash
python3 -m unittest test_arxiv_radar.py -v
```

## Optional OpenAlex API Key
OpenAlex works out of the box without any key for personal use. If you want higher daily limits, set `export OPENALEX_API_KEY=...`.

## Changelog
See [CHANGELOG.md](./CHANGELOG.md) for the full `v1.0 → v2.0 → v3.0` evolution.
