import asyncio

import typer
from pydantic import ValidationError

from evalcrest.config import Settings
from evalcrest.graph.state import CaseInput
from evalcrest.targets.studybuddy import StudyBuddyAdapter, StudyBuddyAuthError

app = typer.Typer()
target_app = typer.Typer()

app.add_typer(target_app, name="target")


@target_app.command()
def check(name: str, question: str = "What is Newton's First Law of Motion?") -> None:
    if name != "studybuddy":
        typer.echo(f"Unknown target '{name}'. Known targets: studybuddy")
        raise typer.Exit(code=2)
    try:
        settings = Settings()
    except ValidationError as e:
        typer.echo("Invalid configuration. Check these settings in your .env:")
        for error in e.errors():
            typer.echo(f"  {error['loc'][0]}: {error['msg']}")
        raise typer.Exit(code=2) from None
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
