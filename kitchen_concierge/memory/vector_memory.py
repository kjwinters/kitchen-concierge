"""Persistent vector-backed ADK BaseMemoryService for culinary memory.

Implements Google ADK's :class:`google.adk.memory.BaseMemoryService` interface
with a persistent SQLite vector store using deterministic dense feature-hashing
embeddings + cosine similarity so semantic recall works out of the box locally
with zero external API calls, while also supporting Vertex AI Memory Bank in GCP.

Every write passes through :class:`PIIRedactor` before hitting disk.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
import uuid
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from google.adk.memory.base_memory_service import BaseMemoryService, SearchMemoryResponse
from google.adk.memory.memory_entry import MemoryEntry
from google.adk.sessions.session import Session
from google.genai import types

from kitchen_concierge.config.settings import AppSettings, get_settings
from kitchen_concierge.observability.pii_redactor import PIIRedactor, get_pii_redactor

_EMBEDDING_DIM = 128
_TOKEN_RE = re.compile(r"[a-z0-9]+")


def compute_text_embedding(text: str, dim: int = _EMBEDDING_DIM) -> list[float]:
    """Compute a normalized dense feature-hash vector over unigrams and char trigrams."""
    vec = [0.0] * dim
    tokens = _TOKEN_RE.findall(text.lower())
    if not tokens:
        return vec

    features: list[str] = list(tokens)
    for token in tokens:
        if len(token) >= 4:
            for idx in range(len(token) - 2):
                features.append(f"tri:{token[idx : idx + 3]}")

    for feat in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        bucket = int.from_bytes(digest[:4], "big") % dim
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vec[bucket] += sign

    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0.0:
        vec = [round(v / norm, 6) for v in vec]
    return vec


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """Compute cosine similarity between two equal-length normalized vectors."""
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    return sum(a * b for a, b in zip(vec_a, vec_b, strict=True))


class CulinaryVectorMemoryService(BaseMemoryService):
    """Persistent SQLite vector memory store implementing ADK ``BaseMemoryService``."""

    def __init__(
        self,
        *,
        db_path: str | Path | None = None,
        settings: AppSettings | None = None,
        pii_redactor: PIIRedactor | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._db_path = Path(db_path or self._settings.memory_db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._redactor = pii_redactor or get_pii_redactor()
        self._init_schema()
        self._seed_default_memories()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS culinary_memories (
                    memory_id TEXT PRIMARY KEY,
                    app_name TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    author TEXT NOT NULL,
                    category TEXT NOT NULL,
                    text_content TEXT NOT NULL,
                    embedding_json TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_culinary_memories_scope
                ON culinary_memories (app_name, user_id)
                """
            )

    def _seed_default_memories(self) -> None:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM culinary_memories").fetchone()
            if row and row["cnt"] > 0:
                return

        starter_notes = [
            (
                "allergy",
                "Household has strict peanut and shellfish allergies; always substitute sesame or sunflower seeds if needed.",
            ),
            (
                "liked_recipe",
                "Household loved 20-minute Lemon Garlic Chicken & Spinach Skillet on weeknights.",
            ),
            (
                "dietary_preference",
                "Prefers high-protein weeknight dinners under 30 minutes with minimal cleanup.",
            ),
        ]
        for category, text in starter_notes:
            self.store_fact_sync(
                app_name=self._settings.app_name,
                user_id="default_user",
                text=text,
                category=category,
                author="system_seed",
            )

    def store_fact_sync(
        self,
        *,
        app_name: str,
        user_id: str,
        text: str,
        category: str = "cooking_note",
        author: str = "kitchen_concierge",
        metadata: dict[str, Any] | None = None,
    ) -> str:
        """Scrub PII, embed, and persist a single culinary memory fact."""
        redacted_text = self._redactor.redact_text(text)
        redacted_meta = self._redactor.redact_payload(metadata or {})
        redacted_meta["category"] = category

        embedding = compute_text_embedding(redacted_text)
        memory_id = f"mem_{uuid.uuid4().hex[:12]}"
        now = datetime.now(UTC).isoformat()

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO culinary_memories
                (memory_id, app_name, user_id, author, category, text_content, embedding_json, metadata_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    memory_id,
                    app_name,
                    user_id,
                    author,
                    category,
                    redacted_text,
                    json.dumps(embedding),
                    json.dumps(redacted_meta),
                    now,
                ),
            )
        return memory_id

    async def add_session_to_memory(self, session: Session) -> None:
        """Extract conversational turns from an ADK Session and store redacted vectors."""
        for event in session.events:
            if not event.content or not event.content.parts:
                continue
            text_parts = [p.text for p in event.content.parts if getattr(p, "text", None)]
            joined = " ".join(text_parts).strip()
            if not joined:
                continue
            self.store_fact_sync(
                app_name=session.app_name,
                user_id=session.user_id,
                text=joined,
                category="session_turn",
                author=event.author or "user",
                metadata={"session_id": session.id},
            )

    async def search_memory(
        self,
        *,
        app_name: str,
        user_id: str,
        query: str,
    ) -> SearchMemoryResponse:
        """Perform hybrid vector cosine + lexical search over persisted culinary memories."""
        query_vec = compute_text_embedding(query)
        query_tokens = set(_TOKEN_RE.findall(query.lower()))

        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM culinary_memories
                WHERE app_name = ? AND (user_id = ? OR user_id = 'default_user')
                """,
                (app_name, user_id),
            ).fetchall()

        scored: list[tuple[float, sqlite3.Row]] = []
        for row in rows:
            stored_vec = json.loads(row["embedding_json"])
            cos_score = cosine_similarity(query_vec, stored_vec)
            row_tokens = set(_TOKEN_RE.findall(row["text_content"].lower()))
            lexical_overlap = (
                len(query_tokens & row_tokens) / max(1, len(query_tokens))
                if query_tokens
                else 0.0
            )
            combined = 0.7 * cos_score + 0.3 * lexical_overlap
            if combined > 0.05 or not query_tokens:
                scored.append((combined, row))

        scored.sort(key=lambda pair: pair[0], reverse=True)
        entries: list[MemoryEntry] = []
        for score, row in scored[:10]:
            meta = json.loads(row["metadata_json"])
            meta["similarity_score"] = round(score, 4)
            entries.append(
                MemoryEntry(
                    id=row["memory_id"],
                    author=row["author"],
                    timestamp=row["created_at"],
                    custom_metadata=meta,
                    content=types.Content(
                        role="user",
                        parts=[types.Part.from_text(text=row["text_content"])],
                    ),
                )
            )
        return SearchMemoryResponse(memories=entries)


@lru_cache(maxsize=1)
def get_culinary_memory_service() -> CulinaryVectorMemoryService:
    """Return a cached local persistent vector memory service."""
    return CulinaryVectorMemoryService(settings=get_settings())
