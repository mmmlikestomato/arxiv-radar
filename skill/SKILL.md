---
name: arxiv-radar
description: >-
  Fetch, score, cross-source deduplicate, and summarize frontier academic papers
  across both arXiv and OpenAlex (IEEE/Optica/Nature) using the local
  zero-dependency `arxiv_radar.py` v3.0 CLI tool. Use when the user asks to track
  or search recent papers in Embodied AI, World Models, VLA robotics, AI Agents,
  Phased Array Antennas, Visible Light Communication (VLC), Edge LLMs, or any
  other CS/EE/physics topic, export a Markdown digest, or download an arXiv PDF.
  Triggers include "扫一下最新论文", "前沿论文雷达", "具身智能新论文",
  "世界模型论文", "VLA 论文", "相控阵天线论文", "可见光通信论文", "arXiv 雷达",
  "下载这篇 arXiv 论文".
---

# Frontier Paper Radar Skill (v3.0 — arXiv + OpenAlex)

Drive the local zero-dependency CLI at
`/Users/majianqiang/.gemini/antigravity/scratch/arxiv-radar/arxiv_radar.py`
to fetch clean, cross-source deduplicated JSON (arXiv + OpenAlex), then apply
your own reasoning ("brain") to pick the Top 3–5 papers, write concise bilingual
summaries, and extract 5 key English technical terms.

## Core Rule: Hands vs. Brain
- **Always translate Chinese intent into high-recall English queries** (with domain synonyms and boolean `OR`/`AND` expressions) before calling `--query`. Never pass Chinese characters to `--query`.
- Prefer preset topics (`--topic embodied`, `--topic agents`, `--topic phased-array`, `--topic vlc`, `--topic edge-llm`) when they match.
- For EE / Optics / Hardware domains (e.g., phased arrays, VLC, photonics), use `--sources all` (arXiv + OpenAlex) so IEEE/Optica/SPIE papers are covered alongside arXiv.

## Standard Workflow

### 1. List available presets
```bash
python3 /Users/majianqiang/.gemini/antigravity/scratch/arxiv-radar/arxiv_radar.py --list-topics
```

### 2. Multi-source scan (preset topic or ad-hoc English query)
```bash
python3 /Users/majianqiang/.gemini/antigravity/scratch/arxiv-radar/arxiv_radar.py \
  --topic vlc \
  --sources all \
  --out /Users/majianqiang/.gemini/antigravity/scratch/arxiv-radar/latest_vlc.json \
  --md /Users/majianqiang/.gemini/antigravity/scratch/arxiv-radar/latest_vlc.md
```

Use `--only-new --mark-seen` when the user wants incremental updates only, or `--sort citations --days 365` to find high-impact papers in a field.
*(Note: Live arXiv/OpenAlex HTTP requests require network access outside the standard sandbox.)*

### 3. Curate & Present to the User
Read the saved JSON file and present:
1. **Top 3–5 highest-value papers** (title, venue/journal, source, date, citations if >0, clickable link, and a concise Chinese takeaway explaining *why it matters*).
2. **5 high-frequency English technical terms** extracted directly from the abstracts with brief Chinese equivalents.
3. Offer to download any arXiv PDF (`--download <arxiv_id>`) or save a new domain via `--add-topic`.
