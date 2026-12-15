import hashlib
import json
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from evalcrest.graph.state import Suite


class SuiteError(Exception):
    """Raised when a suite couldn't be loaded: missing, malformed, or invalid."""


def load_suite(path: Path) -> Suite:
    """Load and validate one suite file. Every failure raises SuiteError."""

    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        raise SuiteError(f"{path}: cannot read file ({e.strerror})") from e

    try:
        data: Any = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise SuiteError(f"{path}: invalid YAML ({e})") from e

    if not isinstance(data, dict):
        raise SuiteError(f"{path}: expected a YAML mapping at the top level")

    try:
        return Suite.model_validate(data)
    except ValidationError as e:
        raise SuiteError(f"{path}: invalid suite\n{e}") from e


def suite_version(suite: Suite) -> str:
    """Content hash of the suite: same content gives the same version, whatever the formatting."""

    canonical = json.dumps(suite.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]


def write_suite(suite: Suite, path: Path) -> None:
    """Write a suite as YAML that load_suite reads back unchanged. Never overwrites a file."""

    data = suite.model_dump(mode="json", exclude_defaults=True)
    text = yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as f:
            f.write(text)
    except FileExistsError as e:
        raise SuiteError(f"{path}: already exists; not overwriting") from e
    except OSError as e:
        raise SuiteError(f"{path}: cannot write file ({e.strerror})") from e
