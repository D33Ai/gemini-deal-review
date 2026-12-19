"""A signed evidence boundary around a replaceable source selector."""

from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
import re
from typing import Protocol
from uuid import uuid4

from .fixtures import Clause, DEALS, Deal
from .vertex import VertexError, VertexReviewer


QUESTION = (
    "Which signed clause specifies a single unconditional minimum debt service "
    "coverage ratio (DSCR) for this loan? Exclude other ratios, historical results "
    "and conditional floors. Return an empty citation if there is no such clause."
)
FLOOR = re.compile(
    r"(?:The minimum (?:debt service coverage ratio|DSCR) is |"
    r"Borrower must maintain a DSCR of at least )([0-9]\.[0-9]{2})x\.",
    re.IGNORECASE,
)


class Selector(Protocol):
    def select(self, question: str, evidence: list[dict[str, str]]) -> dict[str, str]: ...


class Baseline:
    """An intentionally narrow lexical control. It never calls a model."""

    def select(self, question, evidence):
        for item in evidence:
            if re.search(r"minimum (?:DSCR|debt service coverage)|DSCR of at least", item["text"], re.I):
                return {"source_id": item["id"], "quote": item["text"]}
        return {"source_id": "", "quote": ""}


def selector(mode: str) -> Selector:
    if mode == "offline":
        return Baseline()
    if mode == "vertex":
        return VertexReviewer.from_env()
    raise ValueError("APP_MODE must be offline or vertex")


def catalog() -> list[dict]:
    return [
        {"id": key, "name": deal.name, "sector": deal.sector,
         "as_of": [p.date for p in deal.periods]}
        for key, deal in DEALS.items()
    ]


def active_clauses(deal: Deal, day: str) -> list[Clause]:
    """Keep ties visible to policy. A later draft never cancels a signed term."""
    signed = [c for c in deal.clauses if c.signed and c.effective <= day]
    latest = {}
    for clause in signed:
        latest[clause.section] = max(latest.get(clause.section, ""), clause.effective)
    return [c for c in signed if c.effective == latest[c.section]]


def review(deal_id: str, as_of: str, reviewer: Selector, mode: str) -> dict:
    """Trusted offline evaluation entry point; never call this from an HTTP route."""
    deal = DEALS.get(deal_id)
    if deal is None:
        raise LookupError("Unknown deal")
    return review_deal(deal_id, deal, as_of, reviewer, mode)


def review_deal(deal_id: str, deal: Deal, as_of: str, reviewer: Selector, mode: str) -> dict:
    """Screen an already entitlement-checked immutable deal (or offline fixture)."""
    period = next((p for p in deal.periods if p.date == as_of), None)
    if period is None:
        raise LookupError("Unknown period")
    noi, debt = period.noi, period.debt
    metrics = {"noi_usd": noi, "annual_debt_service_usd": debt,
               "dscr": None, "minimum_dscr": None, "headroom_usd": None}
    report = {"request_id": uuid4().hex, "deal_id": deal_id, "as_of": as_of, "mode": mode,
              "metrics": metrics, "decision": "review", "evidence": None}

    def hold(reason):
        return {**report, "reason": reason}

    if debt <= 0:
        return hold("Annual debt service must be positive to calculate coverage.")
    metrics["dscr"] = str((Decimal(noi) / debt).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    candidates = active_clauses(deal, as_of)
    terms = [c for c in candidates if c.section == "coverage"]
    if len(terms) > 1:
        return hold("Two signed coverage clauses share an effective date. Resolve the conflict manually.")
    if not candidates:
        return hold("No signed evidence is available for this period.")

    # Only text and identifiers leave the application. Never forward the financials.
    packet = [{"id": c.id, "text": c.text} for c in candidates]
    choice = reviewer.select(QUESTION, packet)
    if choice == {"source_id": "", "quote": ""}:
        return hold("No single unconditional minimum was identified. Check the signed documents.")
    matched = [c for c in candidates if choice == {"source_id": c.id, "quote": c.text}]
    if len(matched) != 1:
        raise VertexError("Evidence verification failed")
    clause = matched[0]
    match = FLOOR.fullmatch(clause.text)
    if clause.section != "coverage" or not match or Decimal(match[1]) <= 0:
        return hold("The citation does not establish a supported fixed minimum. Review the wording.")
    floor = Decimal(match[1])
    # Annual inputs are whole dollars. Round required income UP to the next dollar.
    required = int((floor * debt).to_integral_value(rounding=ROUND_CEILING))
    gap = noi - required
    metrics.update(minimum_dscr=str(floor), headroom_usd=gap)
    report["evidence"] = {"source_id": clause.id, "quote": clause.text,
                          "effective_date": clause.effective}
    if gap < 0:
        reason = f"Income falls ${-gap:,} short of the ${required:,} required."
        if Decimal(metrics["dscr"]) >= floor:
            reason += " The displayed ratio rounds up. The test uses unrounded income."
    elif gap == 0:
        reason = "Income meets the required whole-dollar amount exactly, with no cushion."
    else:
        reason = f"Income exceeds the ${required:,} required by ${gap:,}."
    return {**report, "decision": "shortfall" if gap < 0 else "meets", "reason": reason}
