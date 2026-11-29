import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from PySide6.QtCore import QObject
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from kaauto.ollama_models import OllamaModels, installed_models


def test_parses_models_without_cloud_entries_or_duplicates():
    payload = {
        "models": [
            {"name": "qwen3:4b"},
            {"model": "gemma3:1b"},
            {"name": "qwen3:4b"},
            {"name": "gemini:cloud"},
            {"name": "other-cloud"},
            {"name": "remote-alias:latest", "remote_model": "remote"},
            {"name": 42},
        ]
    }
    assert installed_models(json.dumps(payload).encode()) == ["gemma3:1b", "qwen3:4b"]
    with pytest.raises(TypeError):
        installed_models(b'{"models":"invalid"}')


def test_catalog_uses_local_ollama_list(monkeypatch):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            assert self.path == "/api/tags"
            assert self.headers.get("Authorization") is None
            body = b'{"models":[{"name":"qwen3:4b"},{"name":"qwen2.5:1.5b"}]}'
            self.send_response(200)
            self.send_header("content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            parent = QObject()
            catalog = OllamaModels(parent)
            loaded, errors = [], []
            catalog.loaded.connect(loaded.append)
            catalog.unavailable.connect(lambda: errors.append(True))
            catalog.load(f"http://127.0.0.1:{server.server_port}/api")
            for _ in range(100):
                if loaded or errors:
                    break
                QTest.qWait(20)
                app.processEvents()
            assert loaded == [["qwen2.5:1.5b", "qwen3:4b"]]
            assert not errors
        finally:
            server.shutdown()
            thread.join()
