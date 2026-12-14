# Changelog

## [v2.0.0] - 2026-12-14
### Added
- **Topic presets (`topics.json`)**: Added `--topic <name>` and `--list-topics` with curated presets for `embodied` (World Models & VLA Robotics), `agents` (AI Agents & Coding Agents), and `edge-llm`.
- **Relevance scoring & noise filtering**: Added deterministic local scoring (`boost_terms` +3 in title / +1 in abstract, `exclude_terms` -3) and `--min-score` filtering to remove off-topic matches before passing results to an AI Agent.
- **Incremental deduplication (`seen_ids.json`)**: Added `--only-new` and `--mark-seen` so recurring runs only surface genuinely unseen papers.
- **One-command PDF download**: Added `--download <arxiv_id|url>` to fetch full paper PDFs with clean slugified filenames into `papers/` for deep English reading.
- **Unit test suite**: Added `test_arxiv_radar.py` covering query generation, CJK guard, XML parsing, relevance scoring, and incremental deduplication.

## [v1.0.0] - 2026-12-14
### Added
- Initial zero-dependency Python standard library MVP (`arxiv_radar.py`).
- Unified JSON output schema (`source`, `id`, `title`, `authors`, `published`, `summary`, `url`, `pdf_url`) ready for AI Agent consumption.
- English boolean query builder, category filtering, recency filtering (`--days`), and friendly CJK input guard.
