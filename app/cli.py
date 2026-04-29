import json

import typer

from app.core.config import get_settings
from app.services.sync.factory import build_sync_service
from app.services.sync.types import SyncOptions

cli = typer.Typer(help="Sync local CRM data with the external system.", no_args_is_help=True)


@cli.callback()
def root() -> None:
    """CLI root."""


@cli.command("sync")
def sync_command(
    no_llm: bool = typer.Option(
        False,
        "--no-llm",
        help="Disable LLM-assisted company matching.",
    ),
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="Parse and compare records without mutating local or remote data.",
    ),
) -> None:
    settings = get_settings()
    service = build_sync_service(settings)
    result = service.run(
        SyncOptions(
            no_llm=no_llm,
            dry_run=dry_run,
            trigger_source="cli",
        )
    )
    typer.echo(json.dumps(result.model_dump(mode="json"), indent=2, default=str))
    if result.status == "failed":
        raise typer.Exit(code=1)


def main() -> None:
    cli()


if __name__ == "__main__":
    main()
