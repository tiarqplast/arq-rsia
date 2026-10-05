"""Notas de versão do painel: o arquivo é editado à mão a cada entrega, então
o teste trava a estrutura antes de chegar à tela."""

import re
from datetime import date

from app.routers.sistema import TIPOS_NOTA_VERSAO, carregar_notas_versao, carregar_versao_sistema


def test_estrutura_das_notas_de_versao():
    notas = carregar_notas_versao()
    assert notas, "notas_versao.json não pode ficar vazio"
    ids = [nota["id"] for nota in notas]
    assert len(ids) == len(set(ids)), "id repetido em notas_versao.json"
    for nota in notas:
        assert re.fullmatch(r"[a-z0-9-]+", nota["id"]), nota["id"]
        date.fromisoformat(nota["data"])
        assert nota["tipo"] in TIPOS_NOTA_VERSAO, nota["id"]
        for campo in ("titulo", "tela", "resumo"):
            assert isinstance(nota.get(campo), str) and nota[campo].strip(), f"{nota['id']}: {campo}"
        assert nota["como_usar"] and all(isinstance(passo, str) and passo.strip() for passo in nota["como_usar"]), nota["id"]


def test_notas_da_mais_recente_para_a_mais_antiga():
    datas = [nota["data"] for nota in carregar_notas_versao()]
    assert datas == sorted(datas, reverse=True)


def test_qualquer_recrutador_logado_le_as_notas(client, criar_recrutador, criar_perfil_acesso, token_recrutador):
    criar_perfil_acesso("sem_telas")
    headers = token_recrutador(criar_recrutador(perfil="sem_telas"))

    resposta = client.get("/api/sistema/notas-versao", headers=headers)

    assert resposta.status_code == 200
    assert resposta.json()[0]["id"] == carregar_notas_versao()[0]["id"]


def test_notas_exigem_login(client):
    assert client.get("/api/sistema/notas-versao").status_code in (401, 403)


def test_versao_semantica_do_sistema():
    assert re.fullmatch(r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?", carregar_versao_sistema())


def test_qualquer_recrutador_logado_le_a_versao(client, criar_recrutador, token_recrutador):
    headers = token_recrutador(criar_recrutador())

    resposta = client.get("/api/sistema/versao", headers=headers)

    assert resposta.status_code == 200
    assert resposta.json() == {"versao": carregar_versao_sistema()}


def test_versao_exige_login(client):
    assert client.get("/api/sistema/versao").status_code in (401, 403)
