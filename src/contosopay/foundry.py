"""Single place to build Foundry clients + retry policy for rate limits (429)."""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable
from typing import TypeVar

from .config import Settings, get_settings

log = logging.getLogger(__name__)
T = TypeVar("T")


def credential(settings: Settings | None = None):
    """DefaultAzureCredential: Azure CLI locally, managed identity in Azure.

    Locally the managed-identity probe (IMDS) can hang outside Azure VMs → excluded by config.
    """
    from azure.identity import DefaultAzureCredential

    s = settings or get_settings()
    return DefaultAzureCredential(exclude_managed_identity_credential=s.azure_exclude_managed_identity)


def project_client(settings: Settings | None = None):
    from azure.ai.projects import AIProjectClient

    s = settings or get_settings()
    s.require("foundry_project_endpoint")
    # allow_preview=True: Foundry workflows (WorkflowAgentDefinition) are a preview feature; without it the
    # service answers "Invalid workflow definition" (header Foundry-Features not sent).
    return AIProjectClient(endpoint=s.foundry_project_endpoint, credential=credential(s), allow_preview=True)


def is_rate_limited(exc: BaseException) -> bool:
    status = getattr(exc, "status_code", None) or getattr(getattr(exc, "response", None), "status_code", None)
    return status == 429 or "rate_limit" in str(exc).lower()


def retry_after_seconds(exc: BaseException) -> float | None:
    headers = getattr(getattr(exc, "response", None), "headers", None) or {}
    value = headers.get("retry-after") if hasattr(headers, "get") else None
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None


def with_retry(
    fn: Callable[[], T], *, max_retries: int = 4, base_delay: float = 1.0, sleep: Callable[[float], None] = time.sleep
) -> T:
    """Call fn, retrying on 429 with exponential backoff + jitter, honoring Retry-After."""
    attempt = 0
    while True:
        try:
            return fn()
        except Exception as exc:
            if not is_rate_limited(exc) or attempt >= max_retries:
                raise
            delay = retry_after_seconds(exc) or base_delay * (2**attempt) + random.uniform(0, base_delay)  # noqa: S311
            log.warning("Rate limited (429), retry %d/%d in %.1fs", attempt + 1, max_retries, delay)
            sleep(delay)
            attempt += 1
