#!/usr/bin/env python3
"""Servidor HTTP estático do site público (painel do recrutador + carreiras).

Serve o diretório do projeto como o antigo `python3 -m http.server`, mas
bloqueia qualquer caminho dentro de `backend/` (segredos em `.env`, currículos
enviados por candidatos, etc.), `.git/` e qualquer outro arquivo/pasta oculto
(iniciado por ".") — nenhum desses deve ser acessível publicamente.
"""
import http.server
import os
import posixpath
import socketserver
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit


RAIZ_PUBLICA = Path(__file__).resolve().parent
_NOMES_SENSIVEIS = {".env", ".env.local", ".env.production", "id_rsa", "id_ed25519"}
_EXTENSOES_SENSIVEIS = {".bak", ".db", ".dump", ".key", ".pem", ".sql", ".sqlite"}


def _decodificar_caminho(path: str) -> str:
    """Decodifica repetidamente para impedir bypass por %252f, %252e etc."""
    atual = urlsplit(path).path
    for _ in range(5):
        novo = unquote(atual)
        if novo == atual:
            break
        atual = novo
    return atual.replace("\\", "/")


def _caminho_publico(path: str) -> Path | None:
    caminho = _decodificar_caminho(path)
    if "\x00" in caminho:
        return None
    normalizado = posixpath.normpath("/" + caminho).lstrip("/")
    partes = [p for p in normalizado.split("/") if p and p != "."]
    if (partes and partes[0] in {"backend", ".git"}) or any(p.startswith(".") for p in partes):
        return None
    if partes and (partes[-1].lower() in _NOMES_SENSIVEIS or Path(partes[-1]).suffix.lower() in _EXTENSOES_SENSIVEIS):
        return None
    candidato = (RAIZ_PUBLICA.joinpath(*partes)).resolve()
    try:
        candidato.relative_to(RAIZ_PUBLICA)
    except ValueError:
        return None
    return candidato


class HandlerSeguro(http.server.SimpleHTTPRequestHandler):
    def _permitido(self) -> bool:
        return _caminho_publico(self.path) is not None

    def translate_path(self, path: str) -> str:
        candidato = _caminho_publico(path)
        return str(candidato) if candidato is not None else str(RAIZ_PUBLICA / "__not_found__")

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        super().end_headers()

    def do_GET(self):
        if not self._permitido():
            self.send_error(404, "Not Found")
            return
        super().do_GET()

    def do_HEAD(self):
        if not self._permitido():
            self.send_error(404, "Not Found")
            return
        super().do_HEAD()


class ServidorSeguro(socketserver.ThreadingMixIn, http.server.HTTPServer):
    # ThreadingMixIn é essencial aqui — sem ele (TCPServer puro) o servidor
    # atende uma conexão por vez, então um único cliente lento/travado (ou
    # até uma aba de navegador com keep-alive) bloqueia o site inteiro para
    # todo mundo. `python3 -m http.server` já usa isso por padrão desde o
    # Python 3.7 (ThreadingHTTPServer); reproduzimos aqui manualmente porque
    # este script substitui aquele módulo para poder bloquear backend/.
    allow_reuse_address = True
    daemon_threads = True


if __name__ == "__main__":
    porta = int(sys.argv[1]) if len(sys.argv) > 1 else 8090
    with ServidorSeguro(("0.0.0.0", porta), HandlerSeguro) as httpd:
        httpd.serve_forever()
