"""A stand-in for the Claude API, for tests only. It is a script, not a model.

It runs a real HTTP server on this machine, so tests cover the real client. Everything it says is
labeled: the model is "stand-in, not a model" and ids start with "standin_". The scoreboard refuses
both, and refuses any address but the real API.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from typing_extensions import Self

MODEL = "stand-in, not a model"
USAGE = {
    "input_tokens": 10,
    "cache_creation_input_tokens": 1000,
    "cache_read_input_tokens": 5000,
    "output_tokens": 200,
}


def tool(name: str, **arguments: object) -> dict:
    return {"type": "tool_use", "name": name, "input": arguments}


def say(text: str) -> dict:
    return {"type": "text", "text": text}


def thought(text: str) -> dict:
    return {"type": "thinking", "thinking": text, "signature": "c2lnbmF0dXJl" * 20}


class StandIn:
    """Answers each request with the next line of a script.

    A line is a list of content blocks, or a dict with any of: status, headers, error, hang_up,
    blocks, stop_reason, model, usage. After the last line it repeats that line.
    """

    def __init__(self, script: list):
        self.script = script
        self.requests: list[dict] = []
        self.headers: list[dict] = []
        outer = self
        lock = threading.Lock()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_: object) -> None: ...

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["content-length"])))
                with lock:
                    count = len(outer.requests)
                    outer.requests.append(body)
                    outer.headers.append({k.lower(): v for k, v in self.headers.items()})
                line = outer.script[min(count, len(outer.script) - 1)]
                line = line if isinstance(line, dict) else {"blocks": line}
                if line.get("hang_up"):
                    self.connection.close()
                    return
                if status := line.get("status"):
                    error = {"type": line.get("error", "api_error"), "message": "scripted"}
                    self.reply(status, {"type": "error", "error": error}, line.get("headers", {}))
                    return
                blocks = [
                    {**block, "id": f"standin_tool_{count}_{i}"}
                    if block["type"] == "tool_use"
                    else block
                    for i, block in enumerate(line["blocks"])
                ]
                called = any(block["type"] == "tool_use" for block in blocks)
                self.reply(
                    200,
                    {
                        "id": f"standin_{count}",
                        "type": "message",
                        "role": "assistant",
                        "model": line.get("model", MODEL),
                        "content": blocks,
                        "stop_reason": line.get(
                            "stop_reason", "tool_use" if called else "end_turn"
                        ),
                        "usage": line.get("usage", USAGE),
                    },
                    {},
                )

            def reply(self, status: int, body: dict, headers: dict) -> None:
                text = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("content-length", str(len(text)))
                self.send_header("request-id", f"standin_request_{len(outer.requests)}")
                for name, value in headers.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(text)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.address = f"http://127.0.0.1:{self._server.server_port}"

    def __enter__(self) -> Self:
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_: object) -> None:
        self._server.shutdown()
        self._server.server_close()
