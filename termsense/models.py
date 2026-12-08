"""Data contracts passed between agents. Each LLM agent returns one of these as validated JSON."""

from __future__ import annotations

from enum import Enum
from typing import List, Literal

from pydantic import BaseModel, Field


class Category(str, Enum):
    data_collection = "data_collection"
    data_sharing = "data_sharing"
    tracking_ads = "tracking_ads"
    payments_renewal = "payments_renewal"
    cancellation_refunds = "cancellation_refunds"
    dispute_resolution = "dispute_resolution"  # arbitration, class-action waiver, jurisdiction
    content_license = "content_license"  # rights they get over your content
    account_termination = "account_termination"
    liability_warranty = "liability_warranty"
    terms_changes = "terms_changes"
    permissions_access = "permissions_access"  # device permissions, access to files/contacts
    user_obligations = "user_obligations"
    age_restrictions = "age_restrictions"
    other = "other"


CATEGORY_LABELS = {
    Category.data_collection: "Data they collect",
    Category.data_sharing: "Who gets your data",
    Category.tracking_ads: "Tracking & ads",
    Category.payments_renewal: "Payments & auto-renewal",
    Category.cancellation_refunds: "Cancelling & refunds",
    Category.dispute_resolution: "If you have a dispute",
    Category.content_license: "Your content",
    Category.account_termination: "Account suspension",
    Category.liability_warranty: "Their responsibility",
    Category.terms_changes: "Changes to these terms",
    Category.permissions_access: "Device permissions",
    Category.user_obligations: "What you must / must not do",
    Category.age_restrictions: "Age limits",
    Category.other: "Other",
}


class Severity(str, Enum):
    red = "red"  # bad for the user / unusual / costs money or rights
    yellow = "yellow"  # worth knowing, common but notable
    green = "green"  # user-friendly


# ---------- deterministic stage ----------


class Clause(BaseModel):
    id: str
    text: str


# ---------- classifier agent ----------


class ClauseTag(BaseModel):
    clause_id: str
    categories: List[Category]
    important: bool = Field(description="False for boilerplate, headings, definitions, contact info.")


class ClassifierOutput(BaseModel):
    tags: List[ClauseTag]


# ---------- risk analyst agent ----------


class Finding(BaseModel):
    category: Category
    severity: Severity
    title: str
    explanation: str
    clause_ids: List[str]
    quote: str = Field(description="Exact, verbatim sentence or phrase copied from one of the clauses.")


class RiskOutput(BaseModel):
    findings: List[Finding]
    document_type: str = Field(description="e.g. Terms of Service, Privacy Policy, EULA, Subscription terms")
    service_name: str = Field(description="Company or product name, or 'Unknown'.")


# ---------- simplifier agent ----------


class Bullet(BaseModel):
    severity: Severity
    category: Category
    text: str = Field(description="One plain-language sentence, max ~25 words, addressed to 'you'.")
    clause_ids: List[str]
    quote: str


class SimplifierOutput(BaseModel):
    tldr: str = Field(description="Two sentences max: what you are agreeing to overall.")
    overall_risk: Severity
    bullets: List[Bullet]


# ---------- verifier agent ----------


class BulletCheck(BaseModel):
    index: int
    supported: bool
    corrected_text: str = Field(description="Same as the bullet if fine, otherwise a fixed version.")


class VerifierOutput(BaseModel):
    checks: List[BulletCheck]


# ---------- final report ----------


class Report(BaseModel):
    title: str
    source: str
    document_type: str
    service_name: str
    tldr: str
    overall_risk: Severity
    bullets: List[Bullet]
    clauses: List[Clause]
    stats: dict


# ---- Q&A agent ---------------------------------------------------------------------------------


class AnswerOutput(BaseModel):
    answerable: bool = Field(description="false if these terms don't cover the question")
    answer: str = Field(description="plain-language answer, 1-4 sentences, addressed to 'you'")
    clause_ids: List[str] = Field(default_factory=list, description="clauses the answer relies on")
    quotes: List[str] = Field(default_factory=list, description="exact sentences copied from those clauses")


# ---- Compare agent -----------------------------------------------------------------------------


class ChangeKind(str, Enum):
    worse = "worse"
    better = "better"
    neutral = "neutral"


class Change(BaseModel):
    kind: ChangeKind = Field(description="is document B worse, better or just different for the user vs A")
    category: Category
    text: str = Field(description="one plain-language sentence describing the difference")
    quote_a: str = Field(default="", description="exact sentence from A (empty if A has nothing on it)")
    quote_b: str = Field(default="", description="exact sentence from B (empty if B has nothing on it)")


class CompareOutput(BaseModel):
    summary: str = Field(description="2-3 sentences: the most important differences for the user")
    verdict: Literal["a", "b", "similar"] = Field(description="'a' if A is friendlier to the user, 'b' if B is, 'similar' otherwise")
    changes: List[Change]
