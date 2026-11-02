"""Pydantic schemas for the health-check endpoint."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

DatabaseStatus = Literal["ok", "unreachable"]


class HealthResponse(BaseModel):
    """Response body returned by GET /health.

    `status` reports the backend process itself: it is up and answering.
    `database` (Phase 6.6) separately reports whether the backend can reach
    its database; it does not change what `status` means.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "status": "healthy",
                "service": "aegisflow-backend",
                "database": "ok",
            }
        }
    )

    status: str
    service: str
    database: DatabaseStatus = Field(
        ..., description='"ok" if a SELECT 1 against the database succeeded, else "unreachable".'
    )
