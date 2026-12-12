"""Stand-ins for the AI provider and Resend in the end-to-end test stack.

Standard library only, so the image needs no dependencies. Endpoints:

* ``POST /v1/chat/completions``: OpenAI-compatible; answers the application
  analysis prompt with a fixed, valid report (match 87%), the CV-reading
  prompt with the fixture's name and experience, anything else with ``{}``.
* ``GET /ai/requests``: what the AI was asked (kind + user prompt), so a test
  can check that the resume text reached the model.
* ``POST /emails``: Resend's send endpoint; stores the message.
* ``GET /emails[?to=addr]``: the stored messages, newest last (for the tests).
* ``DELETE /emails``: forget them.
* ``GET /stats``: counts only (AI requests per kind, stored emails), for the
  load test (loadtest/), which must not pull every stored prompt.
* ``GET /health``.

``MOCK_AI_LATENCY_MS`` (default 0) delays every AI answer by that many
milliseconds, so the load test sees a provider that takes as long as a real
model instead of one that answers instantly.

It must never run outside the test stack: it accepts any API key.
"""

from __future__ import annotations

import json
import os
import threading
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

AI_LATENCY_SECONDS = max(0, int(os.environ.get("MOCK_AI_LATENCY_MS") or 0)) / 1000

ANALYSIS = {
    "match_percentage": 87,
    "summary": "E2E: strong match for the role based on the supplied resume.",
    "matched_requirements": ["Python", "FastAPI"],
    "missing_requirements": ["Kubernetes: not found in the provided information"],
    "matched_skills": ["Python", "FastAPI", "PostgreSQL"],
    "missing_skills": ["Kubernetes"],
    "strengths": ["Backend experience"],
    "weaknesses": [],
    "risks": [],
    "experience_analysis": "Five years of backend development.",
    "education_analysis": "Computer science degree.",
    "relevant_experience": ["Backend developer, 5 years"],
    "relevant_projects": [],
    "ai_recommendation": "hire",
}

CV_FACTS = {
    "full_name": "Alex Tester",
    "full_name_confident": True,
    "years_of_experience": 5,
    "years_confident": True,
}

_lock = threading.Lock()
_emails: list[dict] = []
_ai_requests: list[dict] = []


def _kind_of(system: str) -> str:
    if "HR recruitment analysis assistant" in system:
        return "application_analysis"
    if "You read CVs" in system:
        return "cv_parse"
    return "other"


def _answer_for(messages: list[dict]) -> dict:
    system = " ".join(str(m.get("content", "")) for m in messages if m.get("role") == "system")
    user = " ".join(str(m.get("content", "")) for m in messages if m.get("role") == "user")
    kind = _kind_of(system)
    with _lock:
        _ai_requests.append({"kind": kind, "prompt": user})
    return {"application_analysis": ANALYSIS, "cv_parse": CV_FACTS}.get(kind, {})


class Handler(BaseHTTPRequestHandler):
    server_version = "e2e-mock"

    def log_message(self, fmt: str, *args) -> None:  # keep CI logs readable
        print("mock:", fmt % args, flush=True)

    def _json(self, status: int, body: object) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        try:
            return json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return {}

    def do_GET(self) -> None:
        url = urlparse(self.path)
        if url.path == "/health":
            return self._json(200, {"status": "ok"})
        if url.path == "/emails":
            to = (parse_qs(url.query).get("to") or [""])[0].lower()
            with _lock:
                found = [e for e in _emails if not to or to in [a.lower() for a in e["to"]]]
            return self._json(200, found)
        if url.path == "/ai/requests":
            with _lock:
                return self._json(200, list(_ai_requests))
        if url.path == "/stats":
            with _lock:
                kinds = Counter(r["kind"] for r in _ai_requests)
                return self._json(200, {"ai": dict(kinds), "emails": len(_emails)})
        self._json(404, {"detail": "not found"})

    def do_DELETE(self) -> None:
        if urlparse(self.path).path == "/emails":
            with _lock:
                _emails.clear()
            return self._json(200, {"deleted": True})
        self._json(404, {"detail": "not found"})

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        body = self._body()
        if path.endswith("/chat/completions"):
            if AI_LATENCY_SECONDS:
                time.sleep(AI_LATENCY_SECONDS)
            answer = json.dumps(_answer_for(body.get("messages") or []))
            return self._json(200, {
                "id": "e2e-completion",
                "object": "chat.completion",
                "model": body.get("model", "e2e-model"),
                "choices": [{"index": 0, "finish_reason": "stop",
                             "message": {"role": "assistant", "content": answer}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            })
        if path == "/emails":
            to = body.get("to") or []
            message = {
                "to": [to] if isinstance(to, str) else list(to),
                "subject": body.get("subject", ""),
                "html": body.get("html", ""),
                "text": body.get("text", ""),
            }
            with _lock:
                _emails.append(message)
                message_id = f"e2e_{len(_emails)}"
            return self._json(200, {"id": message_id})
        self._json(404, {"detail": "not found"})


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
