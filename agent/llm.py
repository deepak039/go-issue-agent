"""Thin wrapper around the Anthropic Messages API.

Kept deliberately small: it only knows how to send a request and normalise the
response into plain dicts. The agent *workflow* lives in orchestrator.py.
"""

from __future__ import annotations

import anthropic


class LLM:
    def __init__(self, api_key: str, model: str, max_tokens: int = 8192):
        # if not api_key:
        #     raise RuntimeError("ANTHROPIC_API_KEY is not set (put it in your .env).")
        self.client = anthropic.Anthropic(api_key="sk-anything",
                                  base_url="http://localhost:4000")
        self.model = model
        self.max_tokens = max_tokens

    def create(self, system: str, messages: list[dict], tools: list[dict] | None = None):
        kwargs = dict(
            model=self.model,
            max_tokens=self.max_tokens,
            system=system,
            messages=messages,
        )
        if tools:
            kwargs["tools"] = tools
        return self.client.messages.create(**kwargs)


def blocks_to_dicts(content) -> list[dict]:
    """Convert SDK response content blocks into JSON-serialisable dicts so they
    can be appended back into the message history."""
    out: list[dict] = []
    for block in content:
        if block.type == "text":
            out.append({"type": "text", "text": block.text})
        elif block.type == "tool_use":
            out.append({
                "type": "tool_use",
                "id": block.id,
                "name": block.name,
                "input": block.input,
            })
    return out


def extract_text(content) -> str:
    return "\n".join(b.text for b in content if b.type == "text").strip()
