"""Lead generation: import job posts from feeds and an inbox folder, score them, draft proposals."""

from __future__ import annotations

import email
import email.policy
import hashlib
import html
import json
import re
import shutil
import sqlite3
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from fos import ai
from fos.config import Workspace
from fos.util import slugify, write_md

ATOM = "{http://www.w3.org/2005/Atom}"


@dataclass
class RawLead:
    source: str
    title: str
    url: str
    description: str

    @property
    def fingerprint(self) -> str:
        key = (self.url or self.title + self.description[:200]).strip().lower()
        return hashlib.sha256(key.encode()).hexdigest()[:16]


def _strip_html(text: str) -> str:
    text = re.sub(r"<br\s*/?>|</p>", "\n", text or "", flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"\n{3,}", "\n\n", html.unescape(text)).strip()


def parse_feed(xml_bytes: bytes, source: str) -> list[RawLead]:
    root = ET.fromstring(xml_bytes)
    leads = []
    for item in root.iter("item"):  # RSS 2.0
        leads.append(RawLead(
            source=source,
            title=(item.findtext("title") or "").strip(),
            url=(item.findtext("link") or "").strip(),
            description=_strip_html(item.findtext("description") or ""),
        ))
    for entry in root.iter(f"{ATOM}entry"):  # Atom
        link = entry.find(f"{ATOM}link")
        leads.append(RawLead(
            source=source,
            title=(entry.findtext(f"{ATOM}title") or "").strip(),
            url=link.get("href", "") if link is not None else "",
            description=_strip_html(entry.findtext(f"{ATOM}summary")
                                    or entry.findtext(f"{ATOM}content") or ""),
        ))
    return [lead for lead in leads if lead.title]


GREENHOUSE_API = "https://boards-api.greenhouse.io/v1/boards/{}/jobs?content=true"
ASHBY_API = "https://api.ashbyhq.com/posting-api/job-board/{}?includeCompensation=true"


def _location(job: dict) -> str:
    loc = job.get("location")
    name = loc.get("name", "") if isinstance(loc, dict) else (loc or "")
    if job.get("isRemote") and "remote" not in name.lower():
        name = f"{name} (remote)".strip()
    return name


def parse_greenhouse(data: bytes, source: str) -> list[RawLead]:
    """A Greenhouse job board: boards-api.greenhouse.io/v1/boards/<company>/jobs?content=true."""
    leads = []
    for job in json.loads(data).get("jobs", []):
        # Greenhouse sends the description as HTML with its tags entity-escaped.
        body = _strip_html(html.unescape(job.get("content") or ""))
        loc = _location(job)
        leads.append(RawLead(source=source, title=(job.get("title") or "").strip(),
                             url=job.get("absolute_url") or "",
                             description=f"Location: {loc}\n\n{body}" if loc else body))
    return [lead for lead in leads if lead.title]


def parse_ashby(data: bytes, source: str) -> list[RawLead]:
    """An Ashby job board: api.ashbyhq.com/posting-api/job-board/<company>."""
    leads = []
    for job in json.loads(data).get("jobs", []):
        if job.get("isListed") is False:
            continue
        body = (job.get("descriptionPlain") or _strip_html(job.get("descriptionHtml") or "")).strip()
        extra = [x for x in (_location(job), job.get("employmentType") or "",
                             (job.get("compensation") or {}).get("compensationTierSummary") or "") if x]
        leads.append(RawLead(source=source, title=(job.get("title") or "").strip(),
                             url=job.get("jobUrl") or job.get("applyUrl") or "",
                             description="\n".join(extra + ["", body]).strip()))
    return [lead for lead in leads if lead.title]


def sources(cfg: dict) -> list[tuple[str, str]]:
    """Every URL to fetch, with its format: feeds plus Greenhouse and Ashby boards by company."""
    lc = cfg.get("leads", {})
    out = []
    for url in lc.get("feeds", []):
        kind = ("greenhouse" if "boards-api.greenhouse.io" in url
                else "ashby" if "api.ashbyhq.com/posting-api" in url else "feed")
        out.append((url, kind))
    out += [(GREENHOUSE_API.format(b.strip()), "greenhouse") for b in lc.get("greenhouse", [])]
    out += [(ASHBY_API.format(b.strip()), "ashby") for b in lc.get("ashby", [])]
    return out


PARSERS = {"feed": parse_feed, "greenhouse": parse_greenhouse, "ashby": parse_ashby}


def parse_inbox_file(path: Path) -> RawLead:
    if path.suffix.lower() == ".eml":
        msg = email.message_from_bytes(path.read_bytes(), policy=email.policy.default)
        body = msg.get_body(preferencelist=("plain", "html"))
        text = body.get_content() if body else ""
        title = str(msg.get("subject", path.stem))
        description = _strip_html(text)
    else:
        text = path.read_text(encoding="utf-8", errors="replace").strip()
        first, _, rest = text.partition("\n")
        title = first.lstrip("# ").strip() or path.stem
        description = rest.strip()
    url_match = re.search(r"https?://\S+", description)
    return RawLead(source=f"inbox:{path.name}", title=title,
                   url=url_match.group(0).rstrip(").,") if url_match else "",
                   description=description)


def score(cfg: dict, lead: RawLead) -> tuple[int, list[str]]:
    text = f"{lead.title}\n{lead.description}".lower()
    lc = cfg.get("leads", {})
    total, matched = 0, []
    for kw, weight in lc.get("keywords", {}).items():
        if re.search(r"(?<![a-z0-9])" + re.escape(kw.lower()) + r"(?![a-z0-9])", text):
            total += int(weight)
            matched.append(kw)
    for kw, penalty in lc.get("negative", {}).items():
        if kw.lower() in text:
            total -= int(penalty)
            matched.append(f"-{kw}")
    # A stated budget at or above the configured rates is a strong signal.
    rate = cfg.get("profile", {}).get("hourly_rate", 0)
    for m in re.finditer(r"[$€£]\s?(\d{2,4})\s?(?:/|per\s)?\s?(?:h|hr|hour)", text):
        if rate and int(m.group(1)) >= rate:
            total += 10
            matched.append(f"rate {m.group(0)}")
            break
    return max(0, min(100, total)), matched


def fetch(ws: Workspace, conn: sqlite3.Connection, cfg: dict) -> dict:
    raw: list[RawLead] = []
    errors = []
    for url, kind in sources(cfg):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "FreelanceOS/0.1"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw.extend(PARSERS[kind](resp.read(), source=url))
        except Exception as e:  # one broken feed must not stop the run
            errors.append(f"{url}: {e}")
    inbox = ws.path("inbox")
    inbox_files = [p for p in sorted(inbox.iterdir())
                   if p.is_file() and p.suffix.lower() in {".txt", ".md", ".eml"}]
    for p in inbox_files:
        raw.append(parse_inbox_file(p))

    min_score = cfg.get("leads", {}).get("min_score", 40)
    added = archived = dupes = 0
    for lead in raw:
        s, matched = score(cfg, lead)
        status = "new" if s >= min_score else "archived"
        cur = conn.execute(
            "INSERT OR IGNORE INTO leads (fingerprint, source, title, url, description,"
            " score, matched, status) VALUES (?,?,?,?,?,?,?,?)",
            (lead.fingerprint, lead.source, lead.title, lead.url, lead.description,
             s, ", ".join(matched), status))
        if cur.rowcount == 0:
            dupes += 1
        elif status == "new":
            added += 1
        else:
            archived += 1
    conn.commit()
    for p in inbox_files:
        shutil.move(str(p), ws.path("inbox", "processed", p.name))
    return {"added": added, "archived": archived, "duplicates": dupes, "errors": errors}


def matching_portfolio(cfg: dict, lead_text: str, limit: int = 2) -> list[dict]:
    text = lead_text.lower()
    ranked = sorted(cfg.get("portfolio", []),
                    key=lambda p: -sum(t.lower() in text for t in p.get("tags", [])))
    return ranked[:limit]


def template_proposal(cfg: dict, lead: sqlite3.Row, cases: list[dict]) -> str:
    p = cfg["profile"]
    case_lines = "\n".join(f"- **{c['title']}**: {c['summary']}" for c in cases) or "- [add a relevant case study]"
    return f"""Hi [name],

I read your post "{lead['title']}" and it lines up closely with the work I do.

{p['pitch'].strip()}

**How I would approach it**

1. A short discovery call to confirm systems, volumes, SLAs and who owns each API.
2. API-led design: system, process and experience APIs specified in RAML/OAS and
   published to Exchange before build, so your team can review the contract first.
3. Build in Mule 4 with DataWeave transformations, MUnit tests and CI/CD to your
   target runtime (CloudHub 2.0 / Runtime Fabric), with error handling and
   monitoring set up from day one.
4. Handover: runbook, alerting and a walkthrough, so your team can own it.

**Relevant work**

{case_lines}

**Commercials**

[fixed price or estimate] — my rate is {p['currency']} {p['hourly_rate']}/hour or
{p['currency']} {p['day_rate']}/day. I can start [start date].

Could we do a 20-minute call this week to go through the details?

Best regards,
{p['name']}
{p['title']}
"""


def propose(ws: Workspace, conn: sqlite3.Connection, cfg: dict, lead_id: int) -> Path:
    lead = conn.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()
    if lead is None:
        raise SystemExit(f"No lead with id {lead_id}")
    cases = matching_portfolio(cfg, f"{lead['title']} {lead['description']}")
    p = cfg["profile"]
    prompt = f"""Write a freelance proposal (under 300 words) replying to this job post.

Job post title: {lead['title']}
Job post:
{lead['description'][:6000]}

About me: {p['name']}, {p['title']}.
{p['pitch']}
Rates: {p['currency']} {p['hourly_rate']}/hour, {p['currency']} {p['day_rate']}/day.

Case studies I may cite (only these):
{chr(10).join(f"- {c['title']}: {c['summary']}" for c in cases)}

Structure: a first line showing I understood their specific problem; a 3-4 step
approach using MuleSoft API-led practice where relevant; one or two relevant case
studies; commercials with a [placeholder] where the price depends on scope; a
call to action for a short call. Sign off as {p['name']}."""
    body = ai.draft(cfg, prompt) or template_proposal(cfg, lead, cases)
    path = ws.path("proposals", f"{date.today():%Y-%m-%d}-{lead_id}-{slugify(lead['title'])[:50]}.md")
    write_md(path, {"lead_id": lead_id, "lead": lead["title"], "url": lead["url"] or "",
                    "score": lead["score"], "status": "draft"}, body)
    conn.execute("UPDATE leads SET proposal_path = ? WHERE id = ?", (str(path), lead_id))
    conn.commit()
    return path


def mark(conn: sqlite3.Connection, lead_id: int, status: str) -> None:
    extra = ", proposed_at = date('now')" if status == "proposed" else ""
    cur = conn.execute(f"UPDATE leads SET status = ?{extra} WHERE id = ?", (status, lead_id))
    if cur.rowcount == 0:
        raise SystemExit(f"No lead with id {lead_id}")
    conn.commit()


def followups_due(conn: sqlite3.Connection, cfg: dict) -> list[sqlite3.Row]:
    days = int(cfg.get("leads", {}).get("followup_days", 4))
    return conn.execute(
        "SELECT * FROM leads WHERE status = 'proposed' AND proposed_at <= date('now', ?)"
        " ORDER BY proposed_at", (f"-{days} days",)).fetchall()
