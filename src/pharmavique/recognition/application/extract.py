"""`VisionReader` in two stages: extract all the text, then identify the medicines in it.

Stage 1 (`TextReader`) only transcribes. Stage 2 (`MedicineIdentifier`, a language model) reads that
text, looks names up with the registry search and says how the registry spells each medicine. Its
answer is checked here, whatever the medicine:

- a medicine whose source line is not in the extracted text is dropped (never added by the model);
- a name the model changed is kept only when the registry search returned that name during the
  run (a misread letter corrected by the registry) and it carries no other strength than the one
  written; otherwise the name stays as it was read, up to its strength;
- a prescription line shows the name, strength and form only: never the written line, which can
  hold a dose (CLAUDE.md: no dosing).

When the identifier is missing or fails, each extracted line is searched by its name and strength
(without its list number and dose), and only lines whose best registry match is strong are kept, so
the scan still answers without a language model.
"""

from dataclasses import dataclass, field

from pharmavique.recognition.application.ports import (
    CandidateFinder,
    MedicineIdentifier,
    TextReader,
)
from pharmavique.recognition.domain.scans import (
    DEFAULT_MIN_SCORE,
    ExtractedLine,
    IdentifiedMedicine,
    MatchCandidate,
    ScanKind,
    appears_in,
    name_part,
    other_strength,
    text_lines,
)
from pharmavique.shared_kernel.text import normalize_text


@dataclass
class _RecordingFinder:
    """The registry search given to the identifier; remembers every name it returned."""

    inner: CandidateFinder
    names: set[str] = field(default_factory=set)

    async def find(self, query: str, limit: int) -> list[MatchCandidate]:
        found = await self.inner.find(query, limit)
        for candidate in found:
            for name in (candidate.trade_name_en, candidate.trade_name_ar):
                if name:
                    self.names.add(normalize_text(name))
        return found

    def returned(self, name: str) -> bool:
        """The name is how a returned product is spelled (its words start that product's name)."""
        wanted = normalize_text(name)
        return bool(wanted) and any(
            known == wanted or known.startswith(f"{wanted} ") for known in self.names
        )


class ExtractThenIdentify:
    def __init__(
        self,
        reader: TextReader,
        identifier: MedicineIdentifier | None,
        finder: CandidateFinder,
        *,
        min_score: float = DEFAULT_MIN_SCORE,
    ) -> None:
        self._reader = reader
        self._identifier = identifier
        self._finder = finder
        self._min_score = min_score

    async def read(self, image: bytes, media_type: str, kind: ScanKind) -> list[ExtractedLine]:
        text = await self._reader.read_text(image, media_type, kind)
        if not text_lines(text):
            return []
        if self._identifier is not None:
            search = _RecordingFinder(self._finder)
            try:
                found = await self._identifier.identify(text, kind, search)
            except Exception:  # any failure of the model: the plain search below still answers
                found = None
            if found is not None:
                lines = [line for m in found if (line := self._checked(m, text, kind, search))]
                if lines:
                    return lines
                # nothing usable (no medicine named, or none on the image): the text was read, so
                # the plain search still looks (a photographed prescription came back empty)
        return await self._searched_lines(text, kind)

    def _checked(
        self, medicine: IdentifiedMedicine, text: str, kind: ScanKind, search: _RecordingFinder
    ) -> ExtractedLine | None:
        if not medicine.name.strip() or not appears_in(medicine.source_text, text):
            return None  # not on the image: the model added it
        name = medicine.name.strip()
        if search.returned(name) and not other_strength(name, medicine.source_text):
            pass  # how the registry spells what was written
        elif appears_in(name, text):
            name = name_part(name)  # as written, up to its strength: never the dose after it
        else:
            # a change the registry did not confirm, or a product of another strength than the
            # one written: the name as written
            name = name_part(medicine.source_text)
        strength = _kept(medicine.strength, text)
        form = medicine.form.strip() if medicine.form and medicine.form.strip() else None
        raw = (
            " ".join(part for part in (name, strength, form) if part)
            if kind is ScanKind.PRESCRIPTION
            else medicine.source_text.strip()
        )
        return ExtractedLine(raw, name, strength, form)

    async def _searched_lines(self, text: str, kind: ScanKind) -> list[ExtractedLine]:
        lines = []
        for line in text_lines(text):
            # the whole line with its number and dose matches a clear name only weakly (a printed
            # prescription was "nothing read" when the identifier was busy, QA 2026-12-02)
            written = name_part(line)
            best = await self._finder.find(written, 1)
            if not best or best[0].score < self._min_score or best[0].strength_differs:
                continue  # never the name of a product of another strength than the one written
            if kind is ScanKind.PRESCRIPTION:
                name = best[0].trade_name_en or best[0].trade_name_ar or written
                lines.append(ExtractedLine(name, name, None, None))
            else:
                lines.append(ExtractedLine(line, written, None, None))
        return lines


def _kept(strength: str | None, text: str) -> str | None:
    """A strength only when it was in the text (a model must not make one up)."""
    if not strength or not strength.strip():
        return None
    return strength.strip() if appears_in(strength, text) else None
