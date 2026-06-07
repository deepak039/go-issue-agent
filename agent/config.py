"""Configuration loading.

Merges values from ``config.yaml`` with environment variables (loaded from a
``.env`` file if present) into a single ``Config`` object that the rest of the
system reads from.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from dotenv import load_dotenv

DEFAULT_ALLOWED_REPOS = [
    "gin-gonic/gin",
    "spf13/cobra",
    "go-playground/validator",
    "golangci/golangci-lint",
]


@dataclass
class Config:
    # LLM
    model: str = "claude-sonnet-4-5"
    max_tokens: int = 8192
    # Agent loop
    max_turns: int = 40
    # Filesystem
    work_dir: str = ".work"          # where repos are cloned
    output_dir: str = "out"          # where patch + summary are written
    # Validation
    run_lint: bool = True            # run golangci-lint if available
    command_timeout: int = 600       # seconds per go command
    # Repo allow-list (assignment-approved projects)
    allowed_repos: list[str] = field(default_factory=lambda: list(DEFAULT_ALLOWED_REPOS))
    # Secrets (from env, never config.yaml)
    anthropic_api_key: str = ""
    github_token: str = ""

    def ensure_dirs(self) -> None:
        Path(self.work_dir).mkdir(parents=True, exist_ok=True)
        Path(self.output_dir).mkdir(parents=True, exist_ok=True)

    def is_allowed(self, repo_slug: str) -> bool:
        # Empty allow-list means "anything goes".
        return not self.allowed_repos or repo_slug in self.allowed_repos


def load_config(path: str = "config.yaml") -> Config:
    """Load configuration, applying file values on top of defaults and secrets
    from the environment."""
    load_dotenv()  # populate os.environ from a local .env if present

    data: dict = {}
    cfg_path = Path(path)
    if cfg_path.exists():
        with cfg_path.open("r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}

    cfg = Config()
    for key, value in data.items():
        if hasattr(cfg, key) and value is not None:
            setattr(cfg, key, value)

    # Secrets only ever come from the environment.
    cfg.anthropic_api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    cfg.github_token = os.environ.get("GITHUB_TOKEN", "")

    return cfg
