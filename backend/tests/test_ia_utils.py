import asyncio
import json

from app import ia_utils


class _RespostaOllamaFalsa:
    def __init__(self, linhas):
        self.linhas = linhas

    def raise_for_status(self):
        return None

    def iter_lines(self):
        return iter(self.linhas)

    def close(self):
        return None


class _ClienteOllamaFalso:
    def __init__(self, resposta):
        self.resposta = resposta

    def build_request(self, *args, **kwargs):
        return object()

    def send(self, *args, **kwargs):
        return self.resposta

    def close(self):
        return None


async def _ler_stream(resposta):
    # Starlette aceita str no iterador e faz a codificação ao enviar pela
    # rede. Aqui consumimos o iterador diretamente, então normalizamos como o
    # servidor ASGI faria em produção.
    pedacos = [pedaco async for pedaco in resposta.body_iterator]
    return b"".join(p.encode("utf-8") if isinstance(p, str) else p for p in pedacos)


def test_stream_salva_callback_somente_apos_sinal_de_conclusao(monkeypatch):
    salvos = []
    resposta_ollama = _RespostaOllamaFalsa([
        json.dumps({"message": {"content": "Análise completa."}, "done": True, "done_reason": "stop"}),
    ])
    monkeypatch.setattr(ia_utils.httpx, "Client", lambda **kwargs: _ClienteOllamaFalso(resposta_ollama))

    resposta = ia_utils.gerar_stream_ollama("prompt", ao_concluir=salvos.append)

    assert asyncio.run(_ler_stream(resposta)) == b"An\xc3\xa1lise completa."
    assert salvos == ["Análise completa."]


def test_stream_interrompido_nao_salva_texto_parcial(monkeypatch):
    salvos = []
    resposta_ollama = _RespostaOllamaFalsa([
        json.dumps({"message": {"content": "Análise interrompida"}, "done": False}),
    ])
    monkeypatch.setattr(ia_utils.httpx, "Client", lambda **kwargs: _ClienteOllamaFalso(resposta_ollama))

    resposta = ia_utils.gerar_stream_ollama("prompt", ao_concluir=salvos.append)

    assert asyncio.run(_ler_stream(resposta)) == b"An\xc3\xa1lise interrompida"
    assert salvos == []
