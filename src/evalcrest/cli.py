import asyncio

import typer
from pydantic import BaseModel, SecretStr, ValidationError

from evalcrest.config import Settings
from evalcrest.graph.state import CaseInput
from evalcrest.llm.gateway import LLMError, LLMGateway, Message
from evalcrest.llm.ledger import CostLedger
from evalcrest.llm.openai_compat import OpenAICompatibleProvider
from evalcrest.llm.prices import PRICES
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
            provider, CostLedger(settings.run_budget_usd), PRICES, timeout_s=settings.llm_timeout_s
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
