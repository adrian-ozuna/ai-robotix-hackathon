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
        content = request["messages"][0]["content"]
        if isinstance(content, list):
            content = "\n\n".join(b["text"] for b in content)
        return _Stream(message(understanding_reply(content), model=request["model"]))
