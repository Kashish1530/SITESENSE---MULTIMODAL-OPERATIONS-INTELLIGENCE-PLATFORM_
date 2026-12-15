"""Disabled AccountSetupToken ORM model (kept commented for optional future invitation-link onboarding)."""

# import uuid
# from datetime import datetime
# from typing import Optional
#
# from sqlalchemy import DateTime, ForeignKey, Integer, String, Uuid
# from sqlalchemy.orm import Mapped, mapped_column
#
# from app.models.base import Base, ist_now
#
#
# class AccountSetupToken(Base):
#     """Single-use account activation token; only its SHA-256 hash is stored."""
#
#     __tablename__ = "account_setup_tokens"
#
#     id: Mapped[uuid.UUID] = mapped_column(
#         primary_key=True,
#         default=uuid.uuid4,
#     )
#
#     company_name: Mapped[Optional[str]] = mapped_column(
#         String(255),
#         nullable=True,
#     )
#
#     invitee_name: Mapped[Optional[str]] = mapped_column(
#         String(255),
#         nullable=True,
#     )
#
#     delivery_status: Mapped[Optional[str]] = mapped_column(
#         String(50),
#         nullable=True,
#     )
#
#     resend_count: Mapped[int] = mapped_column(
#         Integer,
#         default=0,
#         server_default="0",
#         nullable=False,
#     )
#
#     last_resent_at: Mapped[Optional[datetime]] = mapped_column(
#         DateTime(timezone=True),
#         nullable=True,
#     )
#
#     token_hash: Mapped[str] = mapped_column(
#         String(64),
#         unique=True,
#         nullable=False,
#         index=True,
#     )
#
#     expires_at: Mapped[datetime] = mapped_column(
#         DateTime(timezone=True),
#         nullable=False,
#     )
#
#     used_at: Mapped[datetime | None] = mapped_column(
#         DateTime(timezone=True),
#         nullable=True,
#     )
#
#     created_at: Mapped[datetime] = mapped_column(
#         DateTime(timezone=True),
#         default=ist_now,
#         nullable=False,
#     )
#
#     updated_at: Mapped[datetime] = mapped_column(
#         DateTime(timezone=True),
#         default=ist_now,
#         onupdate=ist_now,
#         nullable=False,
#     )
#
#     # Foreign keys at end of table
#     user_id: Mapped[uuid.UUID] = mapped_column(
#         ForeignKey("users.user_id", ondelete="CASCADE"),
#         nullable=False,
#         index=True,
#     )
#
#     company_id: Mapped[Optional[uuid.UUID]] = mapped_column(
#         Uuid(as_uuid=True),
#         ForeignKey("companies.company_id", ondelete="SET NULL"),
#         nullable=True,
#         index=True,
#     )
