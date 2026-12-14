"""Client delivery: clients, MuleSoft project scaffolds, time tracking, status reports, invoices."""

from __future__ import annotations

import html
import re
import sqlite3
from datetime import date, timedelta
from pathlib import Path

from fos import ai
from fos.config import Workspace, set_config_value
from fos.util import slugify, write_md

PROJECT_KINDS = {
    "api-led": "New API-led integration (system / process / experience APIs)",
    "migration": "Mule 3 to Mule 4, or another iPaaS to MuleSoft",
    "support": "Retainer / production support and enhancements",
    "audit": "Architecture or code review of an existing Anypoint estate",
}

CHECKLIST = {
    "Discovery": [
        "Kick-off held; stakeholders, systems and owners listed",
        "Non-functional requirements agreed (volumes, latency, SLAs, retention)",
        "Access granted: Anypoint org/business group, environments, source systems, VPN",
        "Scope, assumptions and change process confirmed in writing",
    ],
    "Design": [
        "Integration catalogue entry / sequence diagrams drafted",
        "API specs (RAML/OAS) written in Design Center and reviewed",
        "Specs and fragments published to Exchange",
        "Error handling, retry and DLQ strategy agreed",
        "Security: client-id enforcement / OAuth, secure properties, TLS",
    ],
    "Build": [
        "Project from parent POM / template; properties per environment",
        "DataWeave mappings with sample payloads",
        "Global error handler and correlation IDs",
        "MUnit tests, coverage >= 80%",
        "Logging and monitoring (Anypoint Monitoring / external APM) wired",
    ],
    "Deploy": [
        "CI/CD pipeline (Maven + mule-maven-plugin) green",
        "Deployed to DEV/TEST on CloudHub 2.0 / RTF",
        "API Manager instance + policies applied",
        "UAT signed off",
        "Production deployment and smoke test",
    ],
    "Handover": [
        "Runbook (alerts, restart, replay, common failures)",
        "Exchange documentation and README updated",
        "Knowledge-transfer session held",
        "Final invoice sent",
    ],
}

SKIP_PHASES = {"support": {"Discovery"}, "audit": {"Build", "Deploy"}}

RAML_SKELETON = """#%RAML 1.0
title: {name} System API
version: v1
mediaType: application/json
protocols: [HTTPS]

traits:
  client-id-required:
    headers:
      client_id: {{ type: string }}
      client_secret: {{ type: string }}

/health:
  get:
    responses:
      200:
        body:
          example: {{ "status": "UP" }}
"""


def add_client(conn: sqlite3.Connection, cfg: dict, name: str, email: str | None,
               rate: float | None, currency: str | None) -> str:
    slug = slugify(name)
    p = cfg["profile"]
    conn.execute("INSERT INTO clients (slug, name, email, rate, currency) VALUES (?,?,?,?,?)",
                 (slug, name, email, rate or p["hourly_rate"], currency or p["currency"]))
    conn.commit()
    return slug


def get_client(conn: sqlite3.Connection, slug: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM clients WHERE slug = ?", (slug,)).fetchone()
    if row is None:
        raise SystemExit(f"No client '{slug}'. Add it with: fos client add \"Name\"")
    return row


def get_project(conn: sqlite3.Connection, slug: str) -> sqlite3.Row:
    row = conn.execute(
        "SELECT p.*, c.slug AS client_slug, c.name AS client_name, c.rate, c.currency"
        " FROM projects p JOIN clients c ON c.id = p.client_id WHERE p.slug = ?", (slug,)).fetchone()
    if row is None:
        raise SystemExit(f"No project '{slug}'")
    return row


def new_project(ws: Workspace, conn: sqlite3.Connection, client_slug: str, name: str,
                kind: str, due: str | None) -> Path:
    client = get_client(conn, client_slug)
    slug = f"{client['slug']}-{slugify(name)}"
    conn.execute("INSERT INTO projects (slug, client_id, name, kind, due) VALUES (?,?,?,?,?)",
                 (slug, client["id"], name, kind, due))
    conn.commit()

    root = ws.path("projects", slug)
    (root / "status").mkdir(parents=True, exist_ok=True)
    (root / "notes").mkdir(exist_ok=True)
    write_md(root / "README.md",
             {"client": client["name"], "project": name, "kind": kind, "due": due or ""},
             f"# {name}\n\n{PROJECT_KINDS[kind]}\n\n## Context\n\n[What the client needs and why]\n\n"
             "## Systems\n\n| System | Owner | Access | Notes |\n|---|---|---|---|\n\n"
             "## Decisions\n\n- [date] [decision] — [reason]\n")
    lines = [f"# Delivery checklist — {name}", ""]
    for phase, items in CHECKLIST.items():
        if phase in SKIP_PHASES.get(kind, set()):
            continue
        lines.append(f"## {phase}")
        lines += [f"- [ ] {item}" for item in items] + [""]
    (root / "checklist.md").write_text("\n".join(lines), encoding="utf-8")
    if kind in {"api-led", "migration"}:
        (root / "api-spec").mkdir(exist_ok=True)
        (root / "api-spec" / f"{slugify(name)}-sapi.raml").write_text(
            RAML_SKELETON.format(name=name), encoding="utf-8")
    return root


def checklist_progress(ws: Workspace, project_slug: str) -> tuple[int, int, list[str]]:
    path = ws.path("projects", project_slug, "checklist.md")
    if not path.exists():
        return 0, 0, []
    text = path.read_text(encoding="utf-8")
    done = re.findall(r"^- \[[xX]\] (.+)$", text, flags=re.M)
    todo = re.findall(r"^- \[ \] (.+)$", text, flags=re.M)
    return len(done), len(done) + len(todo), todo


def log_time(conn: sqlite3.Connection, project_slug: str, hours: float, note: str,
             day: str | None) -> None:
    project = get_project(conn, project_slug)
    conn.execute("INSERT INTO time_entries (project_id, day, hours, note) VALUES (?,?,?,?)",
                 (project["id"], day or date.today().isoformat(), hours, note))
    conn.commit()


def status_report(ws: Workspace, conn: sqlite3.Connection, cfg: dict, project_slug: str,
                  days: int = 7) -> Path:
    project = get_project(conn, project_slug)
    since = (date.today() - timedelta(days=days)).isoformat()
    entries = conn.execute(
        "SELECT day, hours, note FROM time_entries WHERE project_id = ? AND day >= ? ORDER BY day",
        (project["id"], since)).fetchall()
    total = sum(e["hours"] for e in entries)
    done, all_items, todo = checklist_progress(ws, project_slug)
    work = "\n".join(f"- {e['day']}: {e['note']} ({e['hours']:g}h)" for e in entries) or "- [no time logged]"
    next_items = "\n".join(f"- {t}" for t in todo[:5]) or "- [none]"
    fallback = f"""# Status report — {project['name']}

**Period:** {since} to {date.today()}  ·  **Hours:** {total:g}  ·  **Checklist:** {done}/{all_items}

## Done this period
{work}

## Next
{next_items}

## Risks / blockers
- [none / describe]

## Decisions needed from you
- [none / describe]
"""
    prompt = f"""Turn these notes into a concise weekly status report for the client
of a MuleSoft integration project. Keep every fact; do not add any. Sections: Summary (2
sentences), Done this period, Next, Risks / blockers (placeholder if none known),
Decisions needed (placeholder if none known). Include hours ({total:g}h) and checklist
progress ({done}/{all_items}).

Project: {project['name']} for {project['client_name']}
Time entries:
{work}
Next checklist items:
{next_items}"""
    body = ai.draft(cfg, prompt) if entries else None
    path = ws.path("projects", project_slug, "status", f"{date.today():%Y-%m-%d}.md")
    write_md(path, {"project": project["name"], "hours": total}, body or fallback)
    return path


def create_invoice(ws: Workspace, conn: sqlite3.Connection, cfg: dict, client_slug: str,
                   until: str | None) -> Path:
    client = get_client(conn, client_slug)
    until = until or date.today().isoformat()
    entries = conn.execute(
        "SELECT t.*, p.name AS project FROM time_entries t JOIN projects p ON p.id = t.project_id"
        " WHERE p.client_id = ? AND t.invoice_id IS NULL AND t.day <= ? ORDER BY t.day",
        (client["id"], until)).fetchall()
    if not entries:
        raise SystemExit(f"No unbilled time for {client['name']} up to {until}")

    inv = cfg["invoice"]
    number = f"{inv.get('prefix', 'INV')}-{date.today():%Y}-{int(inv.get('next_number', 1)):04d}"
    rate, cur = client["rate"], client["currency"]
    by_project: dict[str, float] = {}
    for e in entries:
        by_project[e["project"]] = by_project.get(e["project"], 0) + e["hours"]
    subtotal = round(sum(h * rate for h in by_project.values()), 2)
    tax = round(subtotal * float(inv.get("tax_rate", 0)), 2)
    total = subtotal + tax
    issued = date.today()
    due = issued + timedelta(days=int(cfg["profile"].get("payment_terms_days", 14)))

    cur_ = conn.execute(
        "INSERT INTO invoices (number, client_id, issued, due, subtotal, tax, total, currency)"
        " VALUES (?,?,?,?,?,?,?,?)",
        (number, client["id"], issued.isoformat(), due.isoformat(), subtotal, tax, total, cur))
    invoice_id = cur_.lastrowid
    conn.executemany("UPDATE time_entries SET invoice_id = ? WHERE id = ?",
                     [(invoice_id, e["id"]) for e in entries])

    rows = "".join(
        f"<tr><td>{html.escape(name)}</td><td>{h:g}</td><td>{rate:,.2f}</td><td>{h * rate:,.2f}</td></tr>"
        for name, h in by_project.items())
    detail = "".join(
        f"<tr><td>{e['day']}</td><td>{html.escape(e['project'])}</td>"
        f"<td>{html.escape(e['note'] or '')}</td><td>{e['hours']:g}</td></tr>" for e in entries)
    esc = lambda s: html.escape(str(s))
    doc = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Invoice {number}</title>
<style>
body{{font:14px/1.5 system-ui,sans-serif;max-width:760px;margin:40px auto;color:#1f2328}}
h1{{font-size:24px;margin:0}} table{{width:100%;border-collapse:collapse;margin:16px 0}}
th,td{{text-align:left;padding:6px 8px;border-bottom:1px solid #d0d7de}}
td:nth-child(n+2),th:nth-child(n+2){{text-align:right}} .detail td:nth-child(3){{text-align:left}}
.meta{{display:flex;justify-content:space-between;margin:24px 0}} .total{{font-weight:600}}
small{{color:#59636e}} @media print{{body{{margin:0}}}}
</style></head><body>
<h1>Invoice {number}</h1>
<div class="meta">
<div><strong>{esc(inv['business_name'])}</strong><br>{esc(inv['address'])}<br>{esc(inv.get('tax_id', ''))}</div>
<div><strong>Bill to</strong><br>{esc(client['name'])}<br>{esc(client['email'] or '')}</div>
<div>Issued: {issued}<br>Due: {due}</div>
</div>
<table><thead><tr><th>Project</th><th>Hours</th><th>Rate ({cur})</th><th>Amount ({cur})</th></tr></thead>
<tbody>{rows}</tbody></table>
<table><tr><td>Subtotal</td><td>{subtotal:,.2f}</td></tr>
<tr><td>Tax ({float(inv.get('tax_rate', 0)) * 100:g}%)</td><td>{tax:,.2f}</td></tr>
<tr class="total"><td>Total due</td><td>{cur} {total:,.2f}</td></tr></table>
<p>Payment within {cfg['profile'].get('payment_terms_days', 14)} days to {esc(inv['bank'])}</p>
<h3>Time detail</h3>
<table class="detail"><thead><tr><th>Date</th><th>Project</th><th>Work</th><th>Hours</th></tr></thead>
<tbody>{detail}</tbody></table>
<small>Open in a browser and print to PDF.</small>
</body></html>
"""
    path = ws.path("invoices", f"{number}.html")
    path.write_text(doc, encoding="utf-8")
    conn.execute("UPDATE invoices SET path = ? WHERE id = ?", (str(path), invoice_id))
    conn.commit()
    set_config_value(ws, "invoice", "next_number", int(inv.get("next_number", 1)) + 1)
    return path


def mark_paid(conn: sqlite3.Connection, number: str) -> None:
    cur = conn.execute("UPDATE invoices SET status = 'paid', paid_on = date('now') WHERE number = ?",
                       (number,))
    if cur.rowcount == 0:
        raise SystemExit(f"No invoice {number}")
    conn.commit()


def overdue_invoices(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT i.*, c.name AS client FROM invoices i JOIN clients c ON c.id = i.client_id"
        " WHERE i.status = 'sent' AND i.due < date('now') ORDER BY i.due").fetchall()
