# FreelanceOS — a local automation system for a freelance MuleSoft practice

Runs on your own machine. Your data lives in one folder of Markdown files plus a
SQLite index (default `~/FreelanceOS`, or wherever `FOS_HOME` points), so you can open
it in Obsidian or VS Code, back it up, or put it in a private git repo.

| Part | What it automates |
|---|---|
| **Business OS** | One folder per client/project, a daily brief, slash commands for Claude Code |
| **Lead generation** | Imports job posts from RSS/Atom feeds and an `inbox/` folder, scores them for MuleSoft fit, drafts tailored proposals, reminds you to follow up |
| **Client delivery** | Scaffolds MuleSoft projects (delivery checklist, RAML skeleton), time tracking, weekly status reports, HTML invoices, overdue tracking |
| **Content engine** | Drafts LinkedIn posts from your real work, **held for your approval**; nothing is ever posted automatically |

Nothing is sent anywhere on your behalf: proposals, status reports, invoices and posts
are written as files for you to review and send yourself.

## Install

Needs Python 3.11+.

```bash
cd freelance-os
pip install -e '.[ai]'        # or: pip install -e .   (no AI, templates only)
fos init                      # creates ~/FreelanceOS
```

Then edit `~/FreelanceOS/config.toml`: your name, rates, invoice details, **portfolio
case studies** (proposals cite these, matched to each lead by tag), lead keywords and
feeds.

**AI drafting (optional).** With the `anthropic` package installed and credentials
available, proposals, status reports and posts are drafted by Claude (`claude-opus-5-5`);
otherwise you get structured templates. Sign in with `ant auth login`, or set
`ANTHROPIC_API_KEY`. Requests opt into the API's server-side refusal fallback. Turn AI
off with `[ai] enabled = false`. Only the text a command needs is sent: the lead, your
profile, your time notes.

## Daily use

```bash
fos daily                     # fetch leads + write briefs/YYYY-MM-DD.md
```

Schedule it so it runs by itself every morning (activate the virtual environment first,
so the script can find `fos`):

```bash
./scripts/install-schedule.sh 08:30              # every day at 08:30
./scripts/install-schedule.sh 08:30 --weekdays   # Monday to Friday only
./scripts/install-schedule.sh --remove           # stop it
```

On macOS this installs a launchd agent (`~/Library/LaunchAgents/com.freelanceos.daily.plist`):
if the Mac is asleep or switched off at that time, the run happens when it next wakes
or you log in (the agent checks hourly and at login, and runs at most once a day), and a
notification says the brief is ready. The log is `briefs/schedule.log`. On Linux it adds
a crontab line; on Windows it prints the Task Scheduler command. AI drafting in scheduled
runs uses your `ant auth login` sign-in (an `ANTHROPIC_API_KEY` exported in your shell is
not visible to launchd).

### Leads → proposals

```bash
# Copy a job post from LinkedIn/Upwork/email into a file and drop it in the inbox:
#   ~/FreelanceOS/inbox/acme-mule-role.md   (first line = title)   or a saved .eml
fos leads fetch
fos leads list                  # sorted by score (0-100)
fos leads show 3
fos propose 3                   # → proposals/…md, cites your matching case studies
fos leads mark 3 proposed       # after you send it; follow-up reminder in N days
fos leads mark 3 won            # or lost / archived
```

Feeds: add RSS/Atom URLs to `[leads] feeds` (job-board saved searches, freelance
platforms that offer feeds). Leads under `min_score` are archived automatically.

Company job boards on Greenhouse and Ashby are read through their public APIs: list
each company by the name in its board's address.

```toml
[leads]
greenhouse = ["acme"]   # boards.greenhouse.io/acme or job-boards.greenhouse.io/acme
ashby = ["acme"]        # jobs.ashbyhq.com/acme
```

LinkedIn offers no feed or API for job search. Save a post you like as a `.md`/`.txt`
file, or a LinkedIn job-alert email as `.eml`, into `inbox/`.

### Clients, projects, time, invoices

```bash
fos client add "Acme Energy" --email ap@acme.example --rate 95 --currency EUR
fos project new acme-energy "Meter Data APIs" --kind api-led --due 2027-02-28
#   → projects/acme-energy-meter-data-apis/{README.md, checklist.md, api-spec/*.raml, status/, notes/}
#   kinds: api-led, migration, support, audit
fos log acme-energy-meter-data-apis 6.5 "DataWeave mapping for meter reads"
fos status acme-energy-meter-data-apis     # weekly client status report
fos invoice create acme-energy             # all unbilled time → invoices/INV-2026-0001.html
fos invoice paid INV-2026-0001
```

Tick checklist items (`- [x]`) in `checklist.md`; progress shows in the brief and in
status reports. Invoices are self-contained HTML: open, print to PDF, send.

### Content (approval required)

```bash
fos content draft --topic "Idempotent retries with Object Store"
fos content draft --from-work            # mines the last 14 days of time-log notes
# edit content/drafts/0001-….md if you like, then decide:
fos content approve 1                    # → content/approved/
fos content reject 1
fos content published 1                  # after YOU post it; only approved posts allowed
```

Client names are kept out of AI-drafted posts (`[content] anonymise_clients = true`).

## With Claude Code

Open the `freelance-os` folder in Claude Code and use the bundled commands:
`/brief`, `/leads`, `/propose <id>`, `/weekly`, `/post <topic>`. `CLAUDE.md` tells
Claude how the system works and what it must not do (send, post or publish anything
without you).

## Workspace layout

```
~/FreelanceOS/
  config.toml   fos.db
  inbox/        drop job posts here (.md .txt .eml) → inbox/processed/
  proposals/    briefs/    reports/
  projects/<client>-<project>/   README.md checklist.md api-spec/ status/ notes/
  invoices/     INV-YYYY-NNNN.html
  content/      drafts/ approved/ rejected/ published/
```

## Tests

```bash
python -m unittest discover -s tests
```
