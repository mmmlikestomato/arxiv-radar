---
name: arxiv-radar
description: >-
  Fetch, score, deduplicate, and summarize frontier arXiv papers using the local
  zero-dependency `arxiv_radar.py` CLI tool. Use when the user asks to track or
  search recent papers in Embodied AI, World Models, VLA robotics, AI Agents,
  Edge LLMs, or any other CS/engineering topic, or asks to download an arXiv PDF
  for English reading. Triggers include "扫一下最新论文", "前沿论文雷达",
  "具身智能新论文", "世界模型论文", "VLA 论文", "arXiv 雷达", "下载这篇 arXiv 论文".
---

# arXiv Frontier Paper Radar Skill

Drive the local zero-dependency CLI at
`/Users/majianqiang/.gemini/antigravity/scratch/arxiv-radar/arxiv_radar.py`
to fetch clean JSON paper lists, then apply your own reasoning ("brain") to pick
the Top 3–5 papers, write concise bilingual summaries, and extract 5 key English
technical terms.

## Core Rule: Hands vs. Brain
- **Always translate Chinese intent into high-recall English queries** (including domain synonyms and boolean `OR`/`AND` expressions) before calling `--query`. Never pass Chinese characters to `--query`.
- Prefer preset topics (`--topic embodied`, `--topic agents`, `--topic edge-llm`) when they match the user's request.

## Standard Workflow

### 1. List available presets (optional)
```bash
python3 /Users/majianqiang/.gemini/antigravity/scratch/arxiv-radar/arxiv_radar.py --list-topics
```

### 2. Fetch latest papers (preset topic + incremental dedup)
```bash
python3 /Users/majianqiang/.gemini/antigravity/scratch/arxiv-radar/arxiv_radar.py \
  --topic embodied \
  --only-new \
  --mark-seen \
  --out /Users/majianqiang/.gemini/antigravity/scratch/arxiv-radar/latest_embodied.json
```

Or run an ad-hoc English query for any new domain:
```bash
python3 /Users/majianqiang/.gemini/antigravity/scratch/arxiv-radar/arxiv_radar.py \
  --query '"world model" OR "vision-language-action"' \
  --category cs.RO,cs.CV,cs.AI \
  --days 14 \
  --limit 10 \
  --out /Users/majianqiang/.gemini/antigravity/scratch/arxiv-radar/latest_custom.json
```

*(Note: Live arXiv HTTP requests require network access outside the standard sandbox.)*

### 3. Curate & Present to the User
Read the saved JSON file and present:
1. **Top 3–5 highest-value papers** (title, arXiv link, publication date, relevance score, and a 2-sentence Chinese takeaway explaining *why it matters*).
2. **5 high-frequency English technical terms** extracted directly from the abstracts with brief Chinese equivalents to reinforce English reading.
3. Offer to download the full PDF of any paper the user wants to deep-read.

### 4. Download a paper PDF on request
```bash
python3 /Users/majianqiang/.gemini/antigravity/scratch/arxiv-radar/arxiv_radar.py \
  --download <arxiv_id_or_url>
```
PDFs are saved into `/Users/majianqiang/.gemini/antigravity/scratch/arxiv-radar/papers/`.
