"""Human approval of refund requests (human-in-the-loop for money).

Agents can only CREATE refund requests (status pending_approval) through the Billing API.
A human approves or rejects them through the support API, which calls the tools service with a
separate approver key that agents never see.
"""

from __future__ import annotations

import httpx


class ApprovalClient:
    def __init__(self, base_url: str, approver_key: str, client: httpx.Client | None = None):
        self.base_url = base_url.rstrip("/")
        self.headers = {"x-approver-key": approver_key}
        self.http = client or httpx.Client(timeout=15)

    def pending(self) -> list[dict]:
        r = self.http.get(f"{self.base_url}/refunds", params={"status": "pending_approval"}, headers=self.headers)
        r.raise_for_status()
        return r.json()

    def decide(self, refund_id: str, approve: bool, approver: str) -> dict:
        r = self.http.post(
            f"{self.base_url}/refunds/{refund_id}/decision",
            json={"approve": approve, "approver": approver},
            headers=self.headers,
        )
        r.raise_for_status()
        return r.json()
