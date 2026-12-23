"""Non-blocking asynchronous memory extraction and consolidation worker.

Prevents UI/response latency spikes by offloading PII scrubbing, dietary fact
distillation, household profile updates, and vector-store upserts onto a
background ``asyncio.Task`` queue.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

from kitchen_concierge.config.settings import AppSettings, get_settings
from kitchen_concierge.memory.pantry_store import PantryRepository, get_pantry_repository
from kitchen_concierge.memory.vector_memory import (
    CulinaryVectorMemoryService,
    get_culinary_memory_service,
)
from kitchen_concierge.observability.logging import get_logger
from kitchen_concierge.observability.pii_redactor import PIIRedactor, get_pii_redactor
from kitchen_concierge.observability.tracing import get_tracer
from kitchen_concierge.schemas.models import AllergenType

logger = get_logger("kitchen_concierge.memory.async_consolidator")

_ALLERGEN_KEYWORDS: dict[AllergenType, tuple[str, ...]] = {
    AllergenType.PEANUTS: ("peanut", "peanuts"),
    AllergenType.TREE_NUTS: ("almond", "walnut", "cashew", "pecan", "pistachio", "tree nut"),
    AllergenType.SHELLFISH: ("shrimp", "crab", "lobster", "shellfish", "prawn"),
    AllergenType.FISH: ("salmon", "tuna", "cod", "fish allergy"),
    AllergenType.DAIRY: ("dairy", "milk", "lactose", "cheese"),
    AllergenType.EGGS: ("egg", "eggs"),
    AllergenType.WHEAT_GLUTEN: ("gluten", "wheat", "celiac"),
    AllergenType.SOY: ("soy", "tofu", "edamame"),
    AllergenType.SESAME: ("sesame", "tahini"),
}

_ALLERGY_CONTEXT_RE = re.compile(r"\b(allergic|allergy|allergies|intolerant|cannot eat|can't eat)\b", re.IGNORECASE)


@dataclass(slots=True)
class ConsolidationJob:
    """Unit of work processed asynchronously by the background memory worker."""

    job_id: str
    app_name: str
    user_id: str
    household_id: str
    category: str
    raw_text: str
    metadata: dict[str, Any] = field(default_factory=dict)
    enqueued_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())


class AsyncMemoryConsolidator:
    """Manages non-blocking background consolidation into persistent vector & profile memory."""

    def __init__(
        self,
        *,
        memory_service: CulinaryVectorMemoryService | None = None,
        pantry_repo: PantryRepository | None = None,
        pii_redactor: PIIRedactor | None = None,
        settings: AppSettings | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._memory_service = memory_service or get_culinary_memory_service()
        self._pantry_repo = pantry_repo or get_pantry_repository()
        self._redactor = pii_redactor or get_pii_redactor()
        self._queue: asyncio.Queue[ConsolidationJob] | None = None
        self._worker_task: asyncio.Task[None] | None = None
        self._completed_jobs: list[str] = []
        self._pending_sync_fallback: list[ConsolidationJob] = []

    def _ensure_worker_started(self) -> bool:
        """Lazily attach the background worker task to the running event loop."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return False

        if self._queue is None:
            self._queue = asyncio.Queue()
        if self._worker_task is None or self._worker_task.done():
            self._worker_task = loop.create_task(
                self._worker_loop(),
                name="kitchen-concierge-async-memory-worker",
            )
        return True

    def enqueue_consolidation(
        self,
        *,
        user_id: str,
        raw_text: str,
        category: str = "cooking_note",
        household_id: str = "default_household",
        metadata: dict[str, Any] | None = None,
    ) -> tuple[str, str]:
        """Schedule memory consolidation asynchronously without blocking the caller.

        Returns:
            A ``(job_id, redacted_preview)`` tuple immediately.
        """
        job_id = f"memjob_{uuid.uuid4().hex[:10]}"
        redacted_preview = self._redactor.redact_text(raw_text)[:140]
        job = ConsolidationJob(
            job_id=job_id,
            app_name=self._settings.app_name,
            user_id=user_id,
            household_id=household_id,
            category=category,
            raw_text=raw_text,
            metadata=metadata or {},
        )

        if self._ensure_worker_started() and self._queue is not None:
            self._queue.put_nowait(job)
            logger.info(
                "async_memory_job_enqueued",
                job_id=job_id,
                category=category,
                user_id=user_id,
                queue_depth=self._queue.qsize(),
            )
        else:
            # No active event loop (e.g., synchronous unit invocation): process cleanly
            self._process_job_sync(job)
        return job_id, redacted_preview

    async def _worker_loop(self) -> None:
        """Continuously drain queued consolidation jobs off the main response path."""
        assert self._queue is not None
        while True:
            job = await self._queue.get()
            try:
                await asyncio.to_thread(self._process_job_sync, job)
            except Exception as exc:  # pragma: no cover - defensive worker guard
                logger.error(
                    "async_memory_job_failed",
                    job_id=job.job_id,
                    error=str(exc),
                )
            finally:
                self._queue.task_done()

    def _process_job_sync(self, job: ConsolidationJob) -> None:
        """Scrub PII, consolidate structured dietary/allergy facts, and store vector memory."""
        tracer = get_tracer("kitchen_concierge.memory")
        with tracer.start_as_current_span("memory.async_consolidate") as span:
            span.set_attribute("memory.job_id", job.job_id)
            span.set_attribute("memory.category", job.category)

            redacted_text = self._redactor.redact_text(job.raw_text)
            memory_id = self._memory_service.store_fact_sync(
                app_name=job.app_name,
                user_id=job.user_id,
                text=redacted_text,
                category=job.category,
                author="async_memory_consolidator",
                metadata={**job.metadata, "job_id": job.job_id},
            )

            discovered_allergens = self._extract_mentioned_allergens(redacted_text, job.category)
            if discovered_allergens:
                profile = self._pantry_repo.get_household_profile(job.household_id)
                merged_allergies = list(dict.fromkeys([*profile.allergies, *discovered_allergens]))
                if merged_allergies != profile.allergies:
                    updated = profile.model_copy(update={"allergies": merged_allergies})
                    self._pantry_repo.save_household_profile(updated)
                    span.set_attribute(
                        "memory.updated_allergens",
                        ",".join(a.value for a in discovered_allergens),
                    )

            self._completed_jobs.append(job.job_id)
            span.set_attribute("memory.stored_id", memory_id)
            logger.info(
                "async_memory_job_completed",
                job_id=job.job_id,
                memory_id=memory_id,
                category=job.category,
                discovered_allergens=[a.value for a in discovered_allergens],
            )

    @staticmethod
    def _extract_mentioned_allergens(text: str, category: str) -> list[AllergenType]:
        """Detect newly declared allergies so household safety constraints stay in sync."""
        if category != "allergy" and not _ALLERGY_CONTEXT_RE.search(text):
            return []
        lowered = text.lower()
        found: list[AllergenType] = []
        for allergen, keywords in _ALLERGEN_KEYWORDS.items():
            if any(kw in lowered for kw in keywords):
                found.append(allergen)
        return found

    async def flush(self, timeout_seconds: float = 5.0) -> None:
        """Wait for all queued background consolidation tasks to complete."""
        if self._queue is not None:
            await asyncio.wait_for(self._queue.join(), timeout=timeout_seconds)

    async def shutdown(self) -> None:
        """Flush pending work and cancel the background worker cleanly."""
        await self.flush()
        if self._worker_task is not None and not self._worker_task.done():
            self._worker_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._worker_task

    @property
    def completed_job_ids(self) -> list[str]:
        """Return IDs of completed background consolidation jobs."""
        return list(self._completed_jobs)


@lru_cache(maxsize=1)
def get_async_consolidator() -> AsyncMemoryConsolidator:
    """Return the singleton background memory consolidator."""
    return AsyncMemoryConsolidator()
