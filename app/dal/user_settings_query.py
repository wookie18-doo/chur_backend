"""Router in front of the concrete user-settings DAO."""

import uuid
from typing import Any

from app.dal.sql.user_settings_dao import UserSettingsDAO
from app.db.sql.models.users import UserSettings


class UserSettingsQuery(UserSettingsDAO):
    """Everything the services need to read and write user settings."""

    async def get_or_default(self, user_id: uuid.UUID) -> UserSettings:
        """
        Fetch a user's settings, falling back to the defaults.

        :param user_id: user to look up.
        :return: the stored row, or an unsaved one holding the defaults.
        """
        stored = await self.get(user_id)
        if stored is not None:
            return stored
        # Timestamps are db-filled; table models skip validation on init.
        return UserSettings(user_id=user_id)  # type: ignore[call-arg]

    async def upsert(self, user_id: uuid.UUID, **fields: Any) -> UserSettings:
        """
        Store a user's settings, creating the row on first write.

        :param user_id: user to update.
        :param fields: setting values to set.
        :return: the stored row.
        """
        updated = await self.update(user_id, **fields)
        if updated is not None:
            return updated
        return await self.create(user_id=user_id, **fields)
