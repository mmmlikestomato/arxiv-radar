import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path

import arxiv_radar as ar


SAMPLE_ATOM_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
  <entry>
    <id>http://arxiv.org/abs/2612.19034v1</id>
    <updated>2026-12-11T18:59:41Z</updated>
    <published>2026-12-11T18:59:41Z</published>
    <title>PLAMI: Efficient Robot Agents for Long-Horizon Manipulation</title>
    <summary>Vision-language-action models and embodied robot policy control.</summary>
    <author><name>Sara Pieri</name></author>
    <category term="cs.RO" />
    <link title="pdf" href="https://arxiv.org/pdf/2612.19034v1" rel="related" type="application/pdf"/>
  </entry>
  <entry>
    <id>http://arxiv.org/abs/2612.18840v1</id>
    <updated>2026-12-11T17:06:57Z</updated>
    <published>2026-12-11T17:06:57Z</published>
    <title>Dash3R: Learning In-the-wild Dashcam Odometry</title>
    <summary>A latent-action world model for dashcam driving odometry.</summary>
    <author><name>Pujith Kachana</name></author>
    <category term="cs.CV" />
  </entry>
</feed>
"""

SAMPLE_OPENALEX_JSON = json.dumps(
    {
        "results": [
            {
                "id": "https://openalex.org/W4400012345",
                "display_name": "PLAMI: Efficient Robot Agents for Long-Horizon Manipulation",
                "doi": "https://doi.org/10.48550/arXiv.2612.19034",
                "publication_date": "2026-12-11",
                "cited_by_count": 7,
                "open_access": {"is_oa": True, "oa_url": "https://arxiv.org/abs/2612.19034"},
                "primary_location": {
                    "landing_page_url": "https://arxiv.org/abs/2612.19034",
                    "source": {"display_name": "IEEE Robotics Letters"},
                },
                "authorships": [{"author": {"display_name": "Sara Pieri"}}],
                "abstract_inverted_index": {"Short": [0], "abstract": [1]},
            },
            {
                "id": "https://openalex.org/W4400099999",
                "display_name": "High-Speed Micro-LED Visible Light Communication Link",
                "doi": "https://doi.org/10.1109/JLT.2026.999999",
                "publication_date": "2026-12-05",
                "cited_by_count": 12,
                "open_access": {"is_oa": False},
                "primary_location": {
                    "landing_page_url": "https://ieeexplore.ieee.org/document/999999",
                    "source": {"display_name": "Journal of Lightwave Technology"},
                },
                "authorships": [{"author": {"display_name": "Jane Doe"}}],
                "abstract_inverted_index": {
                    "We": [0],
                    "demonstrate": [1],
                    "a": [2],
                    "high-speed": [3],
                    "VLC": [4],
                    "receiver.": [5],
                },
            },
        ]
    }
).encode("utf-8")


class TestFrontierPaperRadarV3(unittest.TestCase):
    def test_word_boundary_prevents_false_positives(self):
        # `ris` must NOT match `Characteristic`; `led` must NOT match `enabled`
        self.assertFalse(ar.term_matches("ris", "error-characteristic analysis"))
        self.assertFalse(ar.term_matches("led", "phased array antenna enabled beamsteering"))
        self.assertTrue(ar.term_matches("ris", "reconfigurable ris assisted vlc"))
        self.assertTrue(ar.term_matches("led", "high-speed micro-led transmitter"))

    def test_contains_cjk_and_normalize(self):
        self.assertTrue(ar.contains_cjk("可见光通信"))
        self.assertFalse(ar.contains_cjk('"visible light communication"'))
        self.assertEqual(ar.normalize_arxiv_id("https://arxiv.org/pdf/2612.19034v2.pdf"), "2612.19034")
        self.assertEqual(ar.normalize_doi("https://doi.org/10.1109/JLT.2026.1"), "10.1109/jlt.2026.1")

    def test_build_queries(self):
        aq = ar.build_arxiv_search_query('"world model" OR VLA', "cs.RO,cs.AI")
        self.assertEqual(aq, '(all:"world model" OR all:VLA) AND (cat:cs.RO OR cat:cs.AI)')
        oq = ar.build_openalex_search_query('all:"visible light communication" OR ti:LiFi')
        self.assertEqual(oq, '"visible light communication" OR LiFi')

    def test_openalex_parse_and_cross_source_dedup(self):
        arxiv_papers = ar.parse_arxiv_atom(SAMPLE_ATOM_XML)
        oa_papers = ar.parse_openalex_works(SAMPLE_OPENALEX_JSON)
        self.assertEqual(len(oa_papers), 2)
        self.assertEqual(oa_papers[1]["summary"], "We demonstrate a high-speed VLC receiver.")
        self.assertEqual(oa_papers[1]["venue"], "Journal of Lightwave Technology")

        now = dt.datetime(2026, 12, 14, tzinfo=dt.timezone.utc)
        ranked, stats = ar.filter_and_rank_papers(
            arxiv_papers + oa_papers,
            days=30,
            limit=10,
            boost_terms=["robot", "manipulation", "vlc", "visible light communication"],
            exclude_terms=["dashcam", "odometry"],
            min_score=0,
            now_utc=now,
        )
        # PLAMI appears in both arXiv and OpenAlex -> merged once with richer metadata!
        self.assertEqual(stats["merged_duplicates"], 1)
        self.assertEqual(stats["skipped_low_score"], 1)
        by_id = {p["id"]: p for p in ranked}
        self.assertIn("2612.19034", by_id)
        self.assertEqual(by_id["2612.19034"]["source"], "arxiv+openalex")
        self.assertEqual(by_id["2612.19034"]["cited_by_count"], 7)
        self.assertEqual(by_id["2612.19034"]["venue"], "IEEE Robotics Letters")
        self.assertIn("W4400099999", by_id)

    def test_add_topic_and_markdown_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            topics_file = Path(tmp) / "topics.json"
            rc = ar.main(
                [
                    "--topics-file",
                    str(topics_file),
                    "--add-topic",
                    "test-vlc",
                    "--description",
                    "Test VLC",
                    "--sources",
                    "all",
                    "--query",
                    '"visible light communication"',
                    "--boost",
                    "vlc,led",
                ]
            )
            self.assertEqual(rc, 0)
            saved = ar.load_topics(topics_file)
            self.assertEqual(saved["test-vlc"]["sources"], ["arxiv", "openalex"])

        md = ar.render_markdown_digest(
            {
                "topic": "vlc",
                "fetched_at": "2026-12-14T15:00:00Z",
                "sources": ["arxiv", "openalex"],
                "user_query": "vlc",
                "count": 1,
                "stats": {"raw_count": 1, "merged_duplicates": 0, "skipped_low_score": 0},
                "papers": [
                    {
                        "id": "W1",
                        "source": "openalex",
                        "title": "Test Paper",
                        "url": "https://example.org",
                        "published": "2026-12-10T00:00:00Z",
                        "venue": "IEEE JLT",
                        "cited_by_count": 5,
                        "relevance_score": 4,
                        "authors": ["Alice"],
                        "summary": "Short abstract.",
                        "pdf_url": "",
                    }
                ],
            }
        )
        self.assertIn("# Frontier Paper Digest — `vlc`", md)
        self.assertIn("IEEE JLT", md)
        self.assertIn("**Citations**: 5", md)


if __name__ == "__main__":
    unittest.main()
