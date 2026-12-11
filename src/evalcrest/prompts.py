import re
from pathlib import Path
from string import Template

import yaml
from pydantic import BaseModel, ConfigDict

PROMPTS_DIR = Path(__file__).parent / "prompts"
SEMVER = re.compile(r"\d+\.\d+\.\d+")


class PromptError(Exception):
    """A prompt file is missing, malformed, or can't be filled in."""


class Prompt(BaseModel):
    """One versioned prompt template, loaded from a file."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    agent: str
    name: str
    version: str
    template: str

    @property
    def ref(self) -> str:
        """The value stored in Provenance.prompt_version, e.g. 'test_designer.normal@1.0.0'."""
        return f"{self.agent}.{self.name}@{self.version}"

    def render(self, **values: object) -> str:
        """Fill in the $placeholders. A missing value is an error, never a blank."""
        try:
            return Template(self.template).substitute(values)
        except KeyError as e:
            raise PromptError(f"{self.ref}: no value for ${e.args[0]}") from e


def load_prompt(agent: str, name: str) -> Prompt:
    path = PROMPTS_DIR / agent / f"{name}.md"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        raise PromptError(f"{path}: cannot read prompt") from e

    if not text.startswith("---\n"):
        raise PromptError(f"{path}: missing front matter")
    front, sep, template = text[4:].partition("\n---\n")
    if not sep:
        raise PromptError(f"{path}: front matter is not closed")

    meta = yaml.safe_load(front)
    version = str(meta.get("version", "")) if isinstance(meta, dict) else ""
    if not SEMVER.fullmatch(version):
        raise PromptError(f"{path}: version {version!r} is not in x.y.z form")
    return Prompt(agent=agent, name=name, version=version, template=template.strip())
