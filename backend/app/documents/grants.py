"""Runtime-role privileges for document tables (collected by app.migrate). Documents are append-only."""

from __future__ import annotations

TABLE_GRANTS: dict[str, tuple[str, ...]] = {
    "document_counter": ("SELECT", "INSERT", "UPDATE"),
    "document": ("SELECT", "INSERT"),
    "document_rendering": ("SELECT", "INSERT"),
}
