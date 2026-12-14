"""Content engine with a human approval gate.

Drafts land in content/drafts with status `pending`. Only `fos content approve` moves one
to content/approved, and only approved posts can be marked published. FreelanceOS never
posts anything to a social network: you copy an approved post and publish it yourself.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from pathlib import Path

from fos import ai
from fos.config import Workspace
from fos.util import read_md_body, slugify, write_md

FOLDERS = {"pending": "drafts", "approved": "approved", "rejected": "rejected",
           "published": "published"}


def _recent_work(conn: sqlite3.Connection, days: int = 14) -> list[str]:
    since = (date.today() - timedelta(days=days)).isoformat()
    rows = conn.execute(
        "SELECT p.kind, t.note FROM time_entries t JOIN projects p ON p.id = t.project_id"
        " WHERE t.day >= ? AND t.note IS NOT NULL AND t.note != '' ORDER BY t.day DESC LIMIT 30",
        (since,)).fetchall()
    return [f"({r['kind']}) {r['note']}" for r in rows]


def draft(ws: Workspace, conn: sqlite3.Connection, cfg: dict, topic: str | None,
          from_work: bool) -> Path:
    cc = cfg.get("content", {})
    p = cfg["profile"]
    work = _recent_work(conn) if from_work else []
    if not topic and not work:
        raise SystemExit("Give a --topic, or log some time first and use --from-work")
    topic = topic or "A lesson from this fortnight's integration work"
    confidentiality = ("Do not name any client, company, system owner or person; describe "
                       "them generically (e.g. 'a utility client')."
                       if cc.get("anonymise_clients", True) else "")
    prompt = f"""Draft one LinkedIn post (120-220 words) for {p['name']}, {p['title']}.
Topic: {topic}
Voice: {cc.get('voice', 'practical, specific')}
{confidentiality}
Recent work notes to draw on (may be empty):
{chr(10).join('- ' + w for w in work) or '- none'}

One concrete, technically accurate MuleSoft lesson (e.g. DataWeave, API-led design,
error handling, CloudHub 2.0, MUnit, CI/CD). Short paragraphs, no emoji walls, at most
3 hashtags at the end, end with a question to the reader."""
    body = ai.draft(cfg, prompt) or f"""[Template draft — edit before approving]

{topic}

[The situation: what problem came up in an integration, described generically.]

[What I did: the MuleSoft technique, e.g. a DataWeave pattern, an error-handling
strategy, an API-led layering decision. Be specific.]

[The lesson others can reuse, in one sentence.]

What's your approach to this?

#MuleSoft #Integration #APIled
"""
    cur = conn.execute("INSERT INTO posts (topic, body) VALUES (?, ?)", (topic, body))
    post_id = cur.lastrowid
    path = ws.path("content", "drafts", f"{post_id:04d}-{slugify(topic)[:50]}.md")
    write_md(path, {"id": post_id, "topic": topic, "status": "pending"}, body)
    conn.execute("UPDATE posts SET path = ? WHERE id = ?", (str(path), post_id))
    conn.commit()
    return path


def _move(ws: Workspace, conn: sqlite3.Connection, post_id: int, allowed_from: set[str],
          to: str) -> Path:
    post = conn.execute("SELECT * FROM posts WHERE id = ?", (post_id,)).fetchone()
    if post is None:
        raise SystemExit(f"No post {post_id}")
    if post["status"] not in allowed_from:
        raise SystemExit(f"Post {post_id} is '{post['status']}'; it must be "
                         f"{' or '.join(sorted(allowed_from))} to become '{to}'.")
    old = Path(post["path"])
    # Keep any edits made to the Markdown file while it was a draft.
    body = read_md_body(old) if old.exists() else post["body"]
    new = ws.path("content", FOLDERS[to], old.name)
    write_md(new, {"id": post_id, "topic": post["topic"], "status": to}, body)
    if old.exists() and old != new:
        old.unlink()
    stamp = "published_at" if to == "published" else "decided_at"
    conn.execute(f"UPDATE posts SET status = ?, body = ?, path = ?, {stamp} = datetime('now')"
                 " WHERE id = ?", (to, body, str(new), post_id))
    conn.commit()
    return new


def approve(ws, conn, post_id: int) -> Path:
    return _move(ws, conn, post_id, {"pending"}, "approved")


def reject(ws, conn, post_id: int) -> Path:
    return _move(ws, conn, post_id, {"pending", "approved"}, "rejected")


def mark_published(ws, conn, post_id: int) -> Path:
    return _move(ws, conn, post_id, {"approved"}, "published")


def pending(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM posts WHERE status = 'pending' ORDER BY id").fetchall()
