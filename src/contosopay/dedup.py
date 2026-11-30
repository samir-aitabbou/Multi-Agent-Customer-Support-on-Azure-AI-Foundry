"""Duplicate-ticket detection with embeddings + cosine similarity (manual RAG technique).

"Has this problem already been reported?" → if a new ticket is very close to a recent one,
the API returns the related ticket ids so the support team can group them.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass

Embedder = Callable[[Sequence[str]], list[list[float]]]


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    if len(a) != len(b):
        raise ValueError("Vectors must have the same dimension")
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return 0.0 if na == 0 or nb == 0 else dot / (na * nb)


@dataclass
class TicketIndex:
    """Small in-memory vector index (production: Azure AI Search vector index)."""

    embed: Embedder
    threshold: float = 0.88

    def __post_init__(self) -> None:
        self._ids: list[str] = []
        self._vectors: list[list[float]] = []

    def __len__(self) -> int:
        return len(self._ids)

    def add(self, ticket_id: str, text: str) -> None:
        self._ids.append(ticket_id)
        self._vectors.append(self.embed([text])[0])

    def similar(self, text: str, top_k: int = 3) -> list[tuple[str, float]]:
        if not self._ids:
            return []
        query = self.embed([text])[0]
        scored = [(tid, cosine(query, vec)) for tid, vec in zip(self._ids, self._vectors, strict=True)]
        scored.sort(key=lambda t: t[1], reverse=True)
        return [(tid, round(score, 4)) for tid, score in scored[:top_k] if score >= self.threshold]


def foundry_embedder(openai_client, model: str) -> Embedder:
    """Embedder backed by a Foundry embedding deployment (OpenAI-compatible client)."""

    def _embed(texts: Sequence[str]) -> list[list[float]]:
        resp = openai_client.embeddings.create(model=model, input=list(texts))
        return [d.embedding for d in resp.data]

    return _embed
