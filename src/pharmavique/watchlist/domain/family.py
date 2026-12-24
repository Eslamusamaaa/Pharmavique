"""The people one account keeps medicines for: the account holder, and family members they add.

A member has a label the holder writes ("Mother") and no account of their own. Their medicines,
allergies and alerts are kept apart from everyone else's, and every check runs within one person.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from pharmavique.shared_kernel.errors import InvariantViolation
from pharmavique.shared_kernel.text import normalize_text

MAX_MEMBERS = 8  # beside the account holder
MAX_LABEL = 40


@dataclass(frozen=True, slots=True)
class Person:
    """Whose medicines: the account, and which member of it (None is the account holder)."""

    user_id: UUID
    member_id: UUID | None = None
    label: str | None = field(default=None, compare=False)  # to name them in an answer


@dataclass(frozen=True, slots=True)
class Member:
    id: UUID
    label: str
    added_at: datetime


def checked_label(label: str, others: Iterable[Member]) -> str:
    """A short label that tells this person from the others of the account."""
    clean = " ".join(label.split())
    key = normalize_text(clean)
    if not key or len(clean) > MAX_LABEL or not clean.isprintable():
        raise InvariantViolation(f"write a name of 1 to {MAX_LABEL} letters")
    if any(normalize_text(other.label) == key for other in others):
        raise InvariantViolation("this name is already in your list")
    return clean
