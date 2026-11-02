"""SQLAlchemy model for automatic failure predictions (Phase 6.2).

Each stored telemetry observation can have at most one automatic
prediction: the output of the existing Random Forest predictor for that
observation's readings, recorded when the observation was ingested.

Predictions live in their own table rather than as extra columns on
`telemetry_records` for two reasons. Telemetry rows are the raw signal and
deliberately hold no derived values (see `app.models.telemetry`). And the
schema is created with `Base.metadata.create_all()`, which creates missing
tables but never alters existing ones: new columns would never reach an
existing database, whereas a new table is created on the next start.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base
from app.models.root_cause import TelemetryRootCauseAnalysis

if TYPE_CHECKING:
    from app.models.telemetry import TelemetryRecord


class TelemetryPrediction(Base):
    """The automatic failure prediction for one telemetry observation."""

    __tablename__ = "telemetry_predictions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    # Unique: at most one prediction per observation. Not nullable, with a
    # cascading foreign key: a prediction never exists without its telemetry.
    telemetry_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("telemetry_records.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )

    failure_prediction: Mapped[bool] = mapped_column(Boolean, nullable=False)
    failure_probability: Mapped[float] = mapped_column(Float, nullable=False)
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    telemetry: Mapped[TelemetryRecord] = relationship(back_populates="prediction")
    # Phase 6.3: the automatic root-cause analysis that explains this
    # prediction, if one was produced. ORM relationship only — no column here.
    root_cause_analysis: Mapped[TelemetryRootCauseAnalysis | None] = relationship(
        back_populates="prediction",
        uselist=False,
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid only
        return (
            f"TelemetryPrediction(id={self.id!r}, telemetry_id={self.telemetry_id!r}, "
            f"risk_level={self.risk_level!r}, failure_probability={self.failure_probability!r})"
        )
