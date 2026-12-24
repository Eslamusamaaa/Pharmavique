"""Scan a box or a prescription: read the lines, then find registry candidates for each.

The first version answers within the request and keeps nothing (no job table, no stored image):
the image is read in memory and dropped. Jobs with a review state come with accounts.
"""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import replace
from uuid import UUID

from pharmavique.recognition.application.corrections import CorrectionService
from pharmavique.recognition.application.ports import CandidateFinder, VisionReader
from pharmavique.recognition.domain.corrections import is_of_brand
from pharmavique.recognition.domain.scans import (
    DEFAULT_MIN_SCORE,
    MAX_LINES,
    MAX_SHELF_LINES,
    UNCLEAR_DOSE,
    ExtractedLine,
    LineConfidence,
    LineResult,
    MatchCandidate,
    ScanKind,
    ScanResult,
    assess,
    leaves_one,
    of_that_name,
    without_a_doubtful_number,
)
from pharmavique.shared_kernel.text import normalize_text

MAX_IMAGE_BYTES = 8 * 1024 * 1024
IMAGE_TYPES = ("image/jpeg", "image/png", "image/webp")
CANDIDATES_PER_LINE = 3
# Of a sure name that does not say which product: a quarter of the listed products (2,392 of 9,291)
# share their brand with three others or more, so the right one may not be among the closest three.
CANDIDATES_PER_NAME = 10
MAX_BRANDS = 2  # people chose for one misread name

_log = logging.getLogger(__name__)


class ScanImage:
    def __init__(
        self,
        reader: VisionReader,
        finder: CandidateFinder,
        min_score: float = DEFAULT_MIN_SCORE,
        corrections: CorrectionService | None = None,
    ) -> None:
        self._reader = reader
        self._finder = finder
        self._min_score = min_score
        self._corrections = corrections

    async def run(
        self, image: bytes, media_type: str, kind: ScanKind, user_id: UUID | None = None
    ) -> ScanResult:
        if not image or len(image) > MAX_IMAGE_BYTES:
            raise ValueError("the image must be between 1 byte and 8 MB")
        if media_type not in IMAGE_TYPES:
            raise ValueError("the image must be a JPEG, PNG or WebP picture")
        lines = [line for line in await self._reader.read(image, media_type, kind) if line.name]
        if kind is ScanKind.SHELF:
            lines = _distinct(lines)  # the same box shown twice on a shelf is one line
        results = []
        limit = MAX_SHELF_LINES if kind is ScanKind.SHELF else MAX_LINES
        chosen = await self._chosen_by_people(user_id, lines[:limit])
        for line in lines[:limit]:
            near = tuple(await self._finder.find(line.query(), CANDIDATES_PER_NAME))
            found = near[:CANDIDATES_PER_LINE]
            confidence = assess(found, self._min_score, read_once=line.read_once)
            shown, dose = line, None
            if kind is ScanKind.PRESCRIPTION:
                # the number still ranked the candidates above; it is only not told as a strength
                shown = without_a_doubtful_number(line, found, self._min_score)
                dose = UNCLEAR_DOSE
            sure = confidence is LineConfidence.CONFIDENT
            one = sure and leaves_one(line, near, self._min_score)
            if sure and not one:
                found = of_that_name(line, near, CANDIDATES_PER_LINE)
            if more := await self._of_brands(line, chosen.get(line.name, ())):
                numbers = {c.register_number for c in found}
                if not sure:
                    # the brand people chose comes first; what was found keeps its order in it
                    of_brand = {c.register_number: c for c in more}
                    known = [
                        of_brand[c.register_number] for c in found if c.register_number in of_brand
                    ]
                    new = (c for c in more if c.register_number not in numbers)
                    rest = (c for c in found if c.register_number not in of_brand)
                    found = (*known, *new, *rest)
                elif added := tuple(c for c in more if c.register_number not in numbers):
                    # the person decides: the name was read well, or as someone misread it before
                    found, one = (*found, *added), False
            results.append(LineResult(shown, found, dose, confidence=confidence, one_match=one))
        return ScanResult(kind, tuple(results))

    async def _chosen_by_people(
        self, user_id: UUID | None, lines: Sequence[ExtractedLine]
    ) -> Mapping[str, tuple[str, ...]]:
        if self._corrections is None:
            return {}
        try:
            return await self._corrections.brands_for(user_id, {line.name for line in lines})
        except Exception as error:  # a help only: the scan answers without it
            _log.warning("corrections could not be read: %s", type(error).__name__)
            return {}

    async def _of_brands(
        self, line: ExtractedLine, brands: tuple[str, ...]
    ) -> tuple[MatchCandidate, ...]:
        """The registered products of the brands people chose for this name, the nearest to the
        strength and form read first."""
        found: dict[str, MatchCandidate] = {}
        for brand in brands[:MAX_BRANDS]:
            query = replace(line, name=brand).query()
            same = (
                c
                for c in await self._finder.find(query, CANDIDATES_PER_NAME)
                if is_of_brand(c, brand)
            )
            for candidate in list(same)[:CANDIDATES_PER_LINE]:
                found.setdefault(candidate.register_number, replace(candidate, from_people=True))
        return tuple(found.values())


def _distinct(lines: list[ExtractedLine]) -> list[ExtractedLine]:
    """One line per name and strength, keeping the first reading."""
    seen: set[str] = set()
    unique = []
    for line in lines:
        key = normalize_text(line.query())
        if key not in seen:
            seen.add(key)
            unique.append(line)
    return unique
