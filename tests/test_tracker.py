import hashlib
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from tracker import entries, read_issue, route


DAY = date(2026, 11, 26)
URL = "https://huggingface.co/blog/allenai/example"
ISSUE = f"""# Test digest 2026-11-26
### Hugging Face
- **[Example]({URL})**
  <sub>🕐 2026-11-25T20:00:00Z</sub>
### 🔥 Trending on HackerNews
- **[An interesting item](https://example.org/post)** — ⭐ 90 pts
_2 stories · multiple sources_
"""


class UpstreamFormat(unittest.TestCase):
    def test_date_and_source(self):
        official, community = entries(ISSUE)
        self.assertEqual(official["date"], str(DAY))
        self.assertEqual(route(official, DAY, DAY), "")
        self.assertEqual(route(community, DAY, DAY), "媒体或社区线索")
        self.assertEqual(route(official | {"url": "https://example.org/blog/allenai/example"},
                               DAY, DAY), "原文域名待核")

    def test_incomplete_parse(self):
        with self.assertRaises(ValueError):
            entries(ISSUE.replace("2 stories", "3 stories"))

    def test_first_party_body_and_popularity(self):
        paragraph = "Original research evidence with enough detail to check the reported study. " * 2
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            file = root / "issue.md"
            file.write_text(ISSUE, encoding="utf-8")
            (root / hashlib.sha256(URL.encode()).hexdigest()).touch()
            for counter, expected in [("", []), ("Upvote 0", [0]), ("Upvote 8", [8])]:
                page = f'<main><h1>Example</h1><article>Related links</article><p>{paragraph}</p></main>'
                page += f'<div role="checkbox">{counter}</div>'
                with patch("tracker.fetch", return_value=page.encode()):
                    items, log = read_issue(DAY, DAY, root, file=file)
                self.assertEqual(log["upstream"], sum(log["routing"].values()))
                self.assertEqual(len(items), 1)
                self.assertTrue(items[0]["excerpt"].startswith("Original research"))
                self.assertEqual([s["value"] for s in items[0]["signals"]], expected)


if __name__ == "__main__":
    unittest.main()
