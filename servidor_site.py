#!/usr/bin/env python3
"""Servidor HTTP estático do site público (painel do recrutador + carreiras).

Serve o diretório do projeto como o antigo `python3 -m http.server`, mas
bloqueia qualquer caminho dentro de `backend/` (segredos em `.env`, currículos
enviados por candidatos, etc.), `deploy/`, `.git/`, `__pycache__/`, qualquer
outro arquivo/pasta oculto (iniciado por "."), documentos `.md` e código
Python — nenhum desses deve ser acessível publicamente.
"""
import http.server
import http.client
import os
import posixpath
import socketserver
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit


RAIZ_PUBLICA = Path(__file__).resolve().parent
API_HOST = "127.0.0.1"
# Cada ambiente (produção 8001, desenvolvimento 8002) define a porta da sua
# própria API no serviço systemd — sem isso o site de desenvolvimento
# encaminharia /api para a API de produção.
API_PORTA = int(os.getenv("ARQ_RSIA_API_PORTA", "8001"))
_NOMES_SENSIVEIS = {".env", ".env.local", ".env.production", "id_rsa", "id_ed25519", "package.json", "package-lock.json"}
# Documentos do projeto (README, pendências, melhorias) e código Python
# (inclusive este servidor e sua versão compilada) descrevem a arquitetura,
# a operação e pendências de segurança: não são públicos.
_EXTENSOES_SENSIVEIS = {".bak", ".db", ".dump", ".key", ".md", ".pem", ".py", ".pyc", ".sql", ".sqlite"}
# Pastas internas: backend/ (segredos, currículos), deploy/ (script de
# publicação e unidades systemd) e o repositório git.
_PASTAS_RAIZ_BLOQUEADAS = {"backend", ".git", "deploy"}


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
    if (partes and partes[0] in _PASTAS_RAIZ_BLOQUEADAS) or any(p.startswith(".") or p == "__pycache__" for p in partes):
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
    """Arquivos públicos e proxy da API local.

    O navegador conversa sempre com a mesma origem (porta 8090). O servidor
    encaminha somente /api para o Uvicorn local (8001), portanto a porta da
    API não precisa ficar exposta na rede e não há CORS/mixed content entre
    painel HTTPS e API HTTP.
    """

    def _eh_api(self) -> bool:
        caminho = urlsplit(self.path).path
        return caminho == "/api" or caminho.startswith("/api/")

    def _encaminhar_api(self) -> None:
        tamanho = int(self.headers.get("Content-Length", "0"))
        corpo = self.rfile.read(tamanho) if tamanho else None
        cabecalhos = {
            nome: valor
            for nome, valor in self.headers.items()
            if nome.lower() not in {"host", "connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers", "transfer-encoding", "upgrade", "x-forwarded-for"}
        }
        # Sobrescreve em vez de confiar no valor enviado pelo navegador, para
        # que a auditoria da API receba o IP observado pelo próprio servidor.
        cabecalhos["X-Forwarded-For"] = self.client_address[0]
        conexao = http.client.HTTPConnection(API_HOST, API_PORTA, timeout=120)
        try:
            conexao.request(self.command, self.path, body=corpo, headers=cabecalhos)
            resposta = conexao.getresponse()
            self.send_response(resposta.status, resposta.reason)
            for nome, valor in resposta.getheaders():
                if nome.lower() not in {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers", "transfer-encoding", "upgrade"}:
                    self.send_header(nome, valor)
            self.end_headers()
            if self.command != "HEAD":
                while trecho := resposta.read(64 * 1024):
                    self.wfile.write(trecho)
                    self.wfile.flush()
        except OSError:
            # Diferente de uma falha de rede no browser, isto chega como JSON
            # ao painel e pode ser mostrado ao recrutador de forma clara.
            self.send_response(502, "API indisponível")
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", "73")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(b'{"detail":"A API do sistema esta indisponivel. Contate o administrador."}')
        finally:
            conexao.close()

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
        if self._eh_api():
            self._encaminhar_api()
            return
        if not self._permitido():
            self.send_error(404, "Not Found")
            return
        super().do_GET()

    def do_HEAD(self):
        if self._eh_api():
            self._encaminhar_api()
            return
        if not self._permitido():
            self.send_error(404, "Not Found")
            return
        super().do_HEAD()

    def do_POST(self): self._encaminhar_api() if self._eh_api() else self.send_error(404, "Not Found")
    def do_PUT(self): self._encaminhar_api() if self._eh_api() else self.send_error(404, "Not Found")
    def do_DELETE(self): self._encaminhar_api() if self._eh_api() else self.send_error(404, "Not Found")
    def do_PATCH(self): self._encaminhar_api() if self._eh_api() else self.send_error(404, "Not Found")
    def do_OPTIONS(self): self._encaminhar_api() if self._eh_api() else self.send_error(404, "Not Found")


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
