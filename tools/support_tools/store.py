"""In-memory data store loaded from the fictional datasets in data/.

Production note: replace with a real database (e.g. Azure Cosmos DB / SQL). The store
interface below is what the API depends on, so swapping the backend does not touch routes.
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

_PACKAGED_DATA = Path(__file__).resolve().parent / "data"  # bundled copy (App Service deployment)
DEFAULT_DATA_DIR = _PACKAGED_DATA if _PACKAGED_DATA.exists() else Path(__file__).resolve().parents[2] / "data"


def _load(data_dir: Path, name: str) -> list[dict]:
    return json.loads((data_dir / name).read_text(encoding="utf-8"))


@dataclass
class Store:
    customers: dict[str, dict]
    invoices: dict[str, dict]
    charges: list[dict]
    incidents: list[dict]
    refunds: dict[str, dict] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @classmethod
    def from_dir(cls, data_dir: Path | None = None) -> Store:
        data_dir = Path(data_dir or os.getenv("SUPPORT_DATA_DIR") or DEFAULT_DATA_DIR)
        return cls(
            customers={c["customer_id"]: c for c in _load(data_dir, "customers.json")},
            invoices={i["invoice_id"]: i for i in _load(data_dir, "invoices.json")},
            charges=_load(data_dir, "charges.json"),
            incidents=_load(data_dir, "incidents.json"),
        )

    # ── Billing ────────────────────────────────────────────────────
    def get_customer(self, customer_id: str) -> dict | None:
        return self.customers.get(customer_id)

    def get_invoice(self, invoice_id: str) -> dict | None:
        return self.invoices.get(invoice_id)

    def list_charges(self, customer_id: str) -> list[dict]:
        return [c for c in self.charges if c["customer_id"] == customer_id]

    def find_duplicate_charges(self, customer_id: str) -> list[dict]:
        """Groups of >1 charge for the same invoice and the same amount (billing policy)."""
        groups: dict[tuple[str, float], list[dict]] = {}
        for ch in self.list_charges(customer_id):
            groups.setdefault((ch["invoice_id"], ch["amount"]), []).append(ch)
        return [
            {"invoice_id": inv, "amount": amount, "charge_ids": [c["charge_id"] for c in chs]}
            for (inv, amount), chs in groups.items()
            if len(chs) > 1
        ]

    def create_refund_request(self, customer_id: str, charge_id: str, reason: str) -> dict:
        charge = next((c for c in self.charges if c["charge_id"] == charge_id), None)
        if charge is None or charge["customer_id"] != customer_id:
            raise ValueError(f"Charge {charge_id} not found for customer {customer_id}")
        with self._lock:
            existing = next(
                (r for r in self.refunds.values() if r["charge_id"] == charge_id and r["status"] != "rejected"),
                None,
            )
            if existing:
                return existing  # idempotent: one open request per charge
            refund_id = f"RF-{uuid.uuid4().hex[:8].upper()}"
            refund = {
                "refund_id": refund_id,
                "customer_id": customer_id,
                "charge_id": charge_id,
                "invoice_id": charge["invoice_id"],
                "amount": charge["amount"],
                "reason": reason,
                "status": "pending_approval",
                "created_at": datetime.now(UTC).isoformat(),
                "decided_by": None,
            }
            self.refunds[refund_id] = refund
            return refund

    def list_refunds(self, status: str | None = None) -> list[dict]:
        return [r for r in self.refunds.values() if status is None or r["status"] == status]

    def decide_refund(self, refund_id: str, approve: bool, approver: str) -> dict:
        with self._lock:
            refund = self.refunds.get(refund_id)
            if refund is None:
                raise KeyError(refund_id)
            if refund["status"] != "pending_approval":
                raise ValueError(f"Refund {refund_id} already {refund['status']}")
            refund["status"] = "approved" if approve else "rejected"
            refund["decided_by"] = approver
            refund["decided_at"] = datetime.now(UTC).isoformat()
            return refund

    # ── Incidents ──────────────────────────────────────────────────
    def list_incidents(self, service: str | None = None, active_only: bool = False) -> list[dict]:
        items = self.incidents
        if service:
            items = [i for i in items if i["service"] == service]
        if active_only:
            items = [i for i in items if i["status"] != "resolved"]
        return items
