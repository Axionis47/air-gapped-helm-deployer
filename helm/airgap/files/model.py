"""A deterministic stand-in for local model inference."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path


ANSWER = Path("/model/answer.txt").read_text().strip()


class ModelHandler(BaseHTTPRequestHandler):
    def reply(self, status: int, value: dict) -> None:
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path == "/health":
            self.reply(200, {"status": "ok"})
        else:
            self.reply(404, {"error": "Unknown endpoint."})

    def do_POST(self) -> None:
        if self.path != "/v1/completions":
            self.reply(404, {"error": "Unknown endpoint."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 8192:
                raise ValueError
            request = json.loads(self.rfile.read(length))
            if not isinstance(request, dict) or not isinstance(request.get("prompt"), str):
                raise ValueError
        except ValueError:
            self.reply(400, {"error": "Provide a short completion prompt."})
            return
        self.reply(200, {"choices": [{"text": ANSWER}]})


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8000), ModelHandler).serve_forever()
