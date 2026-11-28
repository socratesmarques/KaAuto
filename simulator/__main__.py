from __future__ import annotations

import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from kaauto.domain import normalized

ROOT = Path(__file__).resolve().parent
QUESTIONS = json.loads((ROOT / "questions.json").read_text(encoding="utf-8"))


class QuizServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port: int):
        super().__init__(("127.0.0.1", port), Handler)
        self.requests: list[dict] = []
        self.lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        pass

    def send(self, data: bytes, mime: str, code: int = 200):
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass  # The capture pipeline cancels obsolete requests.

    def json(self, value, code=200):
        self.send(json.dumps(value, ensure_ascii=False).encode(), "application/json", code)

    def do_GET(self):
        if self.path == "/":
            self.send((ROOT / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif self.path == "/questions.json":
            self.json(QUESTIONS)
        else:
            self.json({"error": "Rota desconhecida"}, 404)

    def do_POST(self):
        if self.path != "/v1/chat/completions":
            self.json({"error": "Rota desconhecida"}, 404)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 65536:
                raise ValueError
            body = json.loads(self.rfile.read(size))
            payload = json.loads(body["messages"][-1]["content"])
            prompt = normalized(payload["pergunta"])
            options = tuple(map(normalized, payload["alternativas"].values()))
        except (TypeError, KeyError, IndexError, AttributeError, ValueError):
            self.json({"error": "Requisição inválida"}, 400)
            return
        matched = next(
            (
                q
                for q in QUESTIONS
                if normalized(q["prompt"]) == prompt
                and sorted(map(normalized, q["options"])) == sorted(options)
            ),
            None,
        )
        with self.server.lock:
            self.server.requests.append(
                {
                    "id": matched["id"] if matched else None,
                    "prompt": prompt,
                    "options": options,
                    "port": self.client_address[1],
                }
            )
        if matched:
            time.sleep(matched.get("delay", 0))
        result = {
            "option": options.index(normalized(matched["correct"])) + 1 if matched else None,
            "confidence": matched.get("confidence", 0.99) if matched else 0,
        }
        self.json({"choices": [{"message": {"content": json.dumps(result)}}]})


def main():
    parser = argparse.ArgumentParser(description="Quiz e API de teste do KaAuto")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    with QuizServer(args.port) as server:
        print(f"Simulador: http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
