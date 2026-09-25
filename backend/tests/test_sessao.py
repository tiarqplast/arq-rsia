"""Expiração e invalidação de sessão (item 3 do tópico de testes da
PENDENCIAS_TECNICAS.md — inclui o item 4 do arquivo, contas desativadas)."""

from datetime import datetime, timedelta, timezone

import jwt

from app.config import JWT_ALGORITHM, JWT_SECRET


def test_login_local_com_senha_correta_funciona(client, criar_recrutador):
    criar_recrutador(email="joao@teste.com", senha="minhasenha")

    resposta = client.post("/api/auth/login", json={"email": "joao@teste.com", "senha": "minhasenha"})

    assert resposta.status_code == 200
    assert resposta.json()["access_token"]


def test_login_com_senha_errada_retorna_401_sem_tentar_ad(client, criar_recrutador):
    # AD_SERVERS/AD_DOMAIN/AD_BASE_DN estão vazios no ambiente de teste (ver
    # conftest.py) — se o código tentasse mesmo assim um bind LDAP real, o
    # teste ficaria lento/travado em vez de simplesmente falhar rápido.
    criar_recrutador(email="joao@teste.com", senha="minhasenha")

    resposta = client.post("/api/auth/login", json={"email": "joao@teste.com", "senha": "errada"})

    assert resposta.status_code == 401


def test_login_conta_inativa_retorna_401(client, criar_recrutador):
    criar_recrutador(email="inativo@teste.com", senha="minhasenha", ativo=False)

    resposta = client.post("/api/auth/login", json={"email": "inativo@teste.com", "senha": "minhasenha"})

    assert resposta.status_code == 401


def test_desativar_conta_corta_acesso_de_token_ja_emitido(client, db_session, criar_recrutador, token_recrutador):
    recrutador = criar_recrutador(ativo=True)
    headers = token_recrutador(recrutador)
    assert client.get("/api/auth/me", headers=headers).status_code == 200

    recrutador.ativo = False
    db_session.commit()

    resposta = client.get("/api/auth/me", headers=headers)
    assert resposta.status_code == 401


def test_token_expirado_retorna_401(client, criar_recrutador):
    recrutador = criar_recrutador()
    payload = {
        "sub": str(recrutador.id),
        "email": recrutador.email,
        "tipo": "recrutador",
        "exp": datetime.now(timezone.utc) - timedelta(minutes=1),
    }
    token_expirado = jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)

    resposta = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token_expirado}"})

    assert resposta.status_code == 401


def test_token_de_candidato_emitido_pelo_login_antigo_nao_acessa_rota_de_recrutador(client, criar_candidato):
    # O login de candidato foi removido, mas um token emitido antes (mesma
    # chave, "tipo": "candidato") pode ainda não ter vencido.
    candidato = criar_candidato()
    payload = {"sub": str(candidato.id), "email": candidato.email, "tipo": "candidato",
               "exp": datetime.now(timezone.utc) + timedelta(minutes=30)}
    token = jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)

    resposta = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})

    assert resposta.status_code == 401


def test_rotas_de_candidatura_com_login_foram_removidas(client):
    assert client.post("/api/candidatos/login", json={"identificador": "a@b.com", "senha": "x"}).status_code in (404, 405)
    assert client.get("/api/candidatos/me").status_code in (401, 404, 405)
    assert client.post("/api/candidaturas", json={"vaga_id": 1}).status_code in (404, 405)
    assert client.get("/api/candidaturas/minhas").status_code in (401, 404, 405, 422)
