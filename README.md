# Evalcrest

**A multi-agent QA system for LLM applications.**

[![CI](https://github.com/Yehia-Tamer/EvalCrest/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Yehia-Tamer/EvalCrest/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-0B1F3A)
[![License: MIT](https://img.shields.io/badge/license-MIT-0B1F3A)](LICENSE)

Evalcrest tests retrieval-augmented (RAG) chatbots and AI agents through their API. When it's done, a team of agents will generate test cases from the target app's knowledge base, run them, judge each answer for correctness, faithfulness, citation accuracy and safety, find the root cause of each failure, and block a pull request when quality drops. It is for developers shipping LLM features who need to know, before merging, whether a change broke something and why. The first target is [StudyBuddy AI](docs/studybuddy-contract.md), a RAG study assistant I built and deployed. Evalcrest's agents will use Claude while StudyBuddy uses Gemini, so the judge never grades its own model family.

**Status:** Milestone M0 (foundations) is complete. Evalcrest can authenticate against a target, ask it a question and normalize the reply. The agents are in development; see [Roadmap](#roadmap).

## Results

No results are measured yet. Each number will be published with its method and sample size.

| Measure | Method | Result |
|---|---|---|
| Judge agreement with human labels | 50 hand-labeled cases, 30 held out; agreement, Cohen's κ, 95% CI ([PRD FR-J6](docs/PRD.md)) | pending |
| StudyBuddy pass rate, before → after fixes | Same suite version, two runs ([PRD FR-G5](docs/PRD.md)) | pending |
| CI gate effectiveness | Seeded faulty pull requests ([PRD §7](docs/PRD.md)) | pending |
| Cost per run | Token accounting per LLM call ([PRD FR-C1](docs/PRD.md)) | pending |

## What works today

```mermaid
%%{init: {'theme':'base','themeVariables':{
  'primaryColor':'#FFFFFF','primaryBorderColor':'#7D8A9E','primaryTextColor':'#0F1B2D',
  'lineColor':'#46546A','fontFamily':'Inter, system-ui, sans-serif'}}}%%
flowchart LR
  dev([Developer]) -->|evalcrest target check| CLI[CLI]
  CLI -->|settings from .env| CFG[Settings]
  CLI -->|question| AD[StudyBuddy adapter]
  AD -->|"health, login, ask (HTTP)"| SB["StudyBuddy AI<br/>(target)"]
  AD -->|normalized TargetResponse| CLI
  class CLI,CFG,AD core
  class SB external
  classDef core fill:#0B1F3A,stroke:#0B1F3A,color:#FFFFFF;
  classDef external fill:#F1F4F9,stroke:#7D8A9E,color:#0F1B2D;
```

- **`evalcrest target check studybuddy`** checks that the target is reachable, asks it one question, and prints the status, latency, answer and citations. It exits with `0` if the target answered, `1` if the target failed the check, and `2` for an unknown target name or invalid configuration.
- **StudyBuddy adapter** (`src/evalcrest/targets/studybuddy.py`): form-based login, one automatic re-login on `401`/`403`, and StudyBuddy's PDF, slide and web sources mapped to stable citation IDs such as `physics_notes.pdf:p2`. Timeouts, connection errors and HTTP errors come back as a `TargetResponse` with a status rather than an exception, so one failed case cannot stop a whole run. Only a configuration error, such as rejected credentials, stops the command.
- **Typed core models** (`src/evalcrest/graph/state.py`): Pydantic v2 models with validation, for example "an `ok` response must have an answer".
- **Secrets stay out of output:** the password is a `SecretStr`, and configuration errors list field names only, never values. Tests check both.

Example output from a local run against StudyBuddy (answer shortened):

```text
StudyBuddy: ok (10425 ms)
Http Status: 201
Answer: Based on the provided document, Newton's First Law of Motion (also known as the Law of Inertia) states that: ...
Citations:
  - physics_notes.pdf:p2
  - physics_notes.pdf:p1
  - physics_notes.pdf:p5
  - physics_notes.pdf:p4
```

## Quick start

Requires [uv](https://docs.astral.sh/uv/) and Git. The test suite needs nothing else: StudyBuddy is mocked with [respx](https://lundberg.github.io/respx/), so tests make no network calls.

**Windows (PowerShell)**

```powershell
git clone https://github.com/Yehia-Tamer/EvalCrest.git
cd EvalCrest
uv sync
uv run pytest
Copy-Item .env.example .env          # then fill in the STUDYBUDDY_* values
uv run evalcrest target check studybuddy
```

**macOS / Linux**

```bash
git clone https://github.com/Yehia-Tamer/EvalCrest.git
cd EvalCrest
uv sync
uv run pytest
cp .env.example .env                 # then fill in the STUDYBUDDY_* values
uv run evalcrest target check studybuddy
```

The last command needs a running StudyBuddy instance and a test account. Set `STUDYBUDDY_URL`, `STUDYBUDDY_USERNAME`, `STUDYBUDDY_PASSWORD` and `STUDYBUDDY_DOCUMENT_ID` in `.env`. Use `--question "..."` to ask something other than the default question.

## Development

Every push and pull request runs the same checks in [GitHub Actions](.github/workflows/ci.yml):

```bash
uv run ruff check .            # lint
uv run ruff format --check .   # formatting
uv run mypy src                # type check, strict mode
uv run pytest                  # tests
```

Work happens on `dev` and reaches `main` through pull requests that need a green CI run.

## Design decisions

The reasoning behind the main choices is recorded in [Architecture §17](docs/Architecture.md#17-architecture-decisions). The ones that shape the code so far:

- **Deterministic orchestration; LLMs only where judgment is needed.** The Runner and Reporter are plain code, not LLM agents (ADR-002, ADR-007).
- **Rules before models.** Exact checks, such as citation IDs and HTTP status, run before any LLM judge, and a definitive rule result wins (ADR-003).
- **An independent judge.** Claude judges a Gemini-based target, so the judge is never grading its own model family (ADR-010).

Further reading: [PRD](docs/PRD.md) · [Architecture](docs/Architecture.md) · [Agents](docs/Agents.md) · [Design system](docs/Design.md) · [StudyBuddy API contract](docs/studybuddy-contract.md)

## Roadmap

Everything below is planned and not yet built.

| Milestone | Scope | Status |
|---|---|---|
| M0: Foundations | Repo, CI, settings, core models, StudyBuddy adapter, `target check` | Done |
| M1: Design and run | Test Designer (generates cases with gold answers and gold sources), Runner (bounded concurrency, retries), YAML suites, results stored in PostgreSQL | Planned |
| M2: MVP | Baseline Judge on four criteria, starter set of adversarial cases, self-contained HTML report, one-command pipeline, LangSmith tracing | Planned, Dec 2026 |
| v1 | Diagnostician (root cause per failure), judge calibration, MCP target adapter, CI gate on StudyBuddy pull requests, AWS deployment | Planned |
| v2 | The four measured results above, before/after comparison, trends | Planned, Mar 2027 |

Adversarial cases (prompt injection, data leakage, jailbreaks) will only run against targets marked as owned or with written permission to test. The Runner will enforce this in code.

## License

[MIT](LICENSE)