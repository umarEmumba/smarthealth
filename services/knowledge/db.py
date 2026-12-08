"""Knowledge's request-scoped database session dependency (knowledge_db only)."""

from __future__ import annotations

from libs.db.postgres import make_session_dependency
from services.knowledge.config import settings

get_db = make_session_dependency(lambda: settings.database_url)
