from __future__ import annotations

import json

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkProxy, QNetworkReply, QNetworkRequest

from .domain import Settings
from .solver import is_ollama_api, validate


def installed_models(body: bytes) -> list[str]:
    data = json.loads(body)
    if not isinstance(data, dict) or not isinstance(data.get("models"), list):
        raise TypeError("Lista de modelos inválida")
    names = set()
    for item in data["models"]:
        if not isinstance(item, dict) or item.get("remote_host") or item.get("remote_model"):
            continue
        name = item.get("name") or item.get("model")
        if isinstance(name, str) and name.strip() and not name.endswith(("-cloud", ":cloud")):
            names.add(name.strip())
    return sorted(names, key=lambda name: (name.casefold(), name))


class OllamaModels(QObject):
    loaded = Signal(list)
    unavailable = Signal()

    def __init__(self, parent: QObject):
        super().__init__(parent)
        self.network = QNetworkAccessManager(self)
        self.network.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        self.reply: QNetworkReply | None = None

    def cancel(self) -> None:
        reply, self.reply = self.reply, None
        if reply is not None:
            reply.abort()
            reply.deleteLater()

    def load(self, endpoint: str) -> None:
        self.cancel()
        if not is_ollama_api(endpoint):
            self.unavailable.emit()
            return
        try:
            validate(Settings(endpoint, "_", ""))
        except ValueError:
            self.unavailable.emit()
            return
        request = QNetworkRequest(QUrl(endpoint.rstrip("/") + "/tags"))
        request.setTransferTimeout(3000)
        request.setAttribute(
            QNetworkRequest.Attribute.RedirectPolicyAttribute,
            QNetworkRequest.RedirectPolicy.ManualRedirectPolicy,
        )
        reply = self.network.get(request)
        self.reply = reply
        reply.finished.connect(lambda: self._finish(reply))

    def _finish(self, reply: QNetworkReply) -> None:
        if self.reply is not reply:
            return
        self.reply = None
        status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        payload = bytes(reply.readAll())
        reply.deleteLater()
        try:
            if status != 200:
                raise ValueError("Falha ao consultar o Ollama")
            models = installed_models(payload)
        except (TypeError, ValueError):
            self.unavailable.emit()
        else:
            self.loaded.emit(models)
