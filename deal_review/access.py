"""Synthetic entitlement store: membership-scoped lookup before evidence selection.

Adapted from the membership JOIN pattern in D33Ai/lease-evidence-retrieval
(retrieval.py, blob 698a4bdce38c9bd56a08f870b913cfeab92d2544).
All records, including financial periods and signed clauses, share a deal ACL.
"""
from dataclasses import dataclass
import sqlite3
from threading import RLock

from .fixtures import Clause, Deal, DEALS, Period

# The same external ID is deliberately reused by two tenants with different data.
RECORDS = {
    **{("north", key): deal for key, deal in DEALS.items()},
    ("south", "alder"): Deal(
        "South Alder", "Retail",
        (Period("2026-06-30", 1_800_000, 1_000_000),),
        (Clause("SA-01", "coverage", "2026-01-01", "The minimum DSCR is 1.60x."),),
    ),
    ("south", "cedar"): Deal(
        "South Cedar", "Industrial",
        (Period("2026-06-30", 930_000, 700_000),),
        (Clause("SC-01", "coverage", "2026-01-01", "The minimum DSCR is 1.40x."),),
    ),
}

# A principal is enrolled in exactly one tenant. No tenant or role comes from
# request JSON, query strings, unsigned headers, or evidence text.
ENROLLMENTS = {
    "north-full": "north", "north-limited": "north",
    "south-reviewer": "south", "north-empty": "north",
}
GRANTS = {
    # New fixtures require an explicit grant, even for the benchmark reviewer.
    "north-full": ("alder", "quarry", "tide", "linden", "canopy"),
    "north-limited": ("alder",),
    "south-reviewer": ("alder", "cedar"),
    "north-empty": (),
}

SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE enrollment (
    principal TEXT PRIMARY KEY, tenant TEXT NOT NULL,
    UNIQUE (principal, tenant)
);
CREATE TABLE deal (
    tenant TEXT NOT NULL, deal_id TEXT NOT NULL, ordinal INTEGER NOT NULL,
    PRIMARY KEY (tenant, deal_id)
);
CREATE TABLE membership (
    principal TEXT NOT NULL, tenant TEXT NOT NULL, deal_id TEXT NOT NULL,
    PRIMARY KEY (principal, tenant, deal_id),
    FOREIGN KEY (principal, tenant) REFERENCES enrollment(principal, tenant),
    FOREIGN KEY (tenant, deal_id) REFERENCES deal(tenant, deal_id)
);
"""

# Analogous to Lease Evidence Retrieval's reader/workspace/asset JOIN.
# Enrollment establishes tenant; the membership row establishes deal entitlement.
# No scores, metadata, financials or clauses are produced before this query.
VISIBLE = """
SELECT d.tenant, d.deal_id
FROM enrollment AS e
JOIN membership AS m ON m.principal = e.principal AND m.tenant = e.tenant
JOIN deal AS d ON d.tenant = m.tenant AND d.deal_id = m.deal_id
WHERE e.principal = ?
"""


@dataclass(frozen=True)
class EntitledDeal:
    deal_id: str
    record: Deal


class AccessStore:
    """Process-local reference store; not a durable multi-instance policy service."""

    def __init__(self):
        self._lock = RLock()
        self._db = sqlite3.connect(":memory:", check_same_thread=False)
        self._records = dict(RECORDS)
        self._db.executescript(SCHEMA)
        with self._db:
            self._db.executemany("INSERT INTO enrollment VALUES (?, ?)", ENROLLMENTS.items())
            self._db.executemany("INSERT INTO deal VALUES (?, ?, ?)",
                                 [(t, d, i) for i, (t, d) in enumerate(self._records)])
            self._db.executemany("INSERT INTO membership VALUES (?, ?, ?)", [
                (p, ENROLLMENTS[p], d) for p, ids in GRANTS.items() for d in ids
            ])

    def _materialize(self, rows):
        return [EntitledDeal(d, self._records[t, d]) for t, d in rows]

    def catalog(self, principal: str) -> list[dict]:
        with self._lock:
            rows = self._db.execute(VISIBLE + " ORDER BY d.ordinal", (principal,)).fetchall()
            return [{"id": item.deal_id, "name": item.record.name, "sector": item.record.sector,
                     "as_of": [p.date for p in item.record.periods]}
                    for item in self._materialize(rows)]

    def load(self, principal: str, deal_id: str) -> EntitledDeal:
        with self._lock:
            rows = self._db.execute(VISIBLE + " AND d.deal_id = ?", (principal, deal_id)).fetchall()
            if len(rows) != 1:
                # Denied and nonexistent deal IDs are intentionally indistinguishable.
                raise LookupError("Unknown deal or date")
            return self._materialize(rows)[0]

    def revoke(self, principal: str, deal_id: str) -> None:
        """Internal policy mutation for synthetic revocation tests; no HTTP endpoint."""
        with self._lock, self._db:
            self._db.execute("DELETE FROM membership WHERE principal = ? AND deal_id = ?",
                             (principal, deal_id))

    def close(self):
        with self._lock:
            self._db.close()
