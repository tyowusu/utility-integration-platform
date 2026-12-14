"""Daily brief: one Markdown page with what needs your attention today."""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

from fos import content, delivery, leads
from fos.config import Workspace
from fos.util import write_md


def build(ws: Workspace, conn: sqlite3.Connection, cfg: dict) -> Path:
    today = date.today()
    out = [f"# Daily brief — {today:%A %d %B %Y}", ""]

    new_leads = conn.execute(
        "SELECT * FROM leads WHERE status = 'new' ORDER BY score DESC, id DESC LIMIT 10").fetchall()
    out.append(f"## Leads to review ({len(new_leads)})")
    out += [f"- **[{l['score']}]** #{l['id']} {l['title']}"
            + (f" — {l['url']}" if l["url"] else "")
            + (" · proposal drafted" if l["proposal_path"] else f" · `fos propose {l['id']}`")
            for l in new_leads] or ["- Nothing new. Drop job posts into `inbox/` or add feeds."]
    out.append("")

    due = leads.followups_due(conn, cfg)
    out.append(f"## Follow-ups due ({len(due)})")
    out += [f"- #{l['id']} {l['title']} (proposed {l['proposed_at']})" for l in due] or ["- None."]
    out.append("")

    projects = conn.execute(
        "SELECT p.*, c.name AS client FROM projects p JOIN clients c ON c.id = p.client_id"
        " WHERE p.status = 'active' ORDER BY p.due IS NULL, p.due").fetchall()
    out.append(f"## Active projects ({len(projects)})")
    for p in projects:
        done, total, todo = delivery.checklist_progress(ws, p["slug"])
        hours = conn.execute(
            "SELECT COALESCE(SUM(hours),0) FROM time_entries WHERE project_id = ?"
            " AND day >= date('now','-7 days')", (p["id"],)).fetchone()[0]
        flag = ""
        if p["due"]:
            days_left = (date.fromisoformat(p["due"]) - today).days
            flag = f" · **due in {days_left}d**" if days_left <= 7 else f" · due {p['due']}"
        nxt = f" · next: {todo[0]}" if todo else ""
        out.append(f"- **{p['name']}** ({p['client']}) — {done}/{total} done · {hours:g}h this week{flag}{nxt}")
    if not projects:
        out.append("- None.")
    out.append("")

    unbilled = conn.execute(
        "SELECT c.slug, c.name, SUM(t.hours) AS h, c.rate, c.currency FROM time_entries t"
        " JOIN projects p ON p.id = t.project_id JOIN clients c ON c.id = p.client_id"
        " WHERE t.invoice_id IS NULL GROUP BY c.id").fetchall()
    overdue = delivery.overdue_invoices(conn)
    out.append("## Money")
    out += [f"- Unbilled: {u['name']} — {u['h']:g}h ≈ {u['currency']} {u['h'] * u['rate']:,.0f}"
            f" · `fos invoice create {u['slug']}`" for u in unbilled]
    out += [f"- **Overdue:** {i['number']} {i['client']} {i['currency']} {i['total']:,.2f}"
            f" (due {i['due']})" for i in overdue]
    if not unbilled and not overdue:
        out.append("- All billed, nothing overdue.")
    out.append("")

    posts = content.pending(conn)
    out.append(f"## Content awaiting your approval ({len(posts)})")
    out += [f"- #{p['id']} {p['topic']} — `fos content approve {p['id']}`" for p in posts] or ["- None."]

    path = ws.path("briefs", f"{today:%Y-%m-%d}.md")
    write_md(path, {"date": today.isoformat()}, "\n".join(out))
    return path
