"""Durable law identity, scenario cooldown and future local-time schedule."""

from datetime import datetime

from sqlalchemy import CheckConstraint, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from michan_backend.common.db import Base, UTCDateTime


class RecommendationRule(Base):
    """One semantic law independent of its AI ID and individual suggestion IDs."""

    __tablename__ = "recommendation_rules"
    __table_args__ = (
        CheckConstraint("generation>=0", name="generation"),
        CheckConstraint("rank BETWEEN 1 AND 10", name="rank"),
    )

    rule_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    payload: Mapped[str] = mapped_column(Text)
    rank: Mapped[int] = mapped_column(Integer)
    generation: Mapped[int] = mapped_column(Integer)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime)
    valid_until: Mapped[datetime] = mapped_column(UTCDateTime)
    cooldown_until: Mapped[datetime | None] = mapped_column(UTCDateTime)
    next_due_at: Mapped[datetime | None] = mapped_column(UTCDateTime, index=True)
    last_occurrence_date: Mapped[str | None] = mapped_column(String(10))
