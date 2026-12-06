"""A language model's answers about US label mentions: the model adapter and the committed table.

The model reads one sentence and two drug names and answers whether the sentence describes the two
used together. On the 50 mentions reviewed by hand 2026-12-06 (gpt-oss-120b on Groq) it said `no`
to 11 of the 12 wrong ones and to 2 of the 37 right ones, both borderline; on a second sample of
50 it said `no` to 8 of the 9 wrong ones and to 1 right one. It never writes what the user reads:
it only hides a sentence of the label, which is shown as written otherwise.
"""

import asyncio
from pathlib import Path

import httpx

from pharmavique.foundation.http.client import async_client
from pharmavique.interactions.domain.records import MentionVerdict

BASE_URL = "https://api.groq.com/openai/v1"
VERDICTS = ("yes", "no", "unclear")
_TRIES = 8
_HEADER = "label_key\tother_key\tquote_id\tverdict"

PROMPT = """This sentence is from the Drug Interactions section of the US label of {a}.

Sentence: "{q}"

Question: does this sentence say that {b}, used together with {a}, changes the effect, the blood \
levels or the risk of either, or needs care, a dose change or avoidance when combined?
- YES: the sentence is about using {b} (by name or as a named example of a group) together with \
{a}.
- NO: {b} is named for another reason: part of a lab test or measure, part of another product's \
name, switching from one treatment to the other, an interaction between other drugs that does not \
involve {a}, or a statement that there is no interaction or no dose change.
- UNCLEAR: the sentence alone does not say.
Answer with one word: YES, NO or UNCLEAR."""


def parse_verdict(text: str) -> str:
    """The answer's last word (`yes`, `no` or `unclear`); anything else is `unclear`."""
    words = [w.strip(".:!\"'*").lower() for w in text.split()]
    return words[-1] if words and words[-1] in VERDICTS else "unclear"


class GroqMentionJudge:
    def __init__(self, api_key: str, model: str, client: httpx.AsyncClient | None = None) -> None:
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._model = model
        self._client = client or async_client(timeout=60.0)

    async def judge(self, label_drug: str, other_drug: str, quote: str) -> str:
        body = {
            "model": self._model,
            "temperature": 0,
            "messages": [
                {"role": "user", "content": PROMPT.format(a=label_drug, b=other_drug, q=quote)}
            ],
        }
        for _ in range(_TRIES):
            response = await self._client.post(
                f"{BASE_URL}/chat/completions", headers=self._headers, json=body
            )
            if response.status_code == 429:  # the free plan's tokens a minute
                await asyncio.sleep(float(response.headers.get("retry-after", "10")) + 0.5)
                continue
            if response.status_code != 200:
                raise RuntimeError(f"the model answered HTTP {response.status_code}")
            return parse_verdict(str(response.json()["choices"][0]["message"]["content"]))
        raise RuntimeError("the model stayed rate limited")


def write_verdict_table(path: Path, model: str, rows: list[MentionVerdict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"# judged by {model}", _HEADER]
    for row in sorted(rows, key=lambda r: (r.label_key, r.other_key, r.quote_id)):
        lines.append(f"{row.label_key}\t{row.other_key}\t{row.quote_id}\t{row.verdict}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def read_verdict_table(path: Path) -> tuple[str, list[MentionVerdict]]:
    if not path.exists():
        return "", []
    model, rows = "", []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("# judged by "):
            model = line.removeprefix("# judged by ")
        elif line and not line.startswith("#") and line != _HEADER:
            label_key, other_key, quote, verdict = line.split("\t")
            rows.append(MentionVerdict(label_key, other_key, quote, verdict))
    return model, rows
