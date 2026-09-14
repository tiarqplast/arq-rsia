#!/usr/bin/env python3
"""Servidor HTTP estático do site público (painel do recrutador + carreiras).

Serve o diretório do projeto como o antigo `python3 -m http.server`, mas
bloqueia qualquer caminho dentro de `backend/` (segredos em `.env`, currículos
enviados por candidatos, etc.), `.git/` e qualquer outro arquivo/pasta oculto
(iniciado por ".") — nenhum desses deve ser acessível publicamente.
"""
import http.server
import socketserver
import sys


def _bloqueado(path: str) -> bool:
    caminho = path.split("?", 1)[0]
    partes = [p for p in caminho.split("/") if p]
    if partes and partes[0] == "backend":
        return True
    return any(p.startswith(".") for p in partes)


class HandlerSeguro(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        if _bloqueado(self.path):
            self.send_error(404, "Not Found")
            return
        super().do_GET()

    def do_HEAD(self):
        if _bloqueado(self.path):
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
