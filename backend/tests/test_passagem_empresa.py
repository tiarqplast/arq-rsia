"""Alerta de candidato que já trabalhou na Arqplast (app/passagem_empresa.py)."""
import json

import pytest

import app.passagem_empresa as passagem_empresa
from app.llm_gateway import ResultadoLLM
from app.models import Candidato

EXPERIENCIA = "Experiência: Usinil (peças agrícolas), Arqplast (injeção de plásticos), Fiver (aramados)."
CARTA = "Meu objetivo na Arqplast é contribuir como Gerente Industrial."


def _ia_responde(monkeypatch, trabalhou, trecho_numero=1):
    chamadas = []

    def _fake(prompt, **kwargs):
        chamadas.append(prompt)
        texto = json.dumps({"trabalhou_na_empresa": trabalhou, "trecho_numero": trecho_numero})
        return ResultadoLLM(texto=texto, modo_solicitado="automatico", provedor_usado="local",
                            modelo_usado="teste", fallback_utilizado=False, duracao_ms=1)

    monkeypatch.setattr(passagem_empresa, "gerar_texto_llm", _fake)
    return chamadas


@pytest.mark.parametrize("texto", ["ARQPLAST", "Arq Plast Indústria", "arq-plast", "Arqplást"])
def test_reconhece_variacoes_do_nome(texto):
    assert passagem_empresa.trechos_com_mencao(f"Trabalhei na {texto} de 2015 a 2018.")


def test_nao_confunde_palavras_parecidas():
    assert passagem_empresa.trechos_com_mencao("Arquiteto; plástico reciclado; Arquivo morto.") == []


def test_ultima_empresa_arqplast_confirma_sem_chamar_ia(monkeypatch):
    chamadas = _ia_responde(monkeypatch, trabalhou=False)

    resultado = passagem_empresa.verificar("Arqplast Ind. e Com.", "")

    assert resultado == ("sim", "Última empresa informada: Arqplast Ind. e Com.")
    assert chamadas == []


def test_curriculo_sem_mencao_nao_chama_ia(monkeypatch):
    chamadas = _ia_responde(monkeypatch, trabalhou=True)

    assert passagem_empresa.verificar("Tigre", "10 anos na Tigre e na Amanco.") == ("nao", None)
    assert chamadas == []


def test_experiencia_confirmada_pela_ia_traz_o_trecho(monkeypatch):
    _ia_responde(monkeypatch, trabalhou=True)

    situacao, trecho = passagem_empresa.verificar(None, EXPERIENCIA)

    assert situacao == "sim"
    assert "Arqplast (injeção de plásticos)" in trecho


def test_carta_de_apresentacao_nao_gera_alerta(monkeypatch):
    chamadas = _ia_responde(monkeypatch, trabalhou=False)

    assert passagem_empresa.verificar(None, CARTA) == ("nao", None)
    assert "Meu objetivo na Arqplast" in chamadas[0]


def _candidatar(client, vaga, texto_curriculo, monkeypatch):
    monkeypatch.setattr(passagem_empresa, "extrair_texto_curriculo", lambda caminho: texto_curriculo)
    return client.post(
        "/api/candidatos/cadastro",
        data={"nome": "Fulano de Tal", "email": "fulano@teste.com", "cpf": "111.111.111-11",
              "consentimento_privacidade": "true", "vaga_id": vaga.id},
        files={"curriculo": ("curriculo.pdf", b"%PDF-1.4 fake", "application/pdf")},
    )


def test_cadastro_publico_de_ex_colaborador_mostra_alerta_no_pipeline(client, criar_vaga, criar_recrutador, token_recrutador, monkeypatch):
    vaga = criar_vaga(status="publicada")
    _ia_responde(monkeypatch, trabalhou=True)

    assert _candidatar(client, vaga, EXPERIENCIA, monkeypatch).status_code == 201

    [item] = client.get(f"/api/candidaturas?vaga_id={vaga.id}", headers=token_recrutador(criar_recrutador())).json()
    assert item["candidato_passagem_empresa"] == "sim"
    assert "Arqplast (injeção de plásticos)" in item["candidato_passagem_empresa_trecho"]


def test_falha_da_ia_deixa_sem_verificar_em_vez_de_alertar(client, criar_vaga, db_session, monkeypatch):
    vaga = criar_vaga(status="publicada")  # gerar_texto_llm padrão dos testes sempre falha

    assert _candidatar(client, vaga, EXPERIENCIA, monkeypatch).status_code == 201

    db_session.expire_all()
    assert db_session.query(Candidato).one().passagem_empresa is None


def test_editar_ultima_empresa_para_arqplast_gera_alerta(client, criar_recrutador, token_recrutador, db_session):
    candidato = Candidato(nome="Beltrano", email="beltrano@teste.com", cpf="22222222222", passagem_empresa="nao")
    db_session.add(candidato)
    db_session.commit()
    admin = criar_recrutador()
    dados = client.get(f"/api/candidatos/{candidato.id}", headers=token_recrutador(admin)).json()
    dados["ultima_empresa"] = "Arqplast"

    resposta = client.put(f"/api/candidatos/{candidato.id}", json=dados, headers=token_recrutador(admin))

    assert resposta.status_code == 200
    db_session.expire_all()
    assert db_session.get(Candidato, candidato.id).passagem_empresa == "sim"
