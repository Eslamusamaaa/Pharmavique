"""What the weekly refresh did, read from its own summary and logs (never guessed)."""

import re
from dataclasses import dataclass
from datetime import date

_STEP = re.compile(r"^\|\s*([\w-]+)\s*\|\s*exit\s+(-?\d+)\s*\|\s*([\d.]+)\s*min\s*\|\s*$")
_RETRY = re.compile(r"-retry\d+$")
_REJECTED = re.compile(r"rejected=(\d+)")
_SKIPPED = re.compile(r"skipped \(no usable details\)=(\d+)")
_LOADED = re.compile(r"loaded (\d+) drugs")
# The exit codes scripts/weekly_refresh.sh does not count as failures; keep the two in step.
OK_EXIT_CODES = {
    "drugs-update": {0, 2},  # 2: a partial crawl; the rows that were read are loaded
    "drugs-update-missing-pages": {0, 2, 3},  # the second try for pages a partial crawl missed
    "drugs-withdraw": {0, 2},  # 2: a safeguard held, nothing was withdrawn
    "lists-crawl": {0, 2},  # 2: a list finished with holes
    "alerts-email": {0, 4},  # 4: no mail backend configured
    "alerts-email-lists": {0, 4},
    "cache-invalidate": {0, 4},  # 4: no shared cache in this deployment
    "cache-invalidate-lists": {0, 4},
    "knowledge-ocr": {0, 8},  # 8: no Cloudflare account
}


@dataclass(frozen=True, slots=True)
class RefreshStep:
    name: str
    exit_code: int
    minutes: float

    @property
    def failed(self) -> bool:
        first_try = _RETRY.sub("", self.name)  # drugs-update-retry2 is judged as drugs-update
        return self.exit_code not in OK_EXIT_CODES.get(first_try, {0})


@dataclass(frozen=True, slots=True)
class LoadCounts:
    """The drug loader's own report line: how many were loaded, skipped and rejected."""

    loaded: int | None
    skipped: int | None
    rejected: int | None


@dataclass(frozen=True, slots=True)
class RefreshDay:
    day: date
    steps: tuple[RefreshStep, ...]
    load: LoadCounts | None

    @property
    def failed_steps(self) -> tuple[str, ...]:
        return tuple(step.name for step in self.steps if step.failed)


def parse_summary(text: str) -> tuple[RefreshStep, ...]:
    steps = []
    for line in text.lstrip("﻿").splitlines():
        match = _STEP.match(line.strip())
        if match:
            steps.append(RefreshStep(match[1], int(match[2]), float(match[3])))
    return tuple(steps)


def parse_load_log(text: str) -> LoadCounts:
    def first(pattern: re.Pattern[str]) -> int | None:
        match = pattern.search(text)
        return int(match[1]) if match else None

    return LoadCounts(first(_LOADED), first(_SKIPPED), first(_REJECTED))
