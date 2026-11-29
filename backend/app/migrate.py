from __future__ import annotations

import importlib
import logging
import re
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, create_engine, pool, text

from app.config import get_settings, sqlalchemy_url

log = logging.getLogger("app.migrate")

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
ADVISORY_LOCK_KEY = 7_240_331_901

READ_INSERT = ("SELECT", "INSERT")
READ_WRITE = ("SELECT", "INSERT", "UPDATE")

TABLE_GRANTS: dict[str, tuple[str, ...]] = {
    "app_user": READ_WRITE,
    "channel_identity": READ_WRITE,
    "otp_challenge": READ_WRITE,
    "web_session": READ_WRITE,
    "rate_limit_hit": ("SELECT", "INSERT", "DELETE"),
    "worker_heartbeat": ("SELECT", "INSERT", "UPDATE", "DELETE"),
    "workspace": READ_WRITE,
    "membership": READ_WRITE,
    "invite": READ_WRITE,
    "short_ref_counter": READ_WRITE,
    "party": READ_WRITE,
    "party_role": READ_INSERT,
    "party_alias": READ_INSERT,
    "business_day": READ_WRITE,
    "draft": READ_WRITE,
    "draft_revision": READ_WRITE,
    "business_event": READ_INSERT,
    "lot": READ_WRITE,
    "arrival": READ_INSERT,
    "quantity_movement": READ_INSERT,
    "lot_charge": READ_INSERT,
    "advance": READ_INSERT,
    "journal": READ_INSERT,
    "journal_line": READ_INSERT,
    "confirmation_receipt": READ_INSERT,
    "opening_entry": READ_INSERT,
    "party_opening_status": READ_WRITE,
    "artifact": READ_INSERT,
    "job": READ_WRITE,
    "outbox": READ_WRITE,
    "audit_event": READ_INSERT,
    "sale": READ_INSERT,
    "receivable": READ_INSERT,
    "payment": READ_INSERT,
    "allocation": READ_INSERT,
    "settlement": READ_INSERT,
    "settlement_item": READ_INSERT,
    "advance_recovery": READ_INSERT,
    "stock_return": READ_INSERT,
    "document_counter": READ_WRITE,
    "document": READ_INSERT,
    "document_rendering": READ_INSERT,
    "alembic_version": ("SELECT",),
}

FUNCTION_GRANTS = ("app_current_user_workspace_ids()",)

_IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")


def alembic_config(connection: Connection | None = None) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    if connection is not None:
        cfg.attributes["connection"] = connection
    return cfg


def head_revision() -> str | None:
    heads = ScriptDirectory.from_config(alembic_config()).get_heads()
    return ",".join(sorted(heads)) or None


def module_grants() -> tuple[dict[str, tuple[str, ...]], dict[str, tuple[str, ...]]]:
    """Collect TABLE_GRANTS / SCHEMA_GRANTS from every app/**/grants.py so feature modules own their grants."""
    tables: dict[str, tuple[str, ...]] = dict(TABLE_GRANTS)
    schemas: dict[str, tuple[str, ...]] = {}
    root = Path(__file__).resolve().parent
    for path in sorted(root.rglob("grants.py")):
        rel = path.relative_to(root.parent).with_suffix("")
        module = importlib.import_module(".".join(rel.parts))
        tables.update(getattr(module, "TABLE_GRANTS", {}))
        schemas.update(getattr(module, "SCHEMA_GRANTS", {}))
    return tables, schemas


def apply_grants(conn: Connection, app_role: str) -> None:
    if not _IDENT.match(app_role):
        raise ValueError("invalid application role name")
    existing = {r[0] for r in conn.execute(text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'"))}
    conn.execute(text(f"GRANT USAGE ON SCHEMA public TO {app_role}"))
    for table in sorted(existing):
        conn.execute(text(f"REVOKE ALL ON TABLE {table} FROM {app_role}"))
    tables, schemas = module_grants()
    for table, privileges in tables.items():
        if table in existing:
            conn.execute(text(f"GRANT {', '.join(privileges)} ON TABLE {table} TO {app_role}"))
    for schema, privileges in schemas.items():
        if not _IDENT.match(schema):
            raise ValueError("invalid schema name")
        if conn.execute(text("SELECT 1 FROM pg_namespace WHERE nspname = :s"), {"s": schema}).scalar():
            conn.execute(text(f"GRANT USAGE ON SCHEMA {schema} TO {app_role}"))
            conn.execute(text(f"GRANT {', '.join(privileges)} ON ALL TABLES IN SCHEMA {schema} TO {app_role}"))
            conn.execute(text(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA {schema} TO {app_role}"))
    conn.execute(text(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {app_role}"))
    for fn in FUNCTION_GRANTS:
        conn.execute(text(f"GRANT EXECUTE ON FUNCTION {fn} TO {app_role}"))


def run(migration_url: str | None = None, app_role: str | None = None) -> str | None:
    settings = get_settings()
    url = migration_url or settings.database_migration_url
    role = app_role or settings.app_db_role
    engine = create_engine(sqlalchemy_url(url), poolclass=pool.NullPool)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT pg_advisory_lock(:k)"), {"k": ADVISORY_LOCK_KEY})
            conn.commit()
            try:
                command.upgrade(alembic_config(conn), "heads")
                conn.commit()
                with conn.begin():
                    apply_grants(conn, role)
                rows = conn.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
                version = ",".join(sorted(rows)) or None
                conn.commit()
            finally:
                conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": ADVISORY_LOCK_KEY})
                conn.commit()
    finally:
        engine.dispose()
    return version


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    try:
        version = run()
    except Exception:
        log.exception("migration failed")
        return 1
    log.info("database at revision %s; grants applied", version)
    return 0


if __name__ == "__main__":
    sys.exit(main())
