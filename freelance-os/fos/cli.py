"""`fos` command line."""

from __future__ import annotations

import argparse
import sys

from fos import brief, content, delivery, leads
from fos.config import Workspace, workspace_root
from fos.db import connect
from fos.util import table


def _open(ws: Workspace):
    if not ws.exists():
        raise SystemExit(f"No workspace at {ws.root}. Run `fos init` first "
                         "(or set FOS_HOME to point at an existing one).")
    return connect(ws.db_path), ws.config()


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="fos", description="FreelanceOS for a MuleSoft practice")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="create the workspace (default ~/FreelanceOS, or $FOS_HOME)")
    sub.add_parser("daily", help="fetch leads, then write today's brief")
    sub.add_parser("brief", help="write today's brief")

    lp = sub.add_parser("leads", help="lead pipeline").add_subparsers(dest="sub", required=True)
    lp.add_parser("fetch", help="import from feeds and inbox/")
    ll = lp.add_parser("list", help="list leads")
    ll.add_argument("--status", default="new")
    ll.add_argument("--all", action="store_true")
    ls = lp.add_parser("show")
    ls.add_argument("id", type=int)
    lm = lp.add_parser("mark", help="set status after you act")
    lm.add_argument("id", type=int)
    lm.add_argument("status", choices=["proposed", "followed_up", "won", "lost", "archived", "new"])

    pp = sub.add_parser("propose", help="draft a proposal for a lead")
    pp.add_argument("id", type=int)

    cp = sub.add_parser("client", help="clients").add_subparsers(dest="sub", required=True)
    ca = cp.add_parser("add")
    ca.add_argument("name")
    ca.add_argument("--email")
    ca.add_argument("--rate", type=float, help="hourly rate (default from config)")
    ca.add_argument("--currency")
    cp.add_parser("list")

    prj = sub.add_parser("project", help="projects").add_subparsers(dest="sub", required=True)
    pn = prj.add_parser("new", help="scaffold a project folder with a delivery checklist")
    pn.add_argument("client")
    pn.add_argument("name")
    pn.add_argument("--kind", choices=list(delivery.PROJECT_KINDS), default="api-led")
    pn.add_argument("--due", help="YYYY-MM-DD")
    prj.add_parser("list")
    pdn = prj.add_parser("close")
    pdn.add_argument("slug")

    tp = sub.add_parser("log", help="log time: fos log <project> <hours> \"what you did\"")
    tp.add_argument("project")
    tp.add_argument("hours", type=float)
    tp.add_argument("note")
    tp.add_argument("--day", help="YYYY-MM-DD (default today)")

    sp = sub.add_parser("status", help="weekly status report for a project")
    sp.add_argument("project")
    sp.add_argument("--days", type=int, default=7)

    ip = sub.add_parser("invoice", help="invoices").add_subparsers(dest="sub", required=True)
    ic = ip.add_parser("create", help="invoice all unbilled time for a client")
    ic.add_argument("client")
    ic.add_argument("--until", help="include time up to YYYY-MM-DD (default today)")
    ip.add_parser("list")
    ipd = ip.add_parser("paid")
    ipd.add_argument("number")

    cn = sub.add_parser("content", help="posts, with an approval gate").add_subparsers(dest="sub", required=True)
    cd = cn.add_parser("draft")
    cd.add_argument("--topic")
    cd.add_argument("--from-work", action="store_true", help="draw on the last 14 days of time notes")
    cl = cn.add_parser("list")
    cl.add_argument("--status")
    for name in ("approve", "reject", "published", "show"):
        c = cn.add_parser(name)
        c.add_argument("id", type=int)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    ws = Workspace(workspace_root())
    if args.cmd == "init":
        return _init(ws)
    conn, cfg = _open(ws)
    try:
        return _dispatch(args, ws, conn, cfg)
    finally:
        conn.close()


def _init(ws: Workspace) -> int:
    created = ws.init()
    connect(ws.db_path).close()
    print(f"Workspace: {ws.root}")
    print("Created: " + (", ".join(created) if created else "nothing (already set up)"))
    print(f"Next: edit {ws.config_path} (profile, rates, portfolio, feeds).")
    return 0


def _dispatch(args, ws: Workspace, conn, cfg: dict) -> int:

    if args.cmd in ("daily", "brief"):
        if args.cmd == "daily":
            r = leads.fetch(ws, conn, cfg)
            print(f"Leads: {r['added']} new, {r['archived']} below threshold, {r['duplicates']} seen before")
            for e in r["errors"]:
                print(f"  feed error: {e}", file=sys.stderr)
        print(f"Brief: {brief.build(ws, conn, cfg)}")

    elif args.cmd == "leads":
        if args.sub == "fetch":
            r = leads.fetch(ws, conn, cfg)
            print(f"{r['added']} new, {r['archived']} below threshold, {r['duplicates']} seen before")
            for e in r["errors"]:
                print(f"  feed error: {e}", file=sys.stderr)
        elif args.sub == "list":
            q, params = "SELECT * FROM leads", ()
            if not args.all:
                q, params = q + " WHERE status = ?", (args.status,)
            rows = conn.execute(q + " ORDER BY score DESC, id DESC", params).fetchall()
            print(table([[r["id"], r["score"], r["status"], r["title"][:70]] for r in rows],
                        ["id", "score", "status", "title"]))
        elif args.sub == "show":
            r = conn.execute("SELECT * FROM leads WHERE id = ?", (args.id,)).fetchone()
            if r is None:
                raise SystemExit(f"No lead {args.id}")
            print(f"#{r['id']} [{r['score']}] {r['title']}\n{r['url'] or ''}\n"
                  f"status: {r['status']} · matched: {r['matched']}\n\n{r['description']}")
        elif args.sub == "mark":
            leads.mark(conn, args.id, args.status)
            print(f"Lead {args.id} -> {args.status}")

    elif args.cmd == "propose":
        print(f"Proposal draft: {leads.propose(ws, conn, cfg, args.id)}")
        print(f"Review and send it yourself, then: fos leads mark {args.id} proposed")

    elif args.cmd == "client":
        if args.sub == "add":
            print(f"Client: {delivery.add_client(conn, cfg, args.name, args.email, args.rate, args.currency)}")
        else:
            rows = conn.execute("SELECT * FROM clients ORDER BY name").fetchall()
            print(table([[r["slug"], r["name"], f"{r['currency']} {r['rate']:g}/h", r["email"] or ""]
                         for r in rows], ["slug", "name", "rate", "email"]))

    elif args.cmd == "project":
        if args.sub == "new":
            print(f"Project folder: {delivery.new_project(ws, conn, args.client, args.name, args.kind, args.due)}")
        elif args.sub == "close":
            conn.execute("UPDATE projects SET status = 'done' WHERE slug = ?", (args.slug,))
            conn.commit()
            print(f"Closed {args.slug}")
        else:
            rows = conn.execute("SELECT p.*, c.name AS client FROM projects p JOIN clients c"
                                " ON c.id = p.client_id ORDER BY p.status, p.due").fetchall()
            print(table([[r["slug"], r["client"], r["kind"], r["status"], r["due"] or ""] for r in rows],
                        ["slug", "client", "kind", "status", "due"]))

    elif args.cmd == "log":
        delivery.log_time(conn, args.project, args.hours, args.note, args.day)
        print(f"Logged {args.hours:g}h on {args.project}")

    elif args.cmd == "status":
        print(f"Status report: {delivery.status_report(ws, conn, cfg, args.project, args.days)}")

    elif args.cmd == "invoice":
        if args.sub == "create":
            print(f"Invoice: {delivery.create_invoice(ws, conn, cfg, args.client, args.until)}")
            print("Open it in a browser, print to PDF, and send it yourself.")
        elif args.sub == "paid":
            delivery.mark_paid(conn, args.number)
            print(f"{args.number} marked paid")
        else:
            rows = conn.execute("SELECT i.*, c.name AS client FROM invoices i JOIN clients c"
                                " ON c.id = i.client_id ORDER BY i.issued DESC").fetchall()
            print(table([[r["number"], r["client"], f"{r['currency']} {r['total']:,.2f}", r["due"],
                          r["status"]] for r in rows], ["number", "client", "total", "due", "status"]))

    elif args.cmd == "content":
        if args.sub == "draft":
            path = content.draft(ws, conn, cfg, args.topic, args.from_work)
            print(f"Draft (pending approval): {path}")
            print("Edit the file if you like, then: fos content approve <id>")
        elif args.sub == "list":
            q, params = "SELECT * FROM posts", ()
            if args.status:
                q, params = q + " WHERE status = ?", (args.status,)
            rows = conn.execute(q + " ORDER BY id DESC", params).fetchall()
            print(table([[r["id"], r["status"], r["topic"][:60]] for r in rows], ["id", "status", "topic"]))
        elif args.sub == "show":
            r = conn.execute("SELECT * FROM posts WHERE id = ?", (args.id,)).fetchone()
            if r is None:
                raise SystemExit(f"No post {args.id}")
            print(f"#{r['id']} [{r['status']}] {r['topic']}\n\n{r['body']}")
        elif args.sub == "approve":
            print(f"Approved: {content.approve(ws, conn, args.id)}")
            print("Copy it to LinkedIn yourself, then: fos content published", args.id)
        elif args.sub == "reject":
            print(f"Rejected: {content.reject(ws, conn, args.id)}")
        elif args.sub == "published":
            print(f"Marked published: {content.mark_published(ws, conn, args.id)}")
    return 0
