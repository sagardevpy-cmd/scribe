"""Private artifact storage. The local adapter keeps files under ARTIFACT_ROOT/<workspace_id>/<uuid>; the postgres
adapter (app.artifacts_pg, ARTIFACT_BACKEND=postgres) keeps bytes in the RLS-scoped artifact_blob table for hosts
without a durable disk. Bytes are never served directly; metadata rows are workspace scoped like every other domain
row, and every consumer obtains its store from build_artifact_store(settings)."""

from __future__ import annotations

import hashlib
import os
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection

from app.db import execute, fetch_one
from app.errors import not_found

if TYPE_CHECKING:
    from app.config import Settings

MAX_ARTIFACT_BYTES = 25 * 1024 * 1024


class ArtifactStore(Protocol):
    async def put(
        self,
        conn: AsyncConnection,
        workspace_id: UUID,
        data: bytes,
        content_type: str,
        created_by: UUID | None = None,
    ) -> dict[str, Any]: ...

    async def get(self, conn: AsyncConnection, artifact_id: UUID) -> tuple[dict[str, Any], bytes]: ...

    async def exists(self, conn: AsyncConnection, artifact_id: UUID) -> bool: ...


def build_artifact_store(settings: Settings) -> ArtifactStore:
    if settings.artifact_backend == "postgres":
        from app.artifacts_pg import PostgresArtifactStore

        return PostgresArtifactStore()
    return LocalArtifactStore(settings.artifact_root)


class LocalArtifactStore:
    def __init__(self, root: Path):
        self.root = root

    def _path(self, workspace_id: UUID, artifact_id: UUID) -> Path:
        return self.root / str(workspace_id) / str(artifact_id)

    async def put(
        self,
        conn: AsyncConnection,
        workspace_id: UUID,
        data: bytes,
        content_type: str,
        created_by: UUID | None = None,
    ) -> dict[str, Any]:
        if len(data) > MAX_ARTIFACT_BYTES:
            raise ValueError("artifact too large")
        artifact_id = uuid.uuid4()
        path = self._path(workspace_id, artifact_id)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        tmp.replace(path)
        digest = hashlib.sha256(data).hexdigest()
        rel = f"{workspace_id}/{artifact_id}"
        await execute(
            conn,
            """
            INSERT INTO artifact (workspace_id, id, sha256, size_bytes, content_type, storage_backend, storage_path,
                                  created_by)
            VALUES (:ws, :id, :sha, :size, :ct, 'local', :path, :by)
            """,
            {
                "ws": workspace_id,
                "id": artifact_id,
                "sha": digest,
                "size": len(data),
                "ct": content_type,
                "path": rel,
                "by": created_by,
            },
        )
        return {
            "id": artifact_id,
            "sha256": digest,
            "size_bytes": len(data),
            "storage_path": rel,
            "content_type": content_type,
        }

    async def get(self, conn: AsyncConnection, artifact_id: UUID) -> tuple[dict[str, Any], bytes]:
        """Read through the scoped metadata row; an artifact outside the current workspace is not found."""
        row = await fetch_one(conn, "SELECT * FROM artifact WHERE id = :id", {"id": artifact_id})
        if row is None:
            raise not_found("Artifact")
        data = (self.root / row["storage_path"]).read_bytes()
        if hashlib.sha256(data).hexdigest() != row["sha256"]:
            raise RuntimeError("artifact content does not match its recorded digest")
        return row, data

    async def exists(self, conn: AsyncConnection, artifact_id: UUID) -> bool:
        row = await fetch_one(conn, "SELECT storage_path FROM artifact WHERE id = :id", {"id": artifact_id})
        return row is not None and (self.root / row["storage_path"]).is_file()
