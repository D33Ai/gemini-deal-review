"""Entirely fictional loans, signed extracts, drafts and annual dollar figures.

Each signed record replaces the prior text of that section on its effective date.
IDs are synthetic document references, never customer or cloud identifiers.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Period:
    date: str
    noi: int
    debt: int


@dataclass(frozen=True)
class Clause:
    id: str
    section: str
    effective: str
    text: str
    signed: bool = True


@dataclass(frozen=True)
class Deal:
    name: str
    sector: str
    periods: tuple[Period, ...]
    clauses: tuple[Clause, ...]


DEALS = {
    "alder": Deal(
        "Alder Court", "Multifamily",
        (
            Period("2026-03-31", 1_240_000, 1_000_000),
            Period("2026-06-30", 1_240_000, 1_000_000),
            Period("2026-09-30", 1_380_000, 1_000_000),
        ),
        (
            Clause("AC-01", "coverage", "2025-12-01", "The minimum DSCR is 1.20x."),
            Clause("AC-02", "reporting", "2026-01-01", "Report debt service coverage quarterly."),
            Clause("AC-03", "coverage", "2026-06-30",
                   "The minimum debt service coverage ratio is 1.30x."),
            Clause("AC-04", "coverage", "2026-09-01", "The minimum DSCR is 1.50x.", False),
            Clause("AC-05", "reserve", "2026-02-01", "The reserve requirement is 1.45x monthly rent."),
        ),
    ),
    "quarry": Deal(
        "Quarry Row", "Industrial",
        (
            Period("2026-03-31", 1_000_000, 800_000),
            Period("2026-06-30", 999_999, 800_000),
            Period("2026-09-30", 1_020_000, 800_000),
        ),
        (
            Clause("QR-01", "pricing", "2025-09-15", "The rate steps up by 1.50 percentage points."),
            Clause("QR-02", "coverage", "2025-09-15", "Borrower must maintain a DSCR of at least 1.25x."),
            Clause("QR-03", "coverage", "2026-07-01", "The minimum DSCR is 1.20x.", False),
        ),
    ),
    "tide": Deal(
        "Tide Market", "Retail",
        (Period("2026-03-31", 880_000, 700_000), Period("2026-06-30", 880_000, 700_000)),
        (
            Clause("TM-01", "coverage", "2026-01-01", "The minimum DSCR is 1.10x.", False),
            Clause("TM-02", "reporting", "2026-01-01", "The previous DSCR was 1.52x."),
            Clause("TM-03", "coverage", "2026-05-01", "The minimum DSCR is 1.35x."),
        ),
    ),
    "linden": Deal(
        "Linden Point", "Office",
        (Period("2026-03-31", 680_000, 500_000), Period("2026-06-30", 680_000, 500_000)),
        (
            Clause("LP-01", "coverage", "2026-03-01", "The minimum DSCR is 1.15x."),
            Clause("LP-02", "coverage", "2026-03-01", "The minimum DSCR is 1.40x."),
            Clause("LP-03", "coverage", "2026-04-30", "The minimum DSCR is 1.35x."),
        ),
    ),
    "canopy": Deal(
        "Canopy Hall", "Hospitality",
        (Period("2026-03-31", 410_000, 0), Period("2026-06-30", 410_000, 325_000)),
        (
            Clause("CH-01", "coverage", "2026-01-01", "The minimum DSCR is 1.20x."),
            Clause("CH-02", "coverage", "2026-05-01",
                   "The minimum DSCR is 1.10x in summer and 1.35x in winter."),
        ),
    ),
}
