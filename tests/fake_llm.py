"""Offline stand-in for the Anthropic client, used by every test (see conftest.py)."""

import json
import re
from types import SimpleNamespace

_ID = re.compile(r"^\[([^\]\s]+)\] (.*)$", re.M)


def message(text=None, stop="end_turn", model="claude-haiku-5-5", category=None):
    content = [] if text is None else [SimpleNamespace(type="text", text=text)]
    return SimpleNamespace(
        model=model, stop_reason=stop, content=content,
        stop_details=SimpleNamespace(category=category) if stop == "refusal" else None,
        usage=SimpleNamespace(input_tokens=1000, output_tokens=200, iterations=None,
                              cache_read_input_tokens=0, cache_creation_input_tokens=0),
    )


def understanding_reply(prompt: str) -> str:
    """A valid understand answer citing the first chunk shown in the prompt."""
    m = _ID.search(prompt)
    cites = [{"evidence_id": m.group(1), "quote": m.group(2)[:60]}] if m else []
    return json.dumps({
        "summary": "The paper reports a strong effect.",
        "summary_citations": cites,
        "claims": [{"text": "There is a strong effect.", "claim_type": "descriptive",
                    "reported_values": [], "citations": cites}],
    })


_CLAIM = re.compile(r"^(C\d+) \[", re.M)


def reply_for(request: dict, prompt: str) -> str:
    """A valid answer for whichever stage's schema the request asks for."""
    props = request["output_config"]["format"]["schema"].get("properties", {})
    m = _ID.search(prompt)
    cite = {"evidence_id": m.group(1), "quote": m.group(2)[:60]} if m else None
    cites = [cite] if cite else []
    ids = list(dict.fromkeys(_CLAIM.findall(prompt)))
    if "items" in props:  # plan
        return json.dumps({"items": [
            {"claim_id": i, "method": "cross_check", "reason": "Only the text states it.",
             "data_ids": []} for i in ids]})
    if "mentions" in props:  # cross-check
        return json.dumps({
            "mentions": [{"value_name": "claim", "value": "strong effect", "citation": cite}] if cite else [],
            "issues": [], "correction": "", "correction_citations": [], "status": "single_source"})
    if "observation" in props:  # figure check
        return json.dumps({"status": "consistent", "observation": "The figure shows it.", "values": []})
    if "overview" in props:  # collection summary
        return json.dumps({"overview": "Two unrelated papers.", "shared_data": [], "conflicts": [],
                           "further_evidence": [{"text": "Share the code.", "paper_ids": [],
                                                 "claims": [], "citations": []}]})
    if "recommendation" in props:  # judge
        return json.dumps({
            "claims": [{"claim_id": i, "verdict": "Verified", "wording": "supported",
                        "rationale": "Stated consistently.", "citations": cites} for i in ids],
            "data_code_checks": [], "reporting_gaps": [],
            "missing_information": [{"text": "No code supplied.", "citations": []}],
            "questions": ["Can you share the code?"], "recommendation": "Minor revision",
            "confidence": "low", "recommendation_rationale": "Little could be checked.",
            "rejected_reproductions": []})
    return understanding_reply(prompt)


def tool_message(name, input, id="tu_1", model="claude-opus-5-5", stop="tool_use"):
    """An assistant turn calling one tool (for the reproduction agent loop)."""
    return SimpleNamespace(
        model=model, stop_reason=stop, stop_details=None,
        content=[SimpleNamespace(type="tool_use", id=id, name=name, input=input)],
        usage=SimpleNamespace(input_tokens=1000, output_tokens=200, iterations=None,
                              cache_read_input_tokens=0, cache_creation_input_tokens=0),
    )


def default_tool_reply(request):
    """Default reproduction agent turn: give up cleanly."""
    return tool_message("submit_result", {"status": "could_not_run", "summary": "Fake model.",
                                          "values": [], "script": ""}, model=request["model"])


class _Stream:
    def __init__(self, response):
        self.response = response

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self.response


class FakeAnthropic:
    """Replies from `script` (list of messages/exceptions/callables(request)) in order,
    then with a generated understand answer."""

    def __init__(self, script=None):
        self.script = list(script or [])
        self.requests = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream))

    def _stream(self, **request):
        self.requests.append(request)
        if self.script:
            item = self.script.pop(0)
            if isinstance(item, Exception):
                raise item
            if callable(item):
                item = item(request)
            return _Stream(item)
        if "tools" in request:
            return _Stream(default_tool_reply(request))
        content = request["messages"][0]["content"]
        if isinstance(content, list):
            content = "\n\n".join(b["text"] for b in content if b.get("type") == "text")
        return _Stream(message(reply_for(request, content), model=request["model"]))
