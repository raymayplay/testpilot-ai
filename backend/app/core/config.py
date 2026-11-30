"""Application configuration.

All settings are read from environment variables prefixed with ``TESTPILOT_``
(or from a local ``.env`` file). Nothing secret is ever hard-coded here; later
milestones that need credentials must add them as ``SecretStr`` fields.
"""

from __future__ import annotations

import ipaddress
from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_RUFF_SELECT: tuple[str, ...] = (
    "E7",  # statement-level errors (e.g. comparison to None)
    "E9",  # syntax / IO errors
    "E711",
    "E712",
    "E721",
    "E722",
    "F",  # pyflakes: undefined names, unused imports/variables, ...
    "B",  # flake8-bugbear: likely bugs and design problems
    "S",  # flake8-bandit: security smells
    "PLE",  # pylint errors
    "PLW",  # pylint warnings
    "PLR0124",  # comparison with itself
    "W605",  # invalid escape sequence
)
# Complexity/size checks (C90, PLR09xx) are intentionally *not* delegated to
# Ruff or Pylint: TestPilot computes them natively with one consistent
# definition so that thresholds and metrics always agree.

DEFAULT_RUFF_IGNORE: tuple[str, ...] = (
    "S101",  # `assert` is legitimate in tests and internal invariants
)

DEFAULT_PYLINT_DISABLE: tuple[str, ...] = (
    "missing-module-docstring",
    "missing-class-docstring",
    "missing-function-docstring",
    "too-few-public-methods",
    "import-error",  # uploaded snippets rarely have their dependencies installed
    "line-too-long",
    # Owned by TestPilot's native complexity analyser (see note above).
    "too-many-arguments",
    "too-many-positional-arguments",
    "too-many-branches",
    "too-many-statements",
    "too-many-nested-blocks",
)


class Settings(BaseSettings):
    """Typed, validated application settings."""

    model_config = SettingsConfigDict(
        env_prefix="TESTPILOT_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,  # immutable and hashable (used as a cache key)
    )

    app_name: str = "TestPilot AI"
    environment: Literal["development", "test", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    api_prefix: str = "/api/v1"

    # --- Input limits ------------------------------------------------------ #
    max_source_bytes: int = Field(default=512_000, gt=0, le=10_000_000)

    # --- External analysers ------------------------------------------------ #
    enable_ruff: bool = True
    enable_pylint: bool = True
    tool_timeout_seconds: float = Field(default=30.0, gt=0, le=600)
    ruff_select: tuple[str, ...] = DEFAULT_RUFF_SELECT
    ruff_ignore: tuple[str, ...] = DEFAULT_RUFF_IGNORE
    pylint_disable: tuple[str, ...] = DEFAULT_PYLINT_DISABLE

    # --- Complexity thresholds -------------------------------------------- #
    complexity_medium_threshold: int = Field(default=10, ge=1)
    complexity_high_threshold: int = Field(default=20, ge=1)
    max_function_args: int = Field(default=6, ge=1)
    max_nesting_depth: int = Field(default=4, ge=1)
    max_function_statements: int = Field(default=50, ge=1)

    # --- Local LLM (Ollama) ---------------------------------------------- #
    llm_provider: Literal["ollama", "disabled"] = "ollama"
    ollama_base_url: str = "http://localhost:11434"
    llm_model: str = Field(default="qwen2.5-coder:7b", min_length=1, max_length=200)
    llm_timeout_seconds: float = Field(default=120.0, gt=0, le=1800)
    llm_temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    llm_context_tokens: int = Field(default=8192, ge=2048, le=262_144)
    allow_remote_llm: bool = Field(
        default=False,
        description="Permit a non-local Ollama host. Off by default so source never leaves "
        "the machine or private network.",
    )

    # --- Review agent ------------------------------------------------------ #
    agent_max_steps: int = Field(default=8, ge=1, le=30)
    agent_max_repairs: int = Field(default=2, ge=0, le=5)
    agent_timeout_seconds: float = Field(default=600.0, gt=0, le=3600)
    agent_observation_chars: int = Field(default=6000, ge=500, le=50_000)
    agent_inline_source_lines: int = Field(default=300, ge=0, le=5000)

    @field_validator("ollama_base_url")
    @classmethod
    def _check_ollama_url(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            msg = "ollama_base_url must be an http(s) URL with a host"
            raise ValueError(msg)
        return value.rstrip("/")

    @model_validator(mode="after")
    def _check_llm_is_local(self) -> Settings:
        host = urlsplit(self.ollama_base_url).hostname or ""
        if self.llm_provider == "ollama" and not self.allow_remote_llm and not is_local_host(host):
            msg = (
                f"ollama_base_url host '{host}' is not local or private; set "
                "TESTPILOT_ALLOW_REMOTE_LLM=true to send source code to a remote host"
            )
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _check_thresholds(self) -> Settings:
        if self.complexity_high_threshold <= self.complexity_medium_threshold:
            msg = "complexity_high_threshold must be greater than complexity_medium_threshold"
            raise ValueError(msg)
        return self


_LOCAL_HOSTNAMES = frozenset({"localhost", "host.docker.internal", "ollama"})


def is_local_host(host: str) -> bool:
    """Loopback, private-network, link-local or a known local/compose hostname."""
    if host.lower() in _LOCAL_HOSTNAMES or host.lower().endswith(".localhost"):
        return True
    try:
        address = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return False
    return address.is_loopback or address.is_private or address.is_link_local


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings instance (cached)."""
    return Settings()
