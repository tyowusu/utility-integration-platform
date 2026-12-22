"""End-to-end tests. Run with: python -m unittest discover -s tests (AI is disabled here)."""

import contextlib
import io
import os
import re
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from fos import cli, leads

RSS = b"""<?xml version="1.0"?><rss><channel>
<item><title>Senior MuleSoft developer (Mule 4, DataWeave) - remote contract</title>
<link>https://jobs.example/1</link>
<description>&lt;p&gt;Anypoint, API-led, Salesforce. $95/hour.&lt;/p&gt;</description></item>
<item><title>Boomi engineer, full-time only</title><link>https://jobs.example/2</link>
<description>Dell Boomi</description></item>
</channel></rss>"""


GREENHOUSE = b"""{"jobs": [{"title": "MuleSoft Integration Engineer (Mule 4)",
  "absolute_url": "https://boards.greenhouse.io/acme/jobs/1", "location": {"name": "Remote, EU"},
  "content": "&lt;p&gt;Anypoint, DataWeave and API-led design.&lt;/p&gt;"},
 {"title": "Office manager", "absolute_url": "https://boards.greenhouse.io/acme/jobs/2",
  "location": {"name": "Berlin"}, "content": "&lt;p&gt;Front desk.&lt;/p&gt;"}]}"""

ASHBY = b"""{"jobs": [{"title": "Integration Developer - MuleSoft", "isListed": true,
  "jobUrl": "https://jobs.ashbyhq.com/acme/abc", "location": "Amsterdam", "isRemote": true,
  "employmentType": "Contract", "descriptionPlain": "Mule 4, CloudHub, RAML."},
 {"title": "Hidden role", "isListed": false, "jobUrl": "https://jobs.ashbyhq.com/acme/x"}]}"""


class FosTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["FOS_HOME"] = self.tmp.name
        self.root = Path(self.tmp.name)
        self.run_fos("init")
        cfg = (self.root / "config.toml").read_text()
        (self.root / "config.toml").write_text(cfg.replace("enabled = true", "enabled = false"))

    def tearDown(self):
        self.tmp.cleanup()

    def run_fos(self, *args) -> str:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(cli.main(list(args)), 0)
        return buf.getvalue()

    def test_feed_parsing_and_scoring(self):
        parsed = leads.parse_feed(RSS, "test")
        self.assertEqual(len(parsed), 2)
        from fos.config import Workspace
        cfg = Workspace(self.root).config()
        good, matched = leads.score(cfg, parsed[0])
        bad, _ = leads.score(cfg, parsed[1])
        self.assertGreaterEqual(good, 80)
        self.assertIn("dataweave", matched)
        self.assertEqual(bad, 0)

    def test_job_board_sources(self):
        gh = leads.parse_greenhouse(GREENHOUSE, "gh")
        self.assertEqual([lead.url for lead in gh], ["https://boards.greenhouse.io/acme/jobs/1",
                                                     "https://boards.greenhouse.io/acme/jobs/2"])
        self.assertIn("Anypoint, DataWeave", gh[0].description)
        self.assertNotIn("<p>", gh[0].description)
        self.assertIn("Remote, EU", gh[0].description)
        ab = leads.parse_ashby(ASHBY, "ashby")
        self.assertEqual(len(ab), 1)  # unlisted jobs are skipped
        self.assertIn("Contract", ab[0].description)
        self.assertIn("(remote)", ab[0].description)
        from fos.config import Workspace
        cfg = Workspace(self.root).config()
        self.assertGreaterEqual(leads.score(cfg, gh[0])[0], cfg["leads"]["min_score"])
        self.assertLess(leads.score(cfg, gh[1])[0], cfg["leads"]["min_score"])
        cfg["leads"].update(greenhouse=["acme"], ashby=["acme"],
                            feeds=["https://boards-api.greenhouse.io/v1/boards/other/jobs"])
        self.assertEqual(leads.sources(cfg), [
            ("https://boards-api.greenhouse.io/v1/boards/other/jobs", "greenhouse"),
            ("https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true", "greenhouse"),
            ("https://api.ashbyhq.com/posting-api/job-board/acme?includeCompensation=true", "ashby")])

    def test_inbox_to_proposal_to_followup(self):
        (self.root / "inbox" / "post.md").write_text(
            "# MuleSoft integration for Salesforce and SAP\n\nWe need a Mule 4 freelance "
            "developer, remote, API-led, CloudHub. https://example.com/job/9\n")
        out = self.run_fos("leads", "fetch")
        self.assertIn("1 new", out)
        self.assertTrue((self.root / "inbox" / "processed" / "post.md").exists())
        # The same post dropped in again is recognised as a duplicate.
        (self.root / "inbox" / "processed" / "post.md").rename(self.root / "inbox" / "post.md")
        self.assertIn("1 seen before", self.run_fos("leads", "fetch"))
        out = self.run_fos("propose", "1")
        proposal = Path(re.search(r"Proposal draft: (\S+)", out).group(1))
        text = proposal.read_text()
        self.assertIn("Utility switching platform", text)  # tag-matched case study
        self.run_fos("leads", "mark", "1", "proposed")
        from fos.db import connect
        conn = connect(self.root / "fos.db")
        conn.execute("UPDATE leads SET proposed_at = ?", ((date.today() - timedelta(days=5)).isoformat(),))
        conn.commit()
        conn.close()
        brief = Path(re.search(r"Brief: (\S+)", self.run_fos("brief")).group(1)).read_text()
        self.assertIn("Follow-ups due (1)", brief)

    def test_delivery_and_invoice(self):
        self.run_fos("client", "add", "Acme Energy", "--email", "ap@acme.example", "--rate", "100")
        out = self.run_fos("project", "new", "acme-energy", "Order Sync", "--due",
                           (date.today() + timedelta(days=3)).isoformat())
        folder = Path(out.split("Project folder: ")[1].strip())
        self.assertTrue((folder / "checklist.md").exists())
        self.assertTrue((folder / "api-spec" / "order-sync-sapi.raml").exists())
        checklist = folder / "checklist.md"
        checklist.write_text(checklist.read_text().replace("- [ ] Kick-off", "- [x] Kick-off", 1))
        self.run_fos("log", "acme-energy-order-sync", "6", "DataWeave mapping for orders")
        self.run_fos("log", "acme-energy-order-sync", "2.5", "MUnit tests")
        status = Path(self.run_fos("status", "acme-energy-order-sync").split(": ")[1].strip())
        self.assertIn("8.5", status.read_text())
        brief = Path(self.run_fos("brief").split(": ")[1].strip()).read_text()
        self.assertIn("1/", brief)
        self.assertIn("due in 3d", brief)
        self.assertIn("8.5h", brief)
        inv = Path(re.search(r"Invoice: (\S+)", self.run_fos("invoice", "create", "acme-energy")).group(1))
        html = inv.read_text()
        self.assertIn("850.00", html)
        self.assertIn("INV-", inv.name)
        self.assertIn("next_number = 2", (self.root / "config.toml").read_text())
        with self.assertRaises(SystemExit):  # everything already billed
            cli.main(["invoice", "create", "acme-energy"])
        self.run_fos("invoice", "paid", inv.stem)
        self.assertIn("paid", self.run_fos("invoice", "list"))

    def test_content_requires_approval(self):
        out = self.run_fos("content", "draft", "--topic", "Idempotent retries in Mule 4")
        draft = Path(out.split("approval): ")[1].split("\n")[0])
        self.assertTrue(draft.exists())
        with self.assertRaises(SystemExit):  # cannot publish a draft that was never approved
            cli.main(["content", "published", "1"])
        draft.write_text(draft.read_text() + "\nMy edit.\n")
        approved = Path(self.run_fos("content", "approve", "1").split(": ")[1].split("\n")[0])
        self.assertFalse(draft.exists())
        self.assertIn("My edit.", approved.read_text())
        self.run_fos("content", "published", "1")
        self.assertTrue((self.root / "content" / "published" / approved.name).exists())
        with self.assertRaises(SystemExit):  # published posts cannot be re-approved
            cli.main(["content", "approve", "1"])


if __name__ == "__main__":
    unittest.main()
