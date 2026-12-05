from app.dal.sql.base_query import BaseQuery
from app.db.sql.models.planned_spent import PlannedSpent


class PlannedSpentDAO(BaseQuery[PlannedSpent]):
    """SQL queries for the planned_spent table, via SQLModel."""

    _model = PlannedSpent
