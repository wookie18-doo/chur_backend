from app.dal.sql.base_query import BaseQuery
from app.db.sql.models.users import UserSettings


class UserSettingsDAO(BaseQuery[UserSettings]):
    """SQL queries for the user_settings table, via SQLModel."""

    _model = UserSettings
