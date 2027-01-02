import http.server
import json
import threading

import pytest

from app.evaluator import ai_evaluator, local_ai

ASK = {"title": "T", "description": "D", "answer": "x" * 9000}


@pytest.fixture
def ollama(monkeypatch):
    """A stand-in for Ollama. Set .status and .content; what Folio sent is in .asked."""
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            server.asked.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            body = {"message": {"role": "assistant", "content": server.content, "thinking": "hmm"}, "done": True}
            self.send_response(server.status)
            self.end_headers()
            self.wfile.write(json.dumps(body if server.status == 200 else {"error": "no"}).encode())

        def log_message(self, *_):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    server.asked, server.status, server.content = [], 200, '{"passed": true, "feedback": " Good. "}'
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.delenv("RENDER", raising=False)
    monkeypatch.setenv("OLLAMA_MODEL", " my-model ")
    monkeypatch.setenv("OLLAMA_URL", f"http://127.0.0.1:{server.server_port}/")
    monkeypatch.setattr(ai_evaluator, "client", None)   # Groq must not be touched
    yield server
    server.shutdown()
    server.server_close()


def test_ollama_answers_instead_of_groq(ollama):
    assert ai_evaluator.evaluator_ai(ASK) == {"passed": True, "feedback": "Good."}
    path, asked = ollama.asked[0]
    assert path == "/api/chat" and asked["model"] == "my-model" and asked["stream"] is False
    assert asked["format"] == "json" and [m["role"] for m in asked["messages"]] == ["system", "user"]
    assert asked["options"]["num_ctx"] >= 8192
    ai_evaluator.evaluator_ai({**ASK, "answer": "x" * 60_000})
    assert ollama.asked[1][1]["options"]["num_ctx"] > 20_000   # room for a long answer
    ollama.content = '{"feedback": "Look at the loop."}'
    assert ai_evaluator.code_feedback_ai({"title": "T", "language": "go", "task": "", "criteria": "", "code": "x",
                                          "passed": False, "tests": ""}) == "Look at the loop."


@pytest.mark.parametrize("status, says", [(404, "ollama list"), (500, "answered 500")])
def test_what_went_wrong_is_clear(ollama, status, says):
    ollama.status = status
    with pytest.raises(RuntimeError, match=says):
        ai_evaluator.evaluator_ai(ASK)


def test_ollama_not_running(ollama, monkeypatch):
    monkeypatch.setenv("OLLAMA_URL", "http://127.0.0.1:1")
    with pytest.raises(RuntimeError, match="ollama serve"):
        ai_evaluator.evaluator_ai(ASK)


def test_the_live_site_never_uses_ollama(monkeypatch):
    monkeypatch.setenv("OLLAMA_MODEL", "my-model")
    monkeypatch.setenv("RENDER", "true")
    assert local_ai.model() == ""
    monkeypatch.delenv("RENDER")
    assert local_ai.model() == "my-model"
    monkeypatch.setenv("OLLAMA_MODEL", "")
    assert local_ai.model() == ""
