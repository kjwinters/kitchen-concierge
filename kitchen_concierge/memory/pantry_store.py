"""Persistent pantry, household profile, grocery order, and audit trail store.

Runs on local SQLite out of the box (``STORAGE_BACKEND=sqlite``) and seamlessly
switches to Google Cloud Firestore (``STORAGE_BACKEND=firestore``) when deployed
on Google Cloud.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from kitchen_concierge.config.settings import AppSettings, get_settings
from kitchen_concierge.schemas.models import (
    AllergenType,
    DietaryRestriction,
    HouseholdProfile,
    PantryItem,
)

DEFAULT_STARTER_PANTRY: tuple[PantryItem, ...] = (
    PantryItem(name="chicken breast", quantity=500, unit="g", category="protein", expires_in_days=2),
    PantryItem(name="eggs", quantity=8, unit="count", category="protein", expires_in_days=9, allergens=[AllergenType.EGGS]),
    PantryItem(name="baby spinach", quantity=150, unit="g", category="produce", expires_in_days=2),
    PantryItem(name="cherry tomatoes", quantity=250, unit="g", category="produce", expires_in_days=3),
    PantryItem(name="garlic", quantity=6, unit="cloves", category="produce", expires_in_days=14),
    PantryItem(name="lemon", quantity=2, unit="count", category="produce", expires_in_days=6),
    PantryItem(name="spaghetti", quantity=400, unit="g", category="grain", expires_in_days=180, allergens=[AllergenType.WHEAT_GLUTEN]),
    PantryItem(name="jasmine rice", quantity=600, unit="g", category="grain", expires_in_days=300),
    PantryItem(name="chickpeas", quantity=400, unit="g", category="pantry", expires_in_days=365),
    PantryItem(name="olive oil", quantity=500, unit="ml", category="pantry", expires_in_days=240),
    PantryItem(name="soy sauce", quantity=250, unit="ml", category="pantry", expires_in_days=365, allergens=[AllergenType.SOY, AllergenType.WHEAT_GLUTEN]),
    PantryItem(name="greek yogurt", quantity=300, unit="g", category="dairy", expires_in_days=4, allergens=[AllergenType.DAIRY]),
    PantryItem(name="parmesan cheese", quantity=120, unit="g", category="dairy", expires_in_days=18, allergens=[AllergenType.DAIRY]),
    PantryItem(name="black beans", quantity=400, unit="g", category="pantry", expires_in_days=365),
    PantryItem(name="corn tortillas", quantity=10, unit="count", category="grain", expires_in_days=7),
    PantryItem(name="avocado", quantity=2, unit="count", category="produce", expires_in_days=1),
    PantryItem(name="bell pepper", quantity=2, unit="count", category="produce", expires_in_days=4),
    PantryItem(name="onion", quantity=2, unit="count", category="produce", expires_in_days=12),
    PantryItem(name="expired milk", quantity=200, unit="ml", category="dairy", expires_in_days=-2, allergens=[AllergenType.DAIRY]),
)

DEFAULT_HOUSEHOLD_PROFILE = HouseholdProfile(
    household_id="default_household",
    allergies=[AllergenType.PEANUTS, AllergenType.SHELLFISH],
    dietary_restrictions=[DietaryRestriction.HIGH_PROTEIN],
    disliked_ingredients=["anchovies"],
    default_servings=2,
    max_weeknight_minutes=30,
    preferred_cuisines=["mediterranean", "italian", "mexican", "asian"],
)


class PantryRepository:
    """Dual-backend persistent repository (SQLite locally, Firestore on GCP)."""

    def __init__(
        self,
        settings: AppSettings | None = None,
        *,
        db_path: str | Path | None = None,
        firestore_client: Any | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._backend = self._settings.storage_backend
        self._firestore_client = firestore_client
        self._db_path = Path(db_path or self._settings.pantry_db_path)

        if self._backend == "sqlite":
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            self._init_sqlite_schema()
            self._seed_if_empty("default_household")

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _get_firestore(self) -> Any:
        if self._firestore_client is None:
            from google.cloud import firestore

            self._firestore_client = firestore.Client(project=self._settings.google_cloud_project)
        return self._firestore_client

    def _init_sqlite_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS pantry_items (
                    household_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    quantity REAL NOT NULL,
                    unit TEXT NOT NULL,
                    category TEXT NOT NULL,
                    expires_in_days INTEGER,
                    allergens_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (household_id, name)
                );

                CREATE TABLE IF NOT EXISTS household_profiles (
                    household_id TEXT PRIMARY KEY,
                    profile_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS grocery_orders (
                    order_id TEXT PRIMARY KEY,
                    household_id TEXT NOT NULL,
                    vendor TEXT NOT NULL,
                    items_json TEXT NOT NULL,
                    estimated_total_usd REAL NOT NULL,
                    delivery_window TEXT NOT NULL,
                    delivery_notes TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS tool_audit_log (
                    audit_id TEXT PRIMARY KEY,
                    invocation_id TEXT,
                    function_call_id TEXT,
                    agent_name TEXT,
                    tool_name TEXT,
                    phase TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    def _seed_if_empty(self, household_id: str) -> None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM pantry_items WHERE household_id = ?",
                (household_id,),
            ).fetchone()
            if row and row["cnt"] == 0:
                now = datetime.now(UTC).isoformat()
                for item in DEFAULT_STARTER_PANTRY:
                    conn.execute(
                        """
                        INSERT INTO pantry_items
                        (household_id, name, quantity, unit, category, expires_in_days, allergens_json, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            household_id,
                            item.name,
                            item.quantity,
                            item.unit,
                            item.category,
                            item.expires_in_days,
                            json.dumps([a.value for a in item.allergens]),
                            now,
                        ),
                    )
                conn.execute(
                    """
                    INSERT OR IGNORE INTO household_profiles (household_id, profile_json, updated_at)
                    VALUES (?, ?, ?)
                    """,
                    (
                        household_id,
                        DEFAULT_HOUSEHOLD_PROFILE.model_dump_json(),
                        now,
                    ),
                )

    def get_household_profile(self, household_id: str = "default_household") -> HouseholdProfile:
        """Load the persistent household profile (allergies, dietary rules, preferences)."""
        if self._backend == "firestore":
            doc = self._get_firestore().collection("households").document(household_id).get()
            if doc.exists:
                return HouseholdProfile.model_validate(doc.to_dict())
            return DEFAULT_HOUSEHOLD_PROFILE.model_copy(update={"household_id": household_id})

        with self._connect() as conn:
            row = conn.execute(
                "SELECT profile_json FROM household_profiles WHERE household_id = ?",
                (household_id,),
            ).fetchone()
            if row:
                return HouseholdProfile.model_validate_json(row["profile_json"])
        return DEFAULT_HOUSEHOLD_PROFILE.model_copy(update={"household_id": household_id})

    def save_household_profile(self, profile: HouseholdProfile) -> HouseholdProfile:
        """Persist updated household dietary constraints and allergies."""
        now = datetime.now(UTC).isoformat()
        if self._backend == "firestore":
            self._get_firestore().collection("households").document(profile.household_id).set(
                profile.model_dump(mode="json")
            )
            return profile

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO household_profiles (household_id, profile_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(household_id) DO UPDATE SET
                    profile_json = excluded.profile_json,
                    updated_at = excluded.updated_at
                """,
                (profile.household_id, profile.model_dump_json(), now),
            )
        return profile

    def list_pantry_items(
        self,
        household_id: str = "default_household",
        *,
        category_filter: str | None = None,
        expiring_within_days: int | None = None,
        include_expired: bool = False,
    ) -> list[PantryItem]:
        """Query pantry items with optional category and expiration filters."""
        if self._backend == "firestore":
            docs = (
                self._get_firestore()
                .collection("households")
                .document(household_id)
                .collection("pantry_items")
                .stream()
            )
            items = [PantryItem.model_validate(d.to_dict()) for d in docs]
        else:
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT * FROM pantry_items WHERE household_id = ? ORDER BY expires_in_days ASC, name ASC",
                    (household_id,),
                ).fetchall()
            items = [
                PantryItem(
                    name=row["name"],
                    quantity=row["quantity"],
                    unit=row["unit"],
                    category=row["category"],
                    expires_in_days=row["expires_in_days"],
                    allergens=[AllergenType(a) for a in json.loads(row["allergens_json"])],
                )
                for row in rows
            ]

        filtered: list[PantryItem] = []
        for item in items:
            if item.quantity <= 0:
                continue
            if not include_expired and item.expires_in_days is not None and item.expires_in_days < 0:
                continue
            if category_filter and item.category.lower() != category_filter.lower():
                continue
            if expiring_within_days is not None and (
                item.expires_in_days is None
                or item.expires_in_days < 0
                or item.expires_in_days > expiring_within_days
            ):
                continue
            filtered.append(item)
        return filtered

    def upsert_pantry_item(
        self,
        item: PantryItem,
        *,
        household_id: str = "default_household",
    ) -> tuple[str, PantryItem]:
        """Insert a new ingredient or increment quantity if it already exists."""
        now = datetime.now(UTC).isoformat()
        existing = self.get_pantry_item(item.name, household_id=household_id)
        if existing:
            merged = existing.model_copy(
                update={
                    "quantity": round(existing.quantity + item.quantity, 3),
                    "unit": item.unit,
                    "category": item.category,
                    "expires_in_days": item.expires_in_days,
                    "allergens": list({*existing.allergens, *item.allergens}),
                }
            )
            action = "restocked"
        else:
            merged = item
            action = "added"

        if self._backend == "firestore":
            (
                self._get_firestore()
                .collection("households")
                .document(household_id)
                .collection("pantry_items")
                .document(merged.name)
                .set(merged.model_dump(mode="json"))
            )
            return action, merged

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO pantry_items
                (household_id, name, quantity, unit, category, expires_in_days, allergens_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(household_id, name) DO UPDATE SET
                    quantity = excluded.quantity,
                    unit = excluded.unit,
                    category = excluded.category,
                    expires_in_days = excluded.expires_in_days,
                    allergens_json = excluded.allergens_json,
                    updated_at = excluded.updated_at
                """,
                (
                    household_id,
                    merged.name,
                    merged.quantity,
                    merged.unit,
                    merged.category,
                    merged.expires_in_days,
                    json.dumps([a.value for a in merged.allergens]),
                    now,
                ),
            )
        return action, merged

    def get_pantry_item(
        self,
        name: str,
        *,
        household_id: str = "default_household",
    ) -> PantryItem | None:
        """Fetch a single pantry item by canonical name."""
        canonical = name.strip().lower()
        if self._backend == "firestore":
            doc = (
                self._get_firestore()
                .collection("households")
                .document(household_id)
                .collection("pantry_items")
                .document(canonical)
                .get()
            )
            return PantryItem.model_validate(doc.to_dict()) if doc.exists else None

        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM pantry_items WHERE household_id = ? AND name = ?",
                (household_id, canonical),
            ).fetchone()
            if not row:
                return None
            return PantryItem(
                name=row["name"],
                quantity=row["quantity"],
                unit=row["unit"],
                category=row["category"],
                expires_in_days=row["expires_in_days"],
                allergens=[AllergenType(a) for a in json.loads(row["allergens_json"])],
            )

    def deduct_item(
        self,
        name: str,
        quantity_used: float,
        *,
        household_id: str = "default_household",
    ) -> dict[str, object] | None:
        """Deduct quantity from a pantry item; returns remaining summary or None if missing."""
        existing = self.get_pantry_item(name, household_id=household_id)
        if not existing:
            return None

        remaining = max(0.0, round(existing.quantity - quantity_used, 3))
        now = datetime.now(UTC).isoformat()

        if self._backend == "firestore":
            ref = (
                self._get_firestore()
                .collection("households")
                .document(household_id)
                .collection("pantry_items")
                .document(existing.name)
            )
            if remaining <= 0:
                ref.delete()
            else:
                ref.update({"quantity": remaining})
        else:
            with self._connect() as conn:
                if remaining <= 0:
                    conn.execute(
                        "DELETE FROM pantry_items WHERE household_id = ? AND name = ?",
                        (household_id, existing.name),
                    )
                else:
                    conn.execute(
                        "UPDATE pantry_items SET quantity = ?, updated_at = ? WHERE household_id = ? AND name = ?",
                        (remaining, now, household_id, existing.name),
                    )

        return {
            "name": existing.name,
            "previous_quantity": existing.quantity,
            "deducted": quantity_used,
            "remaining_quantity": remaining,
            "unit": existing.unit,
            "depleted": remaining <= 0,
        }

    def remove_expired_items(self, household_id: str = "default_household") -> list[str]:
        """Delete all expired items (expires_in_days < 0) and return their names."""
        expired = [
            item
            for item in self.list_pantry_items(household_id, include_expired=True)
            if item.expires_in_days is not None and item.expires_in_days < 0
        ]
        removed_names = [item.name for item in expired]
        if not removed_names:
            return []

        if self._backend == "firestore":
            pantry_ref = (
                self._get_firestore()
                .collection("households")
                .document(household_id)
                .collection("pantry_items")
            )
            for name in removed_names:
                pantry_ref.document(name).delete()
            return removed_names

        with self._connect() as conn:
            conn.execute(
                "DELETE FROM pantry_items WHERE household_id = ? AND expires_in_days < 0",
                (household_id,),
            )
        return removed_names

    def record_grocery_order(
        self,
        *,
        household_id: str,
        vendor: str,
        items: list[dict[str, Any]],
        estimated_total_usd: float,
        delivery_window: str,
        delivery_notes: str,
    ) -> str:
        """Persist a confirmed grocery delivery order and return its order ID."""
        order_id = f"ord_{uuid.uuid4().hex[:10]}"
        now = datetime.now(UTC).isoformat()

        if self._backend == "firestore":
            self._get_firestore().collection("grocery_orders").document(order_id).set(
                {
                    "order_id": order_id,
                    "household_id": household_id,
                    "vendor": vendor,
                    "items": items,
                    "estimated_total_usd": estimated_total_usd,
                    "delivery_window": delivery_window,
                    "delivery_notes": delivery_notes,
                    "status": "submitted",
                    "created_at": now,
                }
            )
            return order_id

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO grocery_orders
                (order_id, household_id, vendor, items_json, estimated_total_usd, delivery_window, delivery_notes, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    order_id,
                    household_id,
                    vendor,
                    json.dumps(items),
                    estimated_total_usd,
                    delivery_window,
                    delivery_notes,
                    "submitted",
                    now,
                ),
            )
        return order_id

    def record_audit_event(
        self,
        *,
        invocation_id: str | None,
        function_call_id: str | None,
        agent_name: str | None,
        tool_name: str | None,
        phase: str,
        payload: dict[str, Any],
    ) -> str:
        """Persist a PII-redacted intent or outcome audit record."""
        audit_id = f"aud_{uuid.uuid4().hex[:12]}"
        now = datetime.now(UTC).isoformat()
        if self._backend == "firestore":
            self._get_firestore().collection("tool_audit_log").document(audit_id).set(
                {
                    "audit_id": audit_id,
                    "invocation_id": invocation_id,
                    "function_call_id": function_call_id,
                    "agent_name": agent_name,
                    "tool_name": tool_name,
                    "phase": phase,
                    "payload": payload,
                    "created_at": now,
                }
            )
            return audit_id

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO tool_audit_log
                (audit_id, invocation_id, function_call_id, agent_name, tool_name, phase, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    audit_id,
                    invocation_id,
                    function_call_id,
                    agent_name,
                    tool_name,
                    phase,
                    json.dumps(payload),
                    now,
                ),
            )
        return audit_id

    def list_audit_events(self, limit: int = 50) -> list[dict[str, Any]]:
        """Retrieve recent intent/outcome audit records for verification and inspection."""
        if self._backend == "firestore":
            docs = self._get_firestore().collection("tool_audit_log").limit(limit).stream()
            return [d.to_dict() for d in docs]

        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM tool_audit_log ORDER BY rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            {
                "audit_id": r["audit_id"],
                "invocation_id": r["invocation_id"],
                "function_call_id": r["function_call_id"],
                "agent_name": r["agent_name"],
                "tool_name": r["tool_name"],
                "phase": r["phase"],
                "payload": json.loads(r["payload_json"]),
                "created_at": r["created_at"],
            }
            for r in rows
        ]


@lru_cache(maxsize=1)
def get_pantry_repository() -> PantryRepository:
    """Return the singleton persistent pantry repository."""
    return PantryRepository(settings=get_settings())
