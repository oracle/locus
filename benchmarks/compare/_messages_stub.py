# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""A scripted Messages API on localhost, for a framework whose loop runs in another process.

It answers every model request with the text ``done``, or with one call of
``TOOL`` when the newest user message asks to ``add 2 and 2``, as a stream,
and counts them in ``requests``. It is also the process's HTTP proxy, so a
request aimed at any other host arrives here, is refused and is listed in
``elsewhere``: an adapter asserts that list is empty.
"""

import itertools
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOOL = "mcp__calc__add"
requests = {"n": 0}
elsewhere: list[str] = []
_ids = itertools.count(1)


def _stream(block: dict, stop_reason: str) -> bytes:
    if block["type"] == "text":
        start, delta = {"type": "text", "text": ""}, {"type": "text_delta", "text": block["text"]}
    else:
        start = {**block, "input": {}}
        delta = {"type": "input_json_delta", "partial_json": json.dumps(block["input"])}
    message = {
        "id": f"msg_{next(_ids)}",
        "type": "message",
        "role": "assistant",
        "model": "scripted",
        "content": [],
        "stop_reason": None,
        "stop_sequence": None,
        "usage": {"input_tokens": 1, "output_tokens": 1},
    }
    events = [
        {"type": "message_start", "message": message},
        {"type": "content_block_start", "index": 0, "content_block": start},
        {"type": "content_block_delta", "index": 0, "delta": delta},
        {"type": "content_block_stop", "index": 0},
        {
            "type": "message_delta",
            "delta": {"stop_reason": stop_reason, "stop_sequence": None},
            "usage": {"output_tokens": 1},
        },
        {"type": "message_stop"},
    ]
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


class _Stub(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _answer(self, status: int, body: bytes = b"", kind: str = "application/json"):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _refuse(self):
        elsewhere.append(f"{self.command} {self.path}")
        self._answer(403)

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.path.split("?")[0] != "/v1/messages":
            self._refuse()
            return
        requests["n"] += 1
        body = json.loads(raw)
        asked = json.dumps([m for m in body["messages"] if m["role"] == "user"][-1:])
        offered = any(t.get("name") == TOOL for t in body.get("tools", []))
        if offered and "add 2 and 2" in asked and '"tool_result"' not in asked:
            call = {"type": "tool_use", "id": f"toolu_{next(_ids)}", "name": TOOL}
            out = _stream({**call, "input": {"a": 2, "b": 2}}, "tool_use")
        else:
            out = _stream({"type": "text", "text": "done"}, "end_turn")
        self._answer(200, out, "text/event-stream")

    def __getattr__(self, name):
        if name.startswith("do_"):  # any other method, a proxy's CONNECT included
            return self._refuse
        raise AttributeError(name)


def start() -> str:
    """Serve on a free local port in a background thread; the base URL."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Stub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}"
