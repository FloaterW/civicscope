from sqlalchemy import ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class CmhcTractMetric(Base):
    """CMHC tract construction counts and their field-level provenance.

    Annual tables 1.1.1.11 and 1.1.2.11 supply the historical counts. Monthly
    table 1.2.2 supplies recent completions. The ETL reconciles the full metro
    totals before deriving any split-parent estimates. The API calculates
    residual municipal allocations only for unmatched values.
    """

    __tablename__ = "cmhc_tract_metrics"
    __table_args__ = (
        UniqueConstraint("geoid", "year", name="uq_cmhc_tract_metrics_geoid_year"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    geoid: Mapped[str] = mapped_column(
        ForeignKey("geographies.geoid", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    year: Mapped[int] = mapped_column(Integer, nullable=False, index=True)

    housing_starts_total: Mapped[int | None] = mapped_column(Integer, nullable=True)
    housing_completions: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Per-metric provenance of the stored value: "official" (real CMHC tract
    # value, including a parent tract that recorded 0) or "estimated_parent"
    # (allocated from a real CMHC parent tract). Null where the metric is absent.
    housing_starts_total_source: Mapped[str | None] = mapped_column(String(20), nullable=True)
    housing_completions_source: Mapped[str | None] = mapped_column(String(20), nullable=True)

    geography = relationship("Geography")
