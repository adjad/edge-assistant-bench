"""Fake engines for Edge Assistant Bench dry runs and tests: no model, no engine, no network.

* `oracle`: answers each tool-result question with its reference answer (every case passes), so a dry run
  shows the grading end to end; for images it answers "I can't tell from the image."
* `blank`: answers with an empty string (every case fails).

Timings are virtual and fixed, so records carry numbers but nothing waits.
"""
from __future__ import annotations

FAKES = ("oracle", "blank")


class FakeClient:
    runtime = "fake"

    def __init__(self, kind: str = "oracle", *, cases: list[dict] | None = None) -> None:
        if kind not in FAKES:
            raise ValueError(f"unknown fake engine {kind!r}; one of {', '.join(FAKES)}")
        self.kind = kind
        from edat.suite.toolread import messages
        self.answers = {self._key(messages(c)): c["reference"] for c in cases or []}
        self.calls = 0

    @staticmethod
    def _key(msgs) -> tuple:
        """A tool-result case: its tool message and its question (questions alone can repeat)."""
        tool = next((m.get("content") for m in msgs if m.get("role") == "tool"), None)
        last = msgs[-1].get("content")
        return (tool, last if isinstance(last, str) else None)

    def describe(self) -> dict:
        return {"kind": "fake", "runtime": self.runtime, "model": f"fake-{self.kind}"}

    def chat(self, messages, *, tools=None, sampling=None, seed=None, max_tokens, thinking):
        from edat.models.base import ChatResult, Timing, Usage
        self.calls += 1
        text = ""
        if self.kind == "oracle":
            text = self.answers.get(self._key(messages), "I can't tell from the image.")
        return ChatResult(text=text, finish_reason="stop",
                          usage=Usage(prompt_tokens=100, completion_tokens=8, reasoning_tokens=0),
                          timing=Timing(ttft_s=0.05, total_s=0.2, first_visible_token_s=0.05),
                          meta={"fake": self.kind})
