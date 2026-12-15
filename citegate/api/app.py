"""HTTP API (docs/TRD.md section 8). Phase 0 has only the status route."""

from fastapi import FastAPI
from pydantic import BaseModel

from citegate import __version__
from citegate.config import Settings

# No keys or login exist until Phases 2 and 5, so the API listens on this machine only.
HOST = "127.0.0.1"
PORT = 8500


class Status(BaseModel):
    """What the service can say about itself. `None` means not reported yet: that part is
    built in a later phase, so it is not claimed to be working."""

    service: str
    version: str
    allow_hosted: bool
    synthetic_data: bool
    providers: list[str] | None
    database: str | None
    tracing: str | None
    spend_usd_today: str | None


def create_app(settings: Settings) -> FastAPI:
    app = FastAPI(title="CiteGate API", version=__version__)

    @app.get("/api/status")
    def status() -> Status:
        return Status(
            service="citegate",
            version=__version__,
            allow_hosted=settings.allow_hosted,
            synthetic_data=True,
            providers=None,
            database=None,
            tracing=None,
            spend_usd_today=None,
        )

    return app
