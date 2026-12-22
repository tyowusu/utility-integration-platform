"""Workspace location, configuration and the default settings written by `fos init`."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CONFIG = """\
# FreelanceOS configuration. Edit freely; `fos init` never overwrites this file.

[profile]
name = "Your Name"
title = "MuleSoft Certified Integration Developer"
email = "you@example.com"
website = ""
day_rate = 650            # used in proposals when a lead gives no budget
hourly_rate = 85
currency = "EUR"
payment_terms_days = 14
# Short positioning statement, reused by proposals and posts.
pitch = \"\"\"I design and deliver API-led integrations on MuleSoft Anypoint Platform:
Mule 4, DataWeave, RAML/OAS, CloudHub 2.0 and Runtime Fabric, with MUnit-tested,
CI/CD-deployed code and the runbooks your team needs to own it after handover.\"\"\"

[invoice]
business_name = "Your Name Consulting"
address = "Street, City, Country"
tax_id = ""
bank = "IBAN: XX00 0000 0000 0000 0000 0000 / BIC: XXXXXXX"
tax_rate = 0.0            # e.g. 0.22 for 22% VAT
next_number = 1
prefix = "INV"

[leads]
# RSS/Atom feeds of job posts (freelance boards, job sites, saved searches).
feeds = []
# Company job boards, by the name in the board's address: boards.greenhouse.io/<name>
# or job-boards.greenhouse.io/<name>, and jobs.ashbyhq.com/<name>. Every opening is
# scored, so only MuleSoft-relevant ones reach the brief.
greenhouse = []           # e.g. ["salesforce", "datadog"]
ashby = []                # e.g. ["ramp", "linear"]
# LinkedIn has no feed: save a job post (or a LinkedIn job-alert email as .eml) and
# drop .txt/.md/.eml files into <workspace>/inbox/; `fos leads fetch` imports them.
min_score = 40            # leads below this are archived automatically
followup_days = 4         # remind to follow up this many days after a proposal

[leads.keywords]
# keyword = weight. Matched case-insensitively against title + description.
mulesoft = 25
"mule 4" = 20
"mule4" = 20
anypoint = 20
dataweave = 15
"api-led" = 12
raml = 8
"cloudhub" = 10
"runtime fabric" = 8
munit = 6
salesforce = 6
sap = 5
"integration" = 5
"api" = 3
contract = 5
freelance = 5
remote = 5

[leads.negative]
# keyword = penalty
"boomi" = 15
"informatica" = 10
"full-time only" = 25
"unpaid" = 50
"internship" = 30

# Case studies get matched to leads by tag and cited in proposals.
[[portfolio]]
title = "Utility switching platform (ARERA-regulated)"
tags = ["salesforce", "sap", "utility", "energy", "api-led", "async"]
summary = "Mule 4 API-led platform integrating Salesforce, billing/MDM and the Italian SII hub, with governed CI/CD to two environments."

[[portfolio]]
title = "Example: Salesforce to ERP order sync"
tags = ["salesforce", "erp", "batch"]
summary = "Replace this with a real project: outcome, numbers, stack."

[ai]
# Uses the Anthropic API when the `anthropic` package and credentials are present
# (`ant auth login` or ANTHROPIC_API_KEY). Otherwise FreelanceOS falls back to templates.
enabled = true
model = "claude-opus-5-5"
effort = "medium"

[content]
# Posts are only ever drafted. Nothing is published without `fos content approve`,
# and FreelanceOS never posts to a network itself.
anonymise_clients = true
voice = "practical, specific, no hype; one concrete lesson per post"
"""

WORKSPACE_DIRS = [
    "inbox",
    "inbox/processed",
    "leads",
    "proposals",
    "clients",
    "projects",
    "invoices",
    "reports",
    "briefs",
    "content/drafts",
    "content/approved",
    "content/published",
    "content/rejected",
]


def workspace_root() -> Path:
    return Path(os.environ.get("FOS_HOME", Path.home() / "FreelanceOS")).expanduser()


@dataclass
class Workspace:
    root: Path

    @property
    def config_path(self) -> Path:
        return self.root / "config.toml"

    @property
    def db_path(self) -> Path:
        return self.root / "fos.db"

    def path(self, *parts: str) -> Path:
        return self.root.joinpath(*parts)

    def exists(self) -> bool:
        return self.config_path.exists()

    def config(self) -> dict:
        with open(self.config_path, "rb") as fh:
            return tomllib.load(fh)

    def init(self) -> list[str]:
        created = []
        self.root.mkdir(parents=True, exist_ok=True)
        for d in WORKSPACE_DIRS:
            p = self.path(d)
            if not p.exists():
                p.mkdir(parents=True)
                created.append(d + "/")
        if not self.config_path.exists():
            self.config_path.write_text(DEFAULT_CONFIG, encoding="utf-8")
            created.append("config.toml")
        return created


def set_config_value(ws: Workspace, section: str, key: str, value: int) -> None:
    """Rewrite one integer `key = value` line inside `[section]` (used for invoice numbering)."""
    lines = ws.config_path.read_text(encoding="utf-8").splitlines(keepends=True)
    current = None
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            current = stripped.strip("[]")
        elif current == section and stripped.split("=")[0].strip() == key:
            lines[i] = f"{key} = {value}\n"
            ws.config_path.write_text("".join(lines), encoding="utf-8")
            return
    raise KeyError(f"[{section}] {key} not found in config.toml")
