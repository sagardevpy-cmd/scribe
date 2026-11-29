"""Runtime-role privileges for the voice tables and the ADK session schema (collected by app.migrate)."""

from __future__ import annotations

TABLE_GRANTS: dict[str, tuple[str, ...]] = {
    "conversation": ("SELECT", "INSERT", "UPDATE"),
    "source_message": ("SELECT", "INSERT", "UPDATE"),
    "transcript": ("SELECT", "INSERT"),
    "conversation_event": ("SELECT", "INSERT"),
    "voice_pending_sale": ("SELECT", "INSERT", "UPDATE"),
    "voice_pending_document": ("SELECT", "INSERT", "UPDATE"),
}

SCHEMA_GRANTS: dict[str, tuple[str, ...]] = {"adk": ("SELECT", "INSERT", "UPDATE", "DELETE")}

FUNCTION_GRANTS: tuple[str, ...] = ("app_day_close_sources(uuid, date)",)
