"""Índice de experiências da busca inteligente (app/perfil_profissional.py)."""
import json

import pytest

import app.perfil_profissional as perfil_profissional
from app.llm_gateway import ResultadoLLM
from app.models import Candidato, CandidatoExperiencia

EXPERIENCIAS = [
    {"empresa": "Plasnew Indústria Ltda", "cargo": "Operador de Injetora", "cidade": "Sorocaba", "inicio": "2019", "fim": "atual"},
    {"empresa": "Jaguar Plásticos", "cargo": None, "cidade": None, "inicio": "2015", "fim": "2018"},
]


def _ia_responde(monkeypatch, experiencias=EXPERIENCIAS, texto=None):
    def _fake(prompt, **kwargs):
        resposta = texto if texto is not None else json.dumps({"experiencias": experiencias})
        return ResultadoLLM(texto=resposta, modo_solicitado="automatico", provedor_usado="local",
                            modelo_usado="teste", fallback_utilizado=False, duracao_ms=1)

    monkeypatch.setattr(perfil_profissional, "gerar_texto_llm", _fake)


def test_normalizar_busca_remove_acento_e_pontuacao():
    assert perfil_profissional.normalizar_busca("  PLÁSTICOS-MB  Ind. & Com.") == "plasticos mb ind com"


def test_resposta_cercada_de_texto_e_aceita():
    texto = "Claro! ```json\n" + json.dumps({"experiencias": EXPERIENCIAS}) + "\n``` Espero ter ajudado."
    assert [e["empresa"] for e in perfil_profissional.extrair_resposta(texto)] == ["Plasnew Indústria Ltda", "Jaguar Plásticos"]


def test_itens_sem_empresa_sao_descartados():
    texto = json.dumps({"experiencias": [{"empresa": "null"}, {"empresa": " "}, "texto solto", {"empresa": "Injetemp", "cargo": "null"}]})
    assert perfil_profissional.extrair_resposta(texto) == [
        {"empresa": "Injetemp", "cargo": None, "cidade": None, "inicio": None, "fim": None}
    ]


@pytest.mark.parametrize("texto", ["sem json", '{"outra_chave": []}', '{"experiencias": "Plasnew"}'])
def test_resposta_fora_do_contrato_e_rejeitada(texto):
    with pytest.raises(ValueError):
        perfil_profissional.extrair_resposta(texto)


def test_upload_no_cadastro_indexa_experiencias(client, criar_vaga, db_session, monkeypatch):
    _ia_responde(monkeypatch)
    monkeypatch.setattr(perfil_profissional, "extrair_texto_curriculo", lambda caminho, limite: "Experiência: Plasnew, Jaguar Plásticos.")

    resposta = client.post(
        "/api/candidatos/cadastro",
        data={"nome": "Fulano de Tal", "email": "fulano@teste.com", "cpf": "111.111.111-11",
              "consentimento_privacidade": "true", "vaga_id": criar_vaga().id},
        files={"curriculo": ("curriculo.pdf", b"%PDF-1.4 fake", "application/pdf")},
    )

    assert resposta.status_code == 201
    db_session.expire_all()
    candidato = db_session.query(Candidato).one()
    assert candidato.perfil_indexado_em is not None
    assert candidato.curriculo_texto == "experiencia plasnew jaguar plasticos"
    experiencias = db_session.query(CandidatoExperiencia).order_by(CandidatoExperiencia.ordem).all()
    assert [(e.empresa_normalizada, e.cargo) for e in experiencias] == [
        ("plasnew industria ltda", "Operador de Injetora"),
        ("jaguar plasticos", None),
    ]


def test_falha_da_ia_guarda_texto_e_deixa_pendente(client, criar_candidato, db_session, monkeypatch):
    candidato = criar_candidato(curriculo_arquivo="cv.pdf")  # gerar_texto_llm padrão dos testes sempre falha
    monkeypatch.setattr(perfil_profissional, "extrair_texto_curriculo", lambda caminho, limite: "Trabalhei na Injetemp.")

    perfil_profissional.indexar_candidato(candidato.id)

    db_session.expire_all()
    candidato = db_session.get(Candidato, candidato.id)
    assert candidato.perfil_indexado_em is None
    assert candidato.curriculo_texto == "trabalhei na injetemp"


def test_curriculo_para_analise_curto_vai_inteiro(db_session, monkeypatch):
    candidato = Candidato(nome="Ana", email="ana@teste.com", curriculo_arquivo="ana.pdf")
    db_session.add(candidato)
    db_session.commit()
    monkeypatch.setattr(perfil_profissional, "extrair_texto_curriculo", lambda caminho, limite: "Currículo curto.")

    assert perfil_profissional.curriculo_para_analise(db_session, candidato) == "Currículo curto."


def test_curriculo_para_analise_longo_leva_experiencias_do_texto_inteiro(db_session, monkeypatch):
    candidato = Candidato(nome="Bia", email="bia@teste.com", curriculo_arquivo="bia.pdf")
    db_session.add(candidato)
    db_session.commit()
    db_session.add_all([
        CandidatoExperiencia(candidato_id=candidato.id, empresa_normalizada="x", ordem=ordem, **exp)
        for ordem, exp in enumerate(EXPERIENCIAS)
    ])
    db_session.commit()
    texto_longo = "a" * (perfil_profissional.CURRICULO_TEXTO_LIMITE + 500) + " Jaguar no fim"
    monkeypatch.setattr(perfil_profissional, "extrair_texto_curriculo", lambda caminho, limite: texto_longo)

    resultado = perfil_profissional.curriculo_para_analise(db_session, candidato)

    assert "Jaguar no fim" not in resultado
    assert "texto do currículo cortado" in resultado
    assert "- Operador de Injetora — Plasnew Indústria Ltda (Sorocaba, 2019 a atual)" in resultado
    assert "- cargo não informado — Jaguar Plásticos (2015 a 2018)" in resultado
