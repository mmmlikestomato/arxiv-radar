import datetime as dt
import unittest

import arxiv_radar as ar


SAMPLE_ATOM_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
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


class TestArxivRadarV2(unittest.TestCase):
    def test_contains_cjk(self):
        self.assertTrue(ar.contains_cjk("具身智能"))
        self.assertFalse(ar.contains_cjk('"world model" OR VLA'))

    def test_normalize_arxiv_id(self):
        self.assertEqual(ar.normalize_arxiv_id("2612.19034v2"), "2612.19034")
        self.assertEqual(ar.normalize_arxiv_id("https://arxiv.org/abs/2612.19034"), "2612.19034")
        self.assertEqual(ar.normalize_arxiv_id("https://arxiv.org/pdf/2612.19034v1.pdf"), "2612.19034")

    def test_build_search_query(self):
        q = ar.build_search_query('"world model" OR VLA', "cs.RO,cs.AI")
        self.assertEqual(q, '(all:"world model" OR all:VLA) AND (cat:cs.RO OR cat:cs.AI)')

    def test_parse_and_rank_filters_noise_and_dedups(self):
        papers = ar.parse_atom_entries(SAMPLE_ATOM_XML)
        self.assertEqual(len(papers), 2)
        self.assertEqual(papers[0]["id"], "2612.19034")
        self.assertEqual(papers[0]["source"], "arxiv")

        now = dt.datetime(2026, 12, 14, tzinfo=dt.timezone.utc)
        ranked, stats = ar.filter_and_rank_papers(
            papers,
            days=14,
            limit=10,
            boost_terms=["robot", "manipulation", "vision-language-action", "world model"],
            exclude_terms=["dashcam", "odometry"],
            min_score=0,
            now_utc=now,
        )
        # Dash3R scores +1 (world model in summary) - 6 (dashcam + odometry) = -5 -> filtered out!
        self.assertEqual([p["id"] for p in ranked], ["2612.19034"])
        self.assertEqual(stats["skipped_low_score"], 1)

        # Incremental dedup skips already-seen papers
        unseen, stats2 = ar.filter_and_rank_papers(
            papers,
            days=14,
            limit=10,
            seen_ids={"2612.19034"},
            only_new=True,
            boost_terms=["robot", "manipulation"],
            exclude_terms=["dashcam", "odometry"],
            min_score=0,
            now_utc=now,
        )
        self.assertEqual(unseen, [])
        self.assertEqual(stats2["skipped_seen"], 1)


if __name__ == "__main__":
    unittest.main()
