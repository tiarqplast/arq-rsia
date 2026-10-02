"""Normalização dos dados pessoais do candidato (app/dados_candidato.py): os
valores com "|" gravados por uma carga em lote não podem mais entrar por
nenhuma rota, e o script de correção acerta os já gravados."""
import importlib.util
import os
import sys
from datetime import date

import pytest
from sqlalchemy.orm import sessionmaker

from app.dados_candidato import DadoInvalido, normalizar_nascimento, normalizar_opcao
from app.models import AuditoriaEvento, Candidato

HOJE = date(2026, 10, 1)


@pytest.mark.parametrize("campo,entrada,esperado", [
    ("genero", "|Masculino", "Masculino"),
    ("genero", " masculino ", "Masculino"),
    ("genero", "• Feminino •", "Feminino"),
    ("genero", "prefiro nao informar", "Prefiro não informar"),
    ("genero", "M", "Masculino"),
    ("estado_civil", "Divorciado (a)", "Divorciado(a)"),
    ("estado_civil", "|casada", "Casado(a)"),
    ("estado_civil", "uniao estavel", "União estável"),
    ("pcd", "|nao", "Não"),
    ("possui_filhos", "|Mais de 1", "Mais de 1"),
    ("possui_filhos", "|1", "1"),
    ("possui_filhos", "sem filhos", "Não"),
    ("possui_filhos", "3", "Mais de 1"),
    ("genero", "", None),
    ("genero", "|", None),
    ("genero", None, None),
])
def test_normaliza_opcoes(campo, entrada, esperado):
    assert normalizar_opcao(campo, entrada) == esperado


@pytest.mark.parametrize("campo,entrada", [("genero", "Outro valor"), ("possui_filhos", "talvez"), ("pcd", "depende")])
def test_opcao_desconhecida_e_recusada(campo, entrada):
    with pytest.raises(DadoInvalido):
        normalizar_opcao(campo, entrada)


@pytest.mark.parametrize("entrada,esperado", [
    ("|22/05/1969", "22/05/1969"),
    ("2/5/1969", "02/05/1969"),
    ("22-05-1969", "22/05/1969"),
    ("1969-05-22", "22/05/1969"),
    (" 22/05/1969 • ", "22/05/1969"),
    ("", None),
])
def test_normaliza_nascimento(entrada, esperado):
    assert normalizar_nascimento(entrada, hoje=HOJE) == esperado


@pytest.mark.parametrize("entrada", ["|15/09/1673", "31/02/1990", "22/05/2020", "maio de 1969", "22/05/69"])
def test_nascimento_invalido_e_recusado(entrada):
    with pytest.raises(DadoInvalido):
        normalizar_nascimento(entrada, hoje=HOJE)


def test_cadastro_publico_grava_valores_normalizados(client, db_session):
    resposta = client.post("/api/candidatos/cadastro", data={
        "nome": "Fulano de Tal", "email": "fulano@teste.com", "cpf": "111.111.111-11",
        "consentimento_privacidade": "true",
        "genero": "|Masculino", "nascimento": "|22/05/1969", "possui_filhos": "|1", "estado_civil": "casado",
    })
    assert resposta.status_code == 201
    candidato = db_session.query(Candidato).one()
    assert (candidato.genero, candidato.nascimento, candidato.possui_filhos, candidato.estado_civil) == (
        "Masculino", "22/05/1969", "1", "Casado(a)",
    )


def test_cadastro_publico_recusa_data_invalida(client):
    resposta = client.post("/api/candidatos/cadastro", data={
        "nome": "Fulano", "email": "f@teste.com", "cpf": "55555555555", "consentimento_privacidade": "true",
        "nascimento": "15/09/1673",
    })
    assert resposta.status_code == 400
    assert "nascimento" in resposta.json()["detail"]


def test_importacao_normaliza_e_recusa_valor_desconhecido(client, criar_recrutador, token_recrutador, db_session):
    headers = token_recrutador(criar_recrutador())

    def importar(**dados):
        return client.post(
            "/api/candidatos/importar-curriculo", headers=headers,
            data={"nome": "Ana Souza", "email": "ana@teste.com", "origem_autorizada": "true", **dados},
            files={"curriculo": ("curriculo.pdf", b"%PDF-1.4 conteudo", "application/pdf")},
        )

    recusada = importar(genero="Outro valor")
    assert recusada.status_code == 400
    assert "gênero" in recusada.json()["detail"]

    assert importar(genero="|Masculino", nascimento="|19/06/1964", pcd="nao").status_code == 201
    candidato = db_session.query(Candidato).one()
    assert (candidato.genero, candidato.nascimento, candidato.pcd) == ("Masculino", "19/06/1964", "Não")


def test_edicao_normaliza_os_campos(client, criar_recrutador, token_recrutador, criar_candidato, db_session):
    candidato = criar_candidato(genero="|Masculino", nascimento="|22/05/1969")
    resposta = client.put(
        f"/api/candidatos/{candidato.id}", headers=token_recrutador(criar_recrutador()),
        json={"nome": candidato.nome, "email": candidato.email, "cpf": candidato.cpf,
              "genero": "|Masculino", "nascimento": "|22/05/1969", "possui_filhos": "|Mais de 1"},
    )
    assert resposta.status_code == 200
    db_session.expire_all()
    atualizado = db_session.get(Candidato, candidato.id)
    assert (atualizado.genero, atualizado.nascimento, atualizado.possui_filhos) == ("Masculino", "22/05/1969", "Mais de 1")


def test_script_corrige_e_lista_o_que_precisa_de_revisao(db_session, criar_candidato, monkeypatch, capsys):
    afetado = criar_candidato(genero="|Masculino", nascimento="|22/05/1969", possui_filhos="|1", estado_civil="Casado(a)")
    sem_correcao = criar_candidato(nascimento="|15/09/1673")
    correto = criar_candidato(genero="Feminino", nascimento="01/02/1990")

    caminho = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "normalizar_dados_candidatos.py")
    spec = importlib.util.spec_from_file_location("normalizar_dados_candidatos", caminho)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    monkeypatch.setattr(script, "SessionLocal", sessionmaker(bind=db_session.bind))

    monkeypatch.setattr(sys, "argv", ["script"])
    script.main()
    saida = capsys.readouterr().out
    assert "3 valor(es) a normalizar" in saida
    assert f"candidato #{sem_correcao.id}" in saida and "Revisar manualmente (1)" in saida
    db_session.expire_all()
    assert db_session.get(Candidato, afetado.id).genero == "|Masculino"

    monkeypatch.setattr(sys, "argv", ["script", "--aplicar"])
    script.main()
    db_session.expire_all()
    corrigido = db_session.get(Candidato, afetado.id)
    assert (corrigido.genero, corrigido.nascimento, corrigido.possui_filhos) == ("Masculino", "22/05/1969", "1")
    assert db_session.get(Candidato, sem_correcao.id).nascimento == "|15/09/1673"
    assert db_session.get(Candidato, correto.id).genero == "Feminino"
    assert db_session.query(AuditoriaEvento).filter(AuditoriaEvento.acao == "normalizou cadastro").count() == 1
