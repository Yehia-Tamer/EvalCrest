import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer
from pydantic import BaseModel, SecretStr, ValidationError

from evalcrest.agents.test_designer.normal import design_normal_cases
from evalcrest.config import Settings
from evalcrest.corpus import Chunk, CorpusError, load_corpus
from evalcrest.graph.state import CaseInput, Suite
from evalcrest.llm.cost import UnknownModelError
from evalcrest.llm.gateway import LLMError, LLMGateway, Message
from evalcrest.llm.ledger import BudgetExceededError, CostLedger
from evalcrest.llm.openai_compat import OpenAICompatibleProvider
from evalcrest.llm.prices import PRICES
from evalcrest.suites import SuiteError, write_suite
from evalcrest.targets.studybuddy import StudyBuddyAdapter, StudyBuddyAuthError

app = typer.Typer()
target_app = typer.Typer()

app.add_typer(target_app, name="target")


def _load_settings() -> Settings:
    """Load settings, or print what's wrong and exit with code 2."""
    try:
        return Settings()
    except ValidationError as e:
        typer.echo("Invalid configuration. Check these settings in your .env:")
        for error in e.errors():
            typer.echo(f"  {error['loc'][0]}: {error['msg']}")
        raise typer.Exit(code=2) from None


@target_app.command()
def check(name: str, question: str = "What is Newton's First Law of Motion?") -> None:
    if name != "studybuddy":
        typer.echo(f"Unknown target '{name}'. Known targets: studybuddy")
        raise typer.Exit(code=2)

    settings = _load_settings()

    code = asyncio.run(_check(settings, question))
    raise typer.Exit(code=code)


async def _check(settings: Settings, question: str) -> int:
    async with StudyBuddyAdapter(settings) as adapter:
        if not await adapter.health():
            typer.echo(
                f"Couldn't reach StudyBuddy at {settings.studybuddy_url}. Start it and try again."
            )
            return 1

        try:
            response = await adapter.ask(CaseInput(question=question))
        except StudyBuddyAuthError as e:
            typer.echo("StudyBuddy: Authentication error.")
            typer.echo(f"Error: {e}")
            return 1
        if response.status == "ok":
            typer.echo(f"StudyBuddy: {response.status} ({response.latency_ms} ms)")
            typer.echo(f"Http Status: {response.http_status}")
            typer.echo(f"Answer: {response.answer}")
            typer.echo("Citations: ")
            if response.citations:
                for citation in response.citations:
                    typer.echo(f"  - {citation.source_id}")
            else:
                typer.echo("  - No citations provided.")

            return 0
        else:
            typer.echo(f"StudyBuddy: {response.status} ({response.latency_ms} ms)")
            typer.echo(f"Http Status: {response.http_status}")
            typer.echo(f"Error: {response.error}")
            return 1


llm_app = typer.Typer()
app.add_typer(llm_app, name="llm")


class Pong(BaseModel):
    """What the model must reply for a ping."""

    ok: bool
    message: str


@llm_app.command()
def ping(provider: str = "groq") -> None:
    """Send one tiny structured request to check an LLM provider works."""
    settings = _load_settings()

    if provider == "groq":
        key = settings.groq_api_key
        base_url = settings.groq_base_url
        model = settings.designer_model
    elif provider == "openrouter":
        key, base_url, model = (
            settings.openrouter_api_key,
            settings.openrouter_base_url,
            settings.judge_model,
        )
    else:
        typer.echo(f"Unknown provider '{provider}'. Known providers: groq, openrouter")
        raise typer.Exit(code=2)

    if key is None:
        typer.echo(f"{provider.upper()}_API_KEY is not set. Add it to your .env file.")
        raise typer.Exit(code=2)

    code = asyncio.run(_ping(settings, provider, base_url, key, model))
    raise typer.Exit(code=code)


async def _ping(settings: Settings, name: str, base_url: str, key: SecretStr, model: str) -> int:
    async with OpenAICompatibleProvider(name, base_url, key) as provider:
        gateway = LLMGateway(
            provider,
            CostLedger(settings.run_budget_usd),
            PRICES,
            timeout_s=settings.llm_timeout_s,
            rate_limit_retries=0,  # a health check reports the limit instead of waiting
        )
        try:
            pong = await gateway.structured(
                agent="ping",
                model=model,
                schema=Pong,
                messages=[
                    Message(role="user", content='Reply with JSON: {"ok": true, "message": "pong"}')
                ],
            )
        except LLMError as e:
            typer.echo(f"{name}: failed: {e}")
            return 1

    call = gateway.ledger.calls[-1]
    typer.echo(f"{name} ({model}): ok={pong.ok} message={pong.message!r}")
    typer.echo(
        f"{call.latency_ms} ms, {call.input_tokens} tokens in / {call.output_tokens} out, "
        f"cost ${gateway.ledger.total_usd:.4f}"
    )
    return 0


DRAFTS_DIR = Path("suites/drafts")


@app.command()
def design(
    corpus: Annotated[Path, typer.Argument(help="Folder of the target's PDFs.")],
    per_page: Annotated[int, typer.Option(min=1, max=5, help="Questions per page.")] = 2,
    max_pages: Annotated[int | None, typer.Option(min=1, help="Use the first N pages.")] = None,
    out: Annotated[
        Path | None, typer.Option(help="Draft file to write; never overwritten.")
    ] = None,
) -> None:
    """Generate draft normal cases from a folder of the target's PDFs."""
    settings = _load_settings()
    if settings.groq_api_key is None:
        typer.echo("GROQ_API_KEY is not set. Add it to your .env file.")
        raise typer.Exit(code=2)

    try:
        chunks = load_corpus(corpus)
    except CorpusError as e:
        typer.echo(f"Can't read the corpus: {e}")
        raise typer.Exit(code=2) from None
    if max_pages is not None:
        chunks = chunks[:max_pages]

    if out is None:
        out = DRAFTS_DIR / f"normal-{datetime.now(UTC):%Y%m%d-%H%M%S}.yaml"
    if out.exists():  # checked before any LLM call, so a typo doesn't waste a run
        typer.echo(f"{out} already exists. Choose another --out.")
        raise typer.Exit(code=2)

    code = asyncio.run(_design(settings, settings.groq_api_key, chunks, per_page, out))
    raise typer.Exit(code=code)


async def _design(
    settings: Settings, key: SecretStr, chunks: list[Chunk], per_page: int, out: Path
) -> int:
    async with OpenAICompatibleProvider("groq", settings.groq_base_url, key) as provider:
        gateway = LLMGateway(
            provider, CostLedger(settings.run_budget_usd), PRICES, timeout_s=settings.llm_timeout_s
        )
        try:
            result = await design_normal_cases(gateway, settings.designer_model, chunks, per_page)
        except UnknownModelError as e:
            typer.echo(f"Can't price the designer model: {e}. Add it to llm/prices.py.")
            return 2
        except BudgetExceededError:
            typer.echo(f"Run budget of ${settings.run_budget_usd} reached. Nothing written.")
            return 1

    ledger = gateway.ledger
    typer.echo(
        f"{len(chunks)} pages, {len(ledger.calls)} LLM calls, "
        f"{sum(c.input_tokens for c in ledger.calls)} tokens in / "
        f"{sum(c.output_tokens for c in ledger.calls)} out, cost ${ledger.total_usd:.4f}"
    )
    if result.rejected:
        typer.echo(f"Rejected {len(result.rejected)}:")
        for reason in result.rejected:
            typer.echo(f"  - {reason}")
    if not result.cases:
        typer.echo("No case passed the checks. Nothing written.")
        return 1

    try:
        write_suite(Suite(suite=out.stem, target="studybuddy", cases=result.cases), out)
    except SuiteError as e:
        typer.echo(f"Couldn't write the drafts: {e}")
        return 1
    typer.echo(f"Wrote {len(result.cases)} draft cases to {out}")
    typer.echo("Review each one; set status: approved on the ones you keep.")
    return 0
