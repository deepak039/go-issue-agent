"""The agent loop and PR-summary generation.

The loop is a standard tool-use cycle: send the conversation + tool specs, run
any tool calls the model makes, append the results, repeat — bounded by
``max_turns`` and stopped early when the model calls ``finish``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from . import prompts
from .llm import LLM, blocks_to_dicts, extract_text
from .tools import TOOL_SPECS, Toolbox


@dataclass
class RunResult:
    finished: bool
    finish_summary: str
    turns: int
    transcript: list[str] = field(default_factory=list)


def run_agent(llm: LLM, toolbox: Toolbox, issue_text: str, repo_map: str,
              max_turns: int, log=print) -> RunResult:
    system = prompts.build_system_prompt()
    user_msg = prompts.build_initial_user_message(issue_text, repo_map)
    messages: list[dict] = [{"role": "user", "content": user_msg}]
    transcript: list[str] = []

    turns = 0
    while turns < max_turns:
        turns += 1
        resp = llm.create(system=system, messages=messages, tools=TOOL_SPECS)

        thought = extract_text(resp.content)
        if thought:
            log(f"\n[turn {turns}] {thought}")
            transcript.append(f"[turn {turns}] {thought}")

        messages.append({"role": "assistant", "content": blocks_to_dicts(resp.content)})

        tool_uses = [b for b in resp.content if b.type == "tool_use"]
        if not tool_uses:
            # Model stopped without calling a tool — treat as done.
            log(f"[turn {turns}] (model ended turn without a tool call)")
            break

        results = []
        for tu in tool_uses:
            arg_preview = json.dumps(tu.input)[:160]
            log(f"  -> {tu.name}({arg_preview})")
            output = toolbox.dispatch(tu.name, tu.input)
            transcript.append(f"  -> {tu.name}({arg_preview})\n{output[:500]}")
            results.append({
                "type": "tool_result",
                "tool_use_id": tu.id,
                "content": output,
            })

        messages.append({"role": "user", "content": results})

        if toolbox.finished:
            log(f"\n[done] {toolbox.finish_summary}")
            break

    return RunResult(
        finished=toolbox.finished,
        finish_summary=toolbox.finish_summary,
        turns=turns,
        transcript=transcript,
    )


def summarize_pr(llm: LLM, issue_number: int, issue_title: str, diff: str,
                 agent_summary: str) -> dict:
    """Ask the model for a PR title + body as JSON, grounded in the diff."""
    if not diff.strip():
        return {
            "title": f"No change produced for issue #{issue_number}",
            "body": ("The agent did not produce any code changes for this issue.\n\n"
                     f"Agent notes:\n{agent_summary or '(none)'}"),
        }

    # Cap the diff so it fits comfortably in context.
    diff_for_prompt = diff if len(diff) < 24000 else diff[:24000] + "\n... (diff truncated)"
    user = (
        f"Issue #{issue_number}: {issue_title}\n\n"
        f"Agent's own summary of what it did:\n{agent_summary}\n\n"
        f"Final diff:\n```diff\n{diff_for_prompt}\n```"
    )
    resp = llm.create(system=prompts.PR_SUMMARY_SYSTEM, messages=[{"role": "user", "content": user}])
    text = extract_text(resp.content).strip()
    # Be forgiving if the model wraps JSON in fences.
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{"): text.rfind("}") + 1]
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {"title": f"fix: resolve issue #{issue_number}", "body": text}
