"""Runtime-role privileges for slice 5 tables (collected by app.migrate)."""

from __future__ import annotations

TABLE_GRANTS: dict[str, tuple[str, ...]] = {
    "artifact_blob": ("SELECT", "INSERT"),
}
