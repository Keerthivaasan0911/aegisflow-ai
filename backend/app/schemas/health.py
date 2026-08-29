"""Pydantic schemas for the health-check endpoint."""

from pydantic import BaseModel, ConfigDict


class HealthResponse(BaseModel):
    """Response body returned by GET /health."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "status": "healthy",
                "service": "aegisflow-backend",
            }
        }
    )

    status: str
    service: str
