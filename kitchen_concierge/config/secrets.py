"""Secure secret retrieval with Google Cloud Secret Manager and local env fallback.

All API keys and database credentials are injected dynamically at runtime rather
than hardcoded in source code or Terraform files.
"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Any

from kitchen_concierge.config.settings import AppSettings, get_settings


class SecretRetrievalError(RuntimeError):
    """Raised when a required secret cannot be retrieved from the configured backend."""


class SecretManagerProvider:
    """Fetches secrets from Google Cloud Secret Manager or environment variables.

    In production (`SECRET_BACKEND=gcp_secret_manager`), secrets are retrieved
    from Google Cloud Secret Manager using Application Default Credentials and
    cached in memory for the lifetime of the process. In local development
    (`SECRET_BACKEND=env`), values are read from process environment variables.
    """

    def __init__(
        self,
        settings: AppSettings | None = None,
        gcp_client: Any | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._gcp_client = gcp_client
        self._cache: dict[str, str] = {}

    def _get_gcp_client(self) -> Any:
        if self._gcp_client is None:
            from google.cloud import secretmanager

            self._gcp_client = secretmanager.SecretManagerServiceClient()
        return self._gcp_client

    def get_secret(
        self,
        secret_id: str,
        *,
        env_var: str,
        version: str = "latest",
        required: bool = False,
        default: str | None = None,
    ) -> str | None:
        """Retrieve a secret value securely without logging its contents.

        Args:
            secret_id: Secret Manager secret name (without project prefix).
            env_var: Corresponding environment variable name for local development.
            version: Secret Manager version alias or integer string.
            required: If True, raises :class:`SecretRetrievalError` when absent.
            default: Fallback value returned only when ``required`` is False.

        Returns:
            The resolved secret string, or ``default`` if optional and unavailable.
        """
        cache_key = f"{self._settings.secret_backend}:{secret_id}:{version}:{env_var}"
        if cache_key in self._cache:
            return self._cache[cache_key]

        value: str | None = None
        if self._settings.secret_backend == "gcp_secret_manager":
            value = self._fetch_from_gcp_secret_manager(secret_id=secret_id, version=version)

        # Allow environment variable injection (e.g., Cloud Run secret env mounts or local .env)
        if not value:
            value = os.getenv(env_var)

        if value:
            self._cache[cache_key] = value
            return value

        if required:
            raise SecretRetrievalError(
                f"Required secret '{secret_id}' (env fallback '{env_var}') could not be resolved "
                f"using backend '{self._settings.secret_backend}'."
            )
        return default

    def _fetch_from_gcp_secret_manager(self, *, secret_id: str, version: str) -> str | None:
        project_id = self._settings.google_cloud_project
        if not project_id:
            raise SecretRetrievalError(
                "GOOGLE_CLOUD_PROJECT must be set when SECRET_BACKEND=gcp_secret_manager."
            )

        resource_name = f"projects/{project_id}/secrets/{secret_id}/versions/{version}"
        try:
            client = self._get_gcp_client()
            response = client.access_secret_version(request={"name": resource_name})
            return response.payload.data.decode("utf-8").strip()
        except Exception as exc:  # pragma: no cover - verified via mocked client tests
            raise SecretRetrievalError(
                f"Failed to access Google Cloud Secret Manager resource '{resource_name}': {exc}"
            ) from exc

    def ensure_genai_credentials(self) -> None:
        """Hydrate ``GOOGLE_API_KEY`` from Secret Manager when not using Vertex AI ADC."""
        if self._settings.google_genai_use_vertexai:
            return
        if os.getenv("GOOGLE_API_KEY"):
            return
        api_key = self.get_secret(
            self._settings.gemini_api_key_secret_name,
            env_var="GOOGLE_API_KEY",
            required=False,
        )
        if api_key:
            os.environ["GOOGLE_API_KEY"] = api_key

    def get_grocery_api_key(self) -> str | None:
        """Return the grocery provider API key, or None when running in local mock mode."""
        return self.get_secret(
            self._settings.grocery_api_key_secret_name,
            env_var="GROCERY_API_KEY",
            required=False,
        )

    def get_session_db_url(self) -> str:
        """Return the ADK session database URL from Secret Manager or settings."""
        resolved = self.get_secret(
            self._settings.session_db_url_secret_name,
            env_var="SESSION_DB_URL",
            required=False,
            default=self._settings.session_db_url,
        )
        return resolved or self._settings.session_db_url

    def clear_cache(self) -> None:
        """Clear in-memory secret cache (useful for secret rotation and tests)."""
        self._cache.clear()


@lru_cache(maxsize=1)
def get_secret_provider() -> SecretManagerProvider:
    """Return a singleton secret provider bound to current settings."""
    return SecretManagerProvider(settings=get_settings())
