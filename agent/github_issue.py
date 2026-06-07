"""Fetch a GitHub issue (title, body, labels, comments) via the REST API.

No SDK dependency — just ``requests``. A ``GITHUB_TOKEN`` is optional but
recommended to avoid the low unauthenticated rate limit.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import requests

API = "https://api.github.com"

# Accept any of:
#   https://github.com/owner/repo/issues/123
#   owner/repo#123
#   github.com/owner/repo/issues/123
_URL_RE = re.compile(r"github\.com/(?P<owner>[^/]+)/(?P<repo>[^/]+)/issues/(?P<num>\d+)")
_SLUG_RE = re.compile(r"^(?P<owner>[^/]+)/(?P<repo>[^/#]+)#(?P<num>\d+)$")


@dataclass
class Issue:
    owner: str
    repo: str
    number: int
    title: str
    body: str
    labels: list[str]
    url: str
    comments: list[str]

    @property
    def slug(self) -> str:
        return f"{self.owner}/{self.repo}"

    def as_prompt(self) -> str:
        """Render the issue as a text block for the model."""
        parts = [
            f"# Issue #{self.number}: {self.title}",
            f"Repository: {self.slug}",
            f"URL: {self.url}",
            f"Labels: {', '.join(self.labels) if self.labels else '(none)'}",
            "",
            "## Description",
            self.body.strip() or "(no description)",
        ]
        if self.comments:
            parts.append("\n## Discussion (comments)")
            for i, c in enumerate(self.comments, 1):
                parts.append(f"\n--- comment {i} ---\n{c.strip()}")
        return "\n".join(parts)


def parse_issue_ref(ref: str) -> tuple[str, str, int]:
    """Parse a flexible issue reference into (owner, repo, number)."""
    ref = ref.strip()
    m = _URL_RE.search(ref)
    if m:
        return m["owner"], m["repo"], int(m["num"])
    m = _SLUG_RE.match(ref)
    if m:
        return m["owner"], m["repo"], int(m["num"])
    raise ValueError(
        f"Could not parse issue reference: {ref!r}. "
        "Expected a GitHub issue URL or 'owner/repo#number'."
    )


def _headers(token: str) -> dict:
    h = {"Accept": "application/vnd.github+json", "User-Agent": "go-issue-agent"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def fetch_issue(ref: str, token: str = "", max_comments: int = 20) -> Issue:
    owner, repo, number = parse_issue_ref(ref)
    headers = _headers(token)

    r = requests.get(f"{API}/repos/{owner}/{repo}/issues/{number}", headers=headers, timeout=30)
    r.raise_for_status()
    data = r.json()

    comments: list[str] = []
    if data.get("comments", 0):
        rc = requests.get(data["comments_url"], headers=headers, timeout=30,
                          params={"per_page": max_comments})
        if rc.ok:
            comments = [c.get("body", "") for c in rc.json()][:max_comments]

    return Issue(
        owner=owner,
        repo=repo,
        number=number,
        title=data.get("title", ""),
        body=data.get("body") or "",
        labels=[lbl["name"] for lbl in data.get("labels", [])],
        url=data.get("html_url", f"https://github.com/{owner}/{repo}/issues/{number}"),
        comments=comments,
    )
