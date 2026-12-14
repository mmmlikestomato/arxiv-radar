# Changelog

## [v3.0.0] - 2026-12-14
### Added
- **Multi-source retrieval (`arXiv` + `OpenAlex`)**: Added `--sources arxiv,openalex|all` to cover both CS/AI preprints on arXiv and peer-reviewed IEEE/Optica/Nature journals indexed by OpenAlex (complete with `venue`, `doi`, and `cited_by_count`), still requiring zero API keys or external libraries.
- **Cross-source deduplication**: Automatically merges duplicate papers returned by both arXiv and OpenAlex (matching on arXiv ID, DOI, or normalized title) while preserving the richest venue, abstract, citation count, and PDF link.
- **Flexible ranking (`--sort relevance|date|citations`)**: Rank papers by relevance, recency, or citation count.
- **Dynamic topic management & expanded presets**: Added `--add-topic` CLI management and new built-in presets for `phased-array` and `vlc` in `topics.json`.
- **Markdown digest export (`--md`)**: Export curated paper runs directly to readable Markdown briefings.
- **Network retries**: Added exponential backoff retry on transient `429`/`5xx`/timeout HTTP errors.

### Fixed
- **Word-boundary relevance scoring**: Fixed false-positive substring matches on short acronyms (e.g., `ris` matching `Characteristic` or `led` matching `enabled`) using token-boundary regex matching.

## [v2.0.0] - 2026-12-14
### Added
- **Topic presets (`topics.json`)**: Added `--topic <name>` and `--list-topics` for `embodied`, `agents`, and `edge-llm`.
- **Relevance scoring & noise filtering**: Added deterministic local scoring and `--min-score` filtering.
- **Incremental deduplication (`seen_ids.json`)**: Added `--only-new` and `--mark-seen`.
- **One-command PDF download**: Added `--download <arxiv_id|url>`.
- **Unit test suite & Antigravity Skill**: Added `test_arxiv_radar.py` and `skill/SKILL.md`.

## [v1.0.0] - 2026-12-14
### Added
- Initial zero-dependency Python standard library MVP (`arxiv_radar.py`) with unified JSON schema and CJK query guard.
