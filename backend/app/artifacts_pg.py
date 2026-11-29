"""PostgreSQL artifact adapter (ARTIFACT_BACKEND=postgres, D35). Bytes live in artifact_blob next to their metadata
row, written in the caller's scoped transaction so metadata and content commit or roll back together. RLS on both
tables keeps every read inside the current workspace."""

from __future__ import annotations

import hashlib
import uuid
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection

from app.db import execute, fetch_one
from app.errors import not_found

MAX_PG_ARTIFACT_BYTES = 16 * 1024 * 1024


class PostgresArtifactStore:
    max_bytes = MAX_PG_ARTIFACT_BYTES

    async def put(
        self,
        conn: AsyncConnection,
        workspace_id: UUID,
        data: bytes,
        content_type: str,
        created_by: UUID | None = None,
    ) -> dict[str, Any]:
        if len(data) > self.max_bytes:
            raise ValueError("artifact too large")
        artifact_id = uuid.uuid4()
        digest = hashlib.sha256(data).hexdigest()
        ref = f"pg:{workspace_id}/{artifact_id}"
        await execute(
            conn,
            """
            INSERT INTO artifact (workspace_id, id, sha256, size_bytes, content_type, storage_backend, storage_path,
                                  created_by)
            VALUES (:ws, :id, :sha, :size, :ct, 'postgres', :path, :by)
            """,
            {
                "ws": workspace_id,
                "id": artifact_id,
                "sha": digest,
                "size": len(data),
                "ct": content_type,
                "path": ref,
                "by": created_by,
            },
        )
        await execute(
            conn,
            "INSERT INTO artifact_blob (workspace_id, artifact_id, sha256, size_bytes, content) "
            "VALUES (:ws, :id, :sha, :size, :content)",
            {"ws": workspace_id, "id": artifact_id, "sha": digest, "size": len(data), "content": data},
        )
        return {
            "id": artifact_id,
            "sha256": digest,
            "size_bytes": len(data),
            "storage_path": ref,
            "content_type": content_type,
        }

    async def get(self, conn: AsyncConnection, artifact_id: UUID) -> tuple[dict[str, Any], bytes]:
        row = await fetch_one(conn, "SELECT * FROM artifact WHERE id = :id", {"id": artifact_id})
        if row is None:
            raise not_found("Artifact")
        blob = await fetch_one(
            conn,
            "SELECT content FROM artifact_blob WHERE workspace_id = :ws AND artifact_id = :id",
            {"ws": row["workspace_id"], "id": artifact_id},
        )
        if blob is None:
            raise RuntimeError("artifact content is not stored in this backend")
        data = bytes(blob["content"])
        if hashlib.sha256(data).hexdigest() != row["sha256"]:
            raise RuntimeError("artifact content does not match its recorded digest")
        return row, data

    async def exists(self, conn: AsyncConnection, artifact_id: UUID) -> bool:
        row = await fetch_one(conn, "SELECT 1 AS ok FROM artifact_blob WHERE artifact_id = :id", {"id": artifact_id})
        return row is not None
