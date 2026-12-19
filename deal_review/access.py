"""Synthetic entitlement store: membership-scoped lookup before evidence selection.

Adapted from the membership JOIN pattern in D33Ai/lease-evidence-retrieval
(retrieval.py, blob 698a4bdce38c9bd56a08f870b913cfeab92d2544).
All records, including financial periods and signed clauses, share a deal ACL.
"""
from contextlib import closing, contextmanager
from dataclasses import dataclass
import os
from pathlib import Path
import sqlite3
import tempfile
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

SCHEMA_VERSION = 1
BUSY_TIMEOUT_SECONDS = 0.25

SCHEMA = """
PRAGMA foreign_keys = ON;
BEGIN IMMEDIATE;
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
PRAGMA user_version = 1;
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


class EntitlementUnavailable(RuntimeError):
    """The policy store failed; never fall back to fixture grants."""


def _seed(db):
    """Initialize an empty database in a single transaction."""
    db.executescript(SCHEMA)
    with db:
        db.executemany("INSERT INTO enrollment VALUES (?, ?)", ENROLLMENTS.items())
        db.executemany("INSERT INTO deal VALUES (?, ?, ?)",
                       [(t, d, i) for i, (t, d) in enumerate(RECORDS)])
        db.executemany("INSERT INTO membership VALUES (?, ?, ?)", [
            (p, ENROLLMENTS[p], d) for p, ids in GRANTS.items() for d in ids
        ])


def initialize_database(path: str | Path) -> None:
    """Explicit synthetic bootstrap. Atomically publish once; never reseed.

    The parent must exist and be a trusted, private directory on a local disk.
    Build in the same directory, close the complete DB, then link without replacing
    any existing entry (including when another initializer wins the race).
    """
    target = Path(path).absolute()
    if target.exists() or target.is_symlink():
        raise FileExistsError("Entitlement database already exists")
    fd, temporary = tempfile.mkstemp(prefix=".entitlements-", suffix=".sqlite3",
                                     dir=target.parent)
    os.close(fd)  # mkstemp creates a private 0600 file
    try:
        with closing(sqlite3.connect(temporary)) as db:
            _seed(db)
        os.link(temporary, target)
    finally:
        Path(temporary).unlink(missing_ok=True)


class AccessStore:
    """Synthetic policy store; an explicit file path shares committed grants.

    Memory mode retains the original isolated demo behavior. File mode never
    creates, initializes or caches authorization state. Every operation opens a
    fresh connection, so the next lookup observes committed revocations even
    when made by another process. A successful lookup authorizes that request;
    revocation does not cancel already-authorized, in-flight work.
    """

    def __init__(self, database: str | Path | None = None):
        self._lock = RLock()
        self._records = dict(RECORDS)
        self._closed = False
        self._uri = None
        self._db = None
        if database is None:
            self._db = sqlite3.connect(":memory:", check_same_thread=False)
            try:
                _seed(self._db)
            except Exception:
                self._db.close()
                raise
        else:
            # File URI encoding prevents special path characters from changing
            # connection parameters. mode=rw refuses to create a missing file.
            if not str(database).strip() or str(database) == ":memory:":
                raise ValueError("A persistent database file path is required")
            self._uri = Path(database).absolute().as_uri() + "?mode=rw"

    @contextmanager
    def _connection(self):
        with self._lock:
            if self._closed:
                raise EntitlementUnavailable("Entitlement store unavailable")
            try:
                if self._uri is None:
                    with self._db:
                        yield self._db
                else:
                    with closing(sqlite3.connect(
                        self._uri, uri=True, timeout=BUSY_TIMEOUT_SECONDS
                    )) as db, db:
                        db.execute("PRAGMA foreign_keys = ON")
                        if db.execute("PRAGMA user_version").fetchone() != (SCHEMA_VERSION,):
                            raise EntitlementUnavailable("Entitlement store unavailable")
                        yield db
            except sqlite3.Error:
                # Roll back any failed mutation and suppress DB/path/SQL details.
                raise EntitlementUnavailable("Entitlement store unavailable") from None

    def _materialize(self, rows):
        try:
            return [EntitledDeal(d, self._records[t, d]) for t, d in rows]
        except KeyError:
            # A policy row that has no matching immutable record is inconsistent.
            raise EntitlementUnavailable("Entitlement store unavailable") from None

    def catalog(self, principal: str) -> list[dict]:
        with self._connection() as db:
            rows = db.execute(VISIBLE + " ORDER BY d.ordinal", (principal,)).fetchall()
            return [{"id": item.deal_id, "name": item.record.name, "sector": item.record.sector,
                     "as_of": [p.date for p in item.record.periods]}
                    for item in self._materialize(rows)]

    def load(self, principal: str, deal_id: str) -> EntitledDeal:
        with self._connection() as db:
            rows = db.execute(VISIBLE + " AND d.deal_id = ?", (principal, deal_id)).fetchall()
            if len(rows) != 1:
                # Denied and nonexistent deal IDs are intentionally indistinguishable.
                raise LookupError("Unknown deal or date")
            return self._materialize(rows)[0]

    def revoke(self, principal: str, deal_id: str) -> None:
        """Trusted internal policy mutation; return only after the DB commits."""
        with self._connection() as db:
            db.execute("""
                DELETE FROM membership WHERE principal = ? AND deal_id = ?
                AND tenant = (SELECT tenant FROM enrollment WHERE principal = ?)
            """, (principal, deal_id, principal))

    def close(self):
        with self._lock:
            if not self._closed:
                if self._db is not None:
                    self._db.close()
                self._closed = True
