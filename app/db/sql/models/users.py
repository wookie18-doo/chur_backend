import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlmodel import Field

from app.db.sql.base import Base


class User(Base, table=True):
    """Represents a user entity."""

    __tablename__ = "user"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    email: str = Field(max_length=320, unique=True, index=True)
    hashed_password: str = Field(max_length=1024)
    is_active: bool = Field(default=True)
    is_superuser: bool = Field(default=False)
    is_verified: bool = Field(default=False)
    otp_hash: str | None = Field(default=None, max_length=1024)
    otp_expires_at: datetime | None = Field(default=None)
    phone: str | None = Field(default=None, max_length=32, unique=True)
    username: str | None = Field(default=None, max_length=150, unique=True)
    first_name: str | None = Field(default=None, max_length=150)
    last_name: str | None = Field(default=None, max_length=150)


DEFAULT_USER_CURRENCY = "EUR"


class UserSettings(Base, table=True):
    """Per-user preferences; a missing row means every default applies."""

    __tablename__ = "user_settings"

    user_id: uuid.UUID = Field(
        sa_column=sa.Column(
            sa.Uuid(),
            sa.ForeignKey("user.id", ondelete="CASCADE"),
            primary_key=True,
        )
    )
    currency: str = Field(
        default=DEFAULT_USER_CURRENCY,
        sa_column=sa.Column(
            sa.String(3),
            sa.ForeignKey("currency.code"),
            nullable=False,
            server_default=DEFAULT_USER_CURRENCY,
        ),
    )
