"""Ports of recognition (ADR-005, AI_ARCHITECTURE.md section 4).

A scan has two stages with separate jobs (AI audit 2026-12):

1. `TextReader` (a vision model or an OCR engine) only extracts: every piece of text on the image,
   or the names printed on the boxes of a shelf.
2. `MedicineIdentifier` (a language model with the registry search as its tool) decides which of
   that text names medicines, and picks the name, strength and form out of each line. It never
   corrects a name. A shelf needs no second stage: its reader answers with names only.

`VisionReader` is what the scan use case consumes: an image in, medicine lines out.
"""

from typing import Protocol

from pharmavique.recognition.domain.scans import (
    ExtractedLine,
    IdentifiedMedicine,
    MatchCandidate,
    ScanKind,
)


class VisionReader(Protocol):
    """Reads the medicines on an image. The image stays in memory and is never stored."""

    async def read(self, image: bytes, media_type: str, kind: ScanKind) -> list[ExtractedLine]: ...


class CandidateFinder(Protocol):
    """Registry candidates for a read name (the same search as typed text)."""

    async def find(self, query: str, limit: int) -> list[MatchCandidate]: ...


class TextReader(Protocol):
    """Extraction only: all the text on the image, line by line, as printed or written. On a shelf
    only the names on the boxes, each once: all the text of forty boxes takes too long to write."""

    @property
    def name(self) -> str: ...

    async def read_text(self, image: bytes, media_type: str, kind: ScanKind) -> str: ...


class MedicineIdentifier(Protocol):
    """Finds the medicines in extracted text, using `search` to look names up in the registry.
    Raises when it cannot answer (the use case then falls back to a plain search per line)."""

    async def identify(
        self, text: str, kind: ScanKind, search: CandidateFinder
    ) -> list[IdentifiedMedicine]: ...
