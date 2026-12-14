"""Optional Claude drafting. Every caller has a template fallback, so the system works offline."""

from __future__ import annotations

import sys

SYSTEM = (
    "You write for an independent MuleSoft integration consultant. Write in plain, "
    "specific English. Never invent clients, metrics, certifications or past projects: "
    "use only facts given in the prompt, and leave a [bracketed placeholder] where a "
    "fact is missing. Return only the requested text, in Markdown, with no preamble."
)


def draft(cfg: dict, prompt: str) -> str | None:
    """Return Claude's draft, or None when AI is disabled or unavailable."""
    ai = cfg.get("ai", {})
    if not ai.get("enabled", True):
        return None
    try:
        import anthropic
    except ImportError:
        return None
    try:
        client = anthropic.Anthropic()
        response = client.beta.messages.create(
            model=ai.get("model", "claude-opus-5-5"),
            max_tokens=16000,
            output_config={"effort": ai.get("effort", "medium")},
            # On a policy decline, the API retries on a fallback model in the same call.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            system=SYSTEM,
            messages=[{"role": "user", "content": prompt}],
        )
    except anthropic.AuthenticationError:
        print("[fos] No Anthropic credentials (run `ant auth login` or set "
              "ANTHROPIC_API_KEY); using templates.", file=sys.stderr)
        return None
    except anthropic.RateLimitError:
        print("[fos] Anthropic rate limit hit; using templates.", file=sys.stderr)
        return None
    except anthropic.APIStatusError as e:
        print(f"[fos] Anthropic API error {e.status_code}; using templates.", file=sys.stderr)
        return None
    except anthropic.APIConnectionError:
        print("[fos] Could not reach the Anthropic API; using templates.", file=sys.stderr)
        return None

    if response.stop_reason == "refusal":
        return None
    text = "".join(b.text for b in response.content if b.type == "text").strip()
    return text or None
