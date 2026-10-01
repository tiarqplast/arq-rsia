"""Seleção de provedor, fallback e validação do gateway da IAAP."""

import pytest
from fastapi import HTTPException

import app.llm_gateway as gateway


def test_modo_local_usa_apenas_ollama(monkeypatch):
    chamadas = []
    monkeypatch.setattr(gateway, "gerar_texto_ollama", lambda *args, **kwargs: chamadas.append("local") or "resposta local")
    monkeypatch.setattr(gateway, "_gerar_texto_secundario", lambda *args, **kwargs: chamadas.append("secundario") or "resposta externa")

    resultado = gateway.gerar_texto_llm("prompt", modo="local", tarefa="teste.local")

    assert resultado.texto == "resposta local"
    assert resultado.provedor_usado == "local"
    assert resultado.fallback_utilizado is False
    assert chamadas == ["local"]


def test_automatico_faz_fallback_quando_local_falha(monkeypatch):
    monkeypatch.setattr(gateway.config, "LLM_SECONDARY_CONFIGURED", True)
    monkeypatch.setattr(gateway.config, "LLM_SECONDARY_MODEL", "modelo-secundario")
    monkeypatch.setattr(gateway, "gerar_texto_ollama", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("indisponível")))
    monkeypatch.setattr(gateway, "_gerar_texto_secundario", lambda *args, **kwargs: "resposta válida")

    resultado = gateway.gerar_texto_llm(
        "prompt", modo="automatico", tarefa="teste.fallback",
        validar=lambda texto: texto == "resposta válida" or (_ for _ in ()).throw(ValueError("inválida")),
    )

    assert resultado.provedor_usado == "secundario"
    assert resultado.modelo_usado == "modelo-secundario"
    assert resultado.fallback_utilizado is True


def test_automatico_faz_fallback_quando_resposta_local_viola_contrato(monkeypatch):
    monkeypatch.setattr(gateway.config, "LLM_SECONDARY_CONFIGURED", True)
    monkeypatch.setattr(gateway.config, "LLM_SECONDARY_MODEL", "modelo-secundario")
    monkeypatch.setattr(gateway, "gerar_texto_ollama", lambda *args, **kwargs: "formato incorreto")
    monkeypatch.setattr(gateway, "_gerar_texto_secundario", lambda *args, **kwargs: '{"ok": true}')

    resultado = gateway.gerar_texto_llm(
        "prompt", modo="automatico", tarefa="teste.contrato",
        validar=lambda texto: texto.startswith("{") or (_ for _ in ()).throw(ValueError("JSON inválido")),
    )

    assert resultado.texto == '{"ok": true}'
    assert resultado.fallback_utilizado is True


def test_modo_secundario_exige_configuracao(monkeypatch):
    monkeypatch.setattr(gateway.config, "LLM_SECONDARY_CONFIGURED", False)

    with pytest.raises(HTTPException) as erro:
        gateway.normalizar_modo_llm("secundario")

    assert erro.value.status_code == 503


def test_secundario_respeita_piso_configurado_de_tokens(monkeypatch):
    requisicao = {}

    class Resposta:
        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"content": "ok"}}]}

    class Cliente:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def post(self, url, headers, json):
            requisicao.update(json)
            return Resposta()

    monkeypatch.setattr(gateway.config, "LLM_SECONDARY_MIN_OUTPUT_TOKENS", 4096)
    monkeypatch.setattr(gateway.httpx, "Client", Cliente)

    assert gateway._gerar_texto_secundario("prompt", num_predict=900, temperature=0.2) == "ok"
    assert requisicao["max_tokens"] == 4096


def test_endpoint_configuracao_requer_login_e_informa_disponibilidade(client, criar_recrutador, token_recrutador):
    assert client.get("/api/ia/configuracao").status_code == 401

    admin = criar_recrutador()
    resposta = client.get("/api/ia/configuracao", headers=token_recrutador(admin))

    assert resposta.status_code == 200
    assert resposta.json()["modo_padrao"] == "automatico"
    assert resposta.json()["secundario_configurado"] is False


def _cliente_secundario_falso(monkeypatch, resposta: dict, requisicao: dict):
    class Resposta:
        def raise_for_status(self):
            return None

        def json(self):
            return resposta

    class Cliente:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def post(self, url, headers, json):
            requisicao.update(json)
            return Resposta()

    monkeypatch.setattr(gateway.httpx, "Client", Cliente)


def test_secundario_envia_nivel_de_raciocinio_configurado(monkeypatch):
    requisicao = {}
    _cliente_secundario_falso(monkeypatch, {"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]}, requisicao)
    monkeypatch.setattr(gateway.config, "LLM_SECONDARY_REASONING_EFFORT", "none")

    assert gateway._gerar_texto_secundario("prompt", num_predict=900, temperature=0.2) == "ok"
    assert requisicao["reasoning_effort"] == "none"

    requisicao.clear()
    monkeypatch.setattr(gateway.config, "LLM_SECONDARY_REASONING_EFFORT", "")
    gateway._gerar_texto_secundario("prompt", num_predict=900, temperature=0.2)
    assert "reasoning_effort" not in requisicao


def test_secundario_cortado_pelo_limite_de_tokens_explica_o_motivo(monkeypatch):
    _cliente_secundario_falso(
        monkeypatch, {"choices": [{"message": {"content": '{"criterios": {"a": 1}, "pontos'}, "finish_reason": "length"}]}, {})

    with pytest.raises(HTTPException) as erro:
        gateway._gerar_texto_secundario("prompt", num_predict=900, temperature=0.2)

    assert "cortada pelo limite de tokens" in erro.value.detail
