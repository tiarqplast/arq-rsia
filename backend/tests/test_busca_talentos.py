"""Busca inteligente do Banco de Talentos (app/busca_talentos.py)."""
import json
from datetime import datetime

import pytest

import app.busca_talentos as busca_talentos
from app.llm_gateway import ResultadoLLM
from app.models import CandidatoExperiencia
from app.perfil_profissional import normalizar_busca

INDEXADO = datetime(2026, 9, 30)


@pytest.fixture()
def com_experiencias(db_session, criar_candidato):
    def _criar(empresas, texto=None, indexado=True, **campos):
        candidato = criar_candidato(curriculo_arquivo="cv.pdf", curriculo_texto=normalizar_busca(texto),
                                    perfil_indexado_em=INDEXADO if indexado else None, **campos)
        for ordem, (empresa, cargo) in enumerate(empresas):
            db_session.add(CandidatoExperiencia(candidato_id=candidato.id, empresa=empresa, cargo=cargo,
                                                empresa_normalizada=normalizar_busca(empresa), ordem=ordem))
        db_session.commit()
        return candidato

    return _criar


@pytest.mark.parametrize("procurada, empresa", [
    ("Plasnew", "Plasnew Indústria e Comércio Ltda"),
    ("Plas New", "PLASNEW"),
    ("Plásticos MB", "MB Plásticos Ltda"),
    ("Jaguar Plasticos", "Jaguar Ind. e Com."),
    ("Rischioto", "Rischiotto Embalagens"),
    ("Injeplastec", "Inje-Plastec"),
])
def test_empresa_casa_com_variacoes(procurada, empresa):
    assert busca_talentos.empresa_casa(normalizar_busca(procurada), normalizar_busca(empresa))


@pytest.mark.parametrize("procurada, empresa", [
    ("Plásticos MB", "MB Engenharia"),
    ("Plásticos MB", "MG Plásticos"),
    ("Injetemp", "Injeplastec"),
    ("São Bernardo", "Mercado Bernardão"),
])
def test_empresa_nao_casa_com_nomes_diferentes(procurada, empresa):
    assert not busca_talentos.empresa_casa(normalizar_busca(procurada), normalizar_busca(empresa))


def test_experiencia_extraida_e_evidencia_forte(db_session, com_experiencias):
    candidato = com_experiencias([("Plasnew Ltda", "Operador de Injetora")])

    [resultado] = busca_talentos.buscar(db_session, busca_talentos.normalizar_filtros({"empresas": ["Plasnew", "Jaguar"]}))

    assert resultado["candidato"].id == candidato.id
    assert resultado["evidencias"] == [{
        "criterio": "empresas", "valor": "Plasnew", "forca": "forte",
        "trecho": "Plasnew Ltda — Operador de Injetora",
    }]


def test_endereco_e_faculdade_nao_contam_quando_curriculo_ja_foi_indexado(db_session, com_experiencias):
    com_experiencias([("ACG do Brasil", None)],
                     texto="Rua X, São Bernardo do Campo - SP. Engenharia Química - Faculdade São Bernardo")

    assert busca_talentos.buscar(db_session, busca_talentos.normalizar_filtros({"empresas": ["São Bernardo"]})) == []


def test_curriculo_nao_indexado_usa_mencao_como_evidencia_fraca(db_session, com_experiencias):
    com_experiencias([], texto="Trabalhei 5 anos na Injetemp como operador.", indexado=False)

    [resultado] = busca_talentos.buscar(db_session, busca_talentos.normalizar_filtros({"empresas": ["Injetemp"]}))

    assert resultado["evidencias"][0]["forca"] == "fraca"
    assert "na injetemp como" in resultado["evidencias"][0]["trecho"]


def test_criterios_diferentes_se_somam(db_session, com_experiencias):
    certo = com_experiencias([("Plasnew", "Operador de Máquina Injetora")], cidade="Sorocaba")
    com_experiencias([("Plasnew", "Auxiliar Administrativo")], cidade="Sorocaba")
    com_experiencias([("Plasnew", "Operador de Injetora")], cidade="Itu")

    filtros = busca_talentos.normalizar_filtros({"empresas": ["Plasnew"], "cargos": ["operador injetora"], "cidades": ["Sorocaba"]})
    resultados = busca_talentos.buscar(db_session, filtros)

    assert [r["candidato"].id for r in resultados] == [certo.id]
    assert resultados[0]["pontuacao"] == 6


def test_ultima_empresa_do_cadastro_conta_sem_indice(db_session, criar_candidato):
    candidato = criar_candidato(ultima_empresa="XPlast Embalagens", estado="São Paulo")

    filtros = busca_talentos.normalizar_filtros({"empresas": ["X-Plast"], "estados": ["SP"]})
    [resultado] = busca_talentos.buscar(db_session, filtros)

    assert resultado["candidato"].id == candidato.id
    assert [e["forca"] for e in resultado["evidencias"]] == ["forte", "forte"]


def _ia_interpreta(monkeypatch, filtros):
    chamadas = []

    def _fake(prompt, **kwargs):
        chamadas.append(prompt)
        return ResultadoLLM(texto=json.dumps(filtros), modo_solicitado="automatico", provedor_usado="local",
                            modelo_usado="teste", fallback_utilizado=False, duracao_ms=1)

    monkeypatch.setattr(busca_talentos, "gerar_texto_llm", _fake)
    return chamadas


def test_endpoint_interpreta_lista_colada(client, criar_recrutador, token_recrutador, com_experiencias, monkeypatch):
    candidato = com_experiencias([("Injetemp Ltda", "Líder de Produção")])
    chamadas = _ia_interpreta(monkeypatch, {"empresas": ["Plasnew", "Injetemp"], "cargos": []})

    resposta = client.post("/api/candidatos/busca-inteligente", json={"consulta": "Plasnew\nInjetemp"},
                           headers=token_recrutador(criar_recrutador()))

    assert resposta.status_code == 200, resposta.text
    dados = resposta.json()
    assert "Plasnew\nInjetemp" in chamadas[0]
    assert dados["filtros"]["empresas"] == ["Plasnew", "Injetemp"]
    assert dados["pontuacao_maxima"] == 2
    assert dados["nao_indexados"] == 0
    assert [r["candidato"]["id"] for r in dados["resultados"]] == [candidato.id]


def test_endpoint_com_filtros_revisados_nao_chama_ia(client, criar_recrutador, token_recrutador, com_experiencias, monkeypatch):
    com_experiencias([("Plasnew", None)])
    chamadas = _ia_interpreta(monkeypatch, {})

    resposta = client.post("/api/candidatos/busca-inteligente",
                           json={"consulta": "ignorada", "filtros": {"empresas": ["Plasnew"]}},
                           headers=token_recrutador(criar_recrutador()))

    assert resposta.status_code == 200
    assert len(resposta.json()["resultados"]) == 1
    assert chamadas == []


def test_endpoint_sem_criterio_reconhecido_retorna_422(client, criar_recrutador, token_recrutador, monkeypatch):
    _ia_interpreta(monkeypatch, {"empresas": []})

    resposta = client.post("/api/candidatos/busca-inteligente", json={"consulta": "bom dia"},
                           headers=token_recrutador(criar_recrutador()))

    assert resposta.status_code == 422


def test_endpoint_exige_permissao_do_banco_de_talentos(client, criar_recrutador, criar_perfil_acesso, token_recrutador):
    criar_perfil_acesso("sem_banco", banco_talentos="nenhum")

    resposta = client.post("/api/candidatos/busca-inteligente", json={"filtros": {"empresas": ["Plasnew"]}},
                           headers=token_recrutador(criar_recrutador(perfil="sem_banco")))

    assert resposta.status_code == 403
