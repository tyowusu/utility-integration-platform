# FreelanceOS — instructions for Claude

This folder is the code of FreelanceOS, a local CLI (`fos`) that runs a freelance
MuleSoft practice. The user's data lives in the workspace at `$FOS_HOME`
(default `~/FreelanceOS`); read files there to answer questions about leads,
projects, invoices and posts.

## Hard rules

- Never send, post or publish anything: no emails to clients, no social posts, no
  job applications. Write drafts as files and tell the user where they are.
- Content needs the user's approval. Never run `fos content approve` or
  `fos content published` unless the user says so for that specific post.
- Never run `fos leads mark … proposed`, `fos invoice create` or `fos invoice paid`
  unless the user asks; they record real-world actions.
- Do not invent clients, metrics, certifications or case studies. Use
  `config.toml` (`[profile]`, `[[portfolio]]`) and the workspace files only;
  leave `[placeholders]` for anything missing.
- In posts, keep client names out unless the user says otherwise.

## Useful commands

`fos daily`, `fos brief`, `fos leads list|show|fetch`, `fos propose <id>`,
`fos project list`, `fos status <project>`, `fos content draft|list|show`.
Run `fos <cmd> -h` for options.

## Code

Python 3.11+, stdlib only; `anthropic` is optional (`fos/ai.py`, template
fallback when absent). Tests: `python -m unittest discover -s tests`.
