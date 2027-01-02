"""Ollama in place of Groq, for running Folio on your own computer.

OLLAMA_MODEL  a model from `ollama list`, such as llama3.2. Without it, Folio uses Groq.
OLLAMA_URL    only if Ollama is not at http://127.0.0.1:11434.

The live site on Render always uses Groq, whatever these say.
"""
import os

import httpx

TIMEOUT = 300   # a laptop can need minutes, most of all for the first answer, when the model loads


class LocalAIError(RuntimeError):
    """Says what to do about it. Only ever seen on your own computer, so it can name settings."""


def model():
    """The Ollama model to use, or "" for Groq."""
    return "" if os.environ.get("RENDER") else os.environ.get("OLLAMA_MODEL", "").strip()


def ask(messages, temperature, max_tokens):
    """The model's answer, as JSON text. Raises LocalAIError with what to do about it."""
    url = (os.environ.get("OLLAMA_URL", "").strip() or "http://127.0.0.1:11434").rstrip("/")
    # Ollama silently cuts what does not fit, so ask for enough room: about 3 characters to a token
    room = sum(len(m["content"]) for m in messages) // 3 + max_tokens
    try:
        answer = httpx.post(f"{url}/api/chat", timeout=TIMEOUT, trust_env=False, json={
            "model": model(),
            "messages": messages,
            "stream": False,
            "format": "json",
            "keep_alive": "30m",   # stay loaded between answers; Ollama's own default is 5 minutes
            "options": {"temperature": temperature, "num_predict": max_tokens, "num_ctx": max(8192, room)},
        })
    except httpx.ConnectError as error:
        raise LocalAIError(f"Ollama is not running at {url}. Start it with: ollama serve") from error
    except httpx.TimeoutException as error:
        raise LocalAIError(f"Ollama took longer than {TIMEOUT // 60} minutes. The first answer is the slowest, "
                           "because the model has to load, so submit again. If it keeps happening, try a smaller model.") from error
    if answer.status_code == 404:
        raise LocalAIError(f"Ollama has no model called {model()}. See the names with: ollama list")
    if answer.status_code != 200:
        raise LocalAIError(f"Ollama answered {answer.status_code}: {answer.text[:300]}")
    return answer.json()["message"]["content"]
