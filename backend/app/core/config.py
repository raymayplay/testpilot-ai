"""Application configuration.

All settings are read from environment variables prefixed with ``TESTPILOT_``
(or from a local ``.env`` file). Nothing secret is ever hard-coded here; later
milestones that need credentials must add them as ``SecretStr`` fields.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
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

    @model_validator(mode="after")
    def _check_thresholds(self) -> Settings:
        if self.complexity_high_threshold <= self.complexity_medium_threshold:
            msg = "complexity_high_threshold must be greater than complexity_medium_threshold"
            raise ValueError(msg)
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings instance (cached)."""
    return Settings()
