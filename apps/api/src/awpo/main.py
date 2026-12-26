"""HTTP entry point for the AgentProfiler API."""

from typing import Literal

from fastapi import FastAPI, Response, status
from pydantic import BaseModel

from awpo.config import Settings


class Liveness(BaseModel):
    status: Literal["alive"] = "alive"


class Readiness(BaseModel):
    status: Literal["ready", "not_ready"]
    database: Literal["ok", "unconfigured", "unavailable"]
    milestone: str = "M0 (TraceDB persistence scheduled for M1)"


def create_app(settings: Settings | None = None) -> FastAPI:
    """Construct the FastAPI application with explicit health probes."""
    config = settings if settings is not None else Settings()
    app = FastAPI(
        title="AgentProfiler",
        description="Local-First AI Agent Workflow Profiler & Cost/Latency Optimizer",
        version="0.1.0",
    )

    @app.get("/health/live", tags=["Health"])
    async def live() -> Liveness:
        """Check API process liveness independently of external dependencies."""
        return Liveness()

    @app.get(
        "/health/ready",
        tags=["Health"],
        responses={
            503: {"model": Readiness, "description": "Trace database is not configured or ready"}
        },
    )
    def ready(response: Response) -> Readiness:
        """Report TraceDB readiness (TraceDB connectivity is added in M1)."""
        response.headers["Cache-Control"] = "no-store"
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        db_state: Literal["unconfigured", "unavailable"] = (
            "unconfigured" if config.database_url is None else "unavailable"
        )
        return Readiness(status="not_ready", database=db_state)

    return app
