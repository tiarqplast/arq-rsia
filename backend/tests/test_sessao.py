"""Expiração e invalidação de sessão (item 3 do tópico de testes da
PENDENCIAS_TECNICAS.md — inclui o item 4 do arquivo, contas desativadas)."""

from datetime import datetime, timedelta, timezone

import jwt

from app.config import JWT_ALGORITHM, JWT_SECRET
from app.models import AuditoriaEvento


def test_login_local_com_senha_correta_funciona(client, db_session, criar_recrutador):
    recrutador = criar_recrutador(email="joao@teste.com", senha="minhasenha")

    resposta = client.post(
        "/api/auth/login",
        json={"email": "joao@teste.com", "senha": "minhasenha"},
        headers={"User-Agent": "Navegador de teste"},
    )

    assert resposta.status_code == 200
    assert resposta.json()["access_token"]
    evento = db_session.query(AuditoriaEvento).one()
    assert evento.acao == "login realizado"
    assert evento.entidade == "sessao"
    assert evento.entidade_id == recrutador.id
    assert evento.responsavel == recrutador.nome
    assert "joao@teste.com" in evento.descricao
    assert "Navegador de teste" in evento.descricao
    assert "minhasenha" not in evento.descricao
    assert resposta.json()["access_token"] not in evento.descricao


def test_login_com_senha_errada_retorna_401_sem_tentar_ad(client, db_session, criar_recrutador):
    # AD_SERVERS/AD_DOMAIN/AD_BASE_DN estão vazios no ambiente de teste (ver
    # conftest.py) — se o código tentasse mesmo assim um bind LDAP real, o
    # teste ficaria lento/travado em vez de simplesmente falhar rápido.
    criar_recrutador(email="joao@teste.com", senha="minhasenha")

    resposta = client.post("/api/auth/login", json={"email": "joao@teste.com", "senha": "errada"})

    assert resposta.status_code == 401
    evento = db_session.query(AuditoriaEvento).one()
    assert evento.acao == "login recusado"
    assert evento.entidade == "sessao"
    assert evento.entidade_id is not None
    assert evento.responsavel == "joao@teste.com"
    assert "errada" not in evento.descricao


def test_logout_fica_registrado_na_auditoria(
    client, db_session, criar_recrutador, token_recrutador
):
    recrutador = criar_recrutador(email="logout@teste.com", nome="Usuário Logout")

    resposta = client.post(
        "/api/auth/logout",
        headers={**token_recrutador(recrutador), "User-Agent": "Navegador Logout"},
    )

    assert resposta.status_code == 200
    assert resposta.json() == {"ok": True}
    evento = db_session.query(AuditoriaEvento).one()
    assert evento.acao == "logout realizado"
    assert evento.entidade == "sessao"
    assert evento.entidade_id == recrutador.id
    assert evento.responsavel == "Usuário Logout"
    assert "logout@teste.com" in evento.descricao
    assert "Navegador Logout" in evento.descricao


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


def test_lista_de_usuarios_mostra_o_ultimo_login(client, db_session, criar_recrutador, token_recrutador):
    admin = criar_recrutador(email="admin@teste.com")
    usuario = criar_recrutador(email="maria@teste.com", senha="minhasenha", perfil="recrutador")
    assert client.post("/api/auth/login", json={"email": "maria@teste.com", "senha": "minhasenha"}).status_code == 200
    # Tentativa recusada depois do login não conta como acesso.
    assert client.post("/api/auth/login", json={"email": "maria@teste.com", "senha": "errada"}).status_code == 401
    login = db_session.query(AuditoriaEvento).filter_by(acao="login realizado").one()

    usuarios = {u["id"]: u for u in client.get("/api/recrutadores", headers=token_recrutador(admin)).json()}

    assert usuarios[usuario.id]["ultimo_acesso"] == login.criado_em.isoformat()
    assert usuarios[admin.id]["ultimo_acesso"] is None


def test_exclusao_de_usuario_fica_registrada_na_auditoria(client, db_session, criar_recrutador, token_recrutador):
    admin = criar_recrutador(email="admin@teste.com", nome="Admin Teste")
    usuario = criar_recrutador(email="sai@teste.com", nome="Usuário Que Sai", perfil="recrutador")
    usuario_id = usuario.id

    assert client.delete(f"/api/recrutadores/{usuario_id}", headers=token_recrutador(admin)).status_code == 204

    evento = db_session.query(AuditoriaEvento).filter_by(acao="excluiu usuário").one()
    assert evento.entidade == "usuario"
    assert evento.entidade_id == usuario_id
    assert evento.responsavel == "Admin Teste"
    assert "Usuário Que Sai" in evento.descricao and "sai@teste.com" in evento.descricao


def test_exclusao_recusada_nao_registra_auditoria(client, db_session, criar_recrutador, token_recrutador):
    admin = criar_recrutador(email="admin@teste.com")

    assert client.delete(f"/api/recrutadores/{admin.id}", headers=token_recrutador(admin)).status_code == 400
    assert db_session.query(AuditoriaEvento).filter_by(acao="excluiu usuário").count() == 0


def test_criacao_e_edicao_de_usuario_ficam_na_auditoria(
    client, db_session, criar_recrutador, criar_perfil_acesso, token_recrutador
):
    criar_perfil_acesso("recrutador")
    admin = token_recrutador(criar_recrutador(email="admin@teste.com", nome="Admin Teste"))

    criado = client.post("/api/recrutadores", headers=admin, json={
        "nome": "Novo Usuário", "email": "novo@teste.com", "login": "novo.usuario", "perfil": "recrutador",
    }).json()
    criacao = db_session.query(AuditoriaEvento).filter_by(acao="criou usuário").one()
    assert (criacao.entidade, criacao.entidade_id, criacao.responsavel) == ("usuario", criado["id"], "Admin Teste")
    assert "novo@teste.com" in criacao.descricao and "novo.usuario" in criacao.descricao

    # Reenviar o formulário sem mudanças não gera evento.
    sem_mudanca = {"nome": "Novo Usuário", "email": "novo@teste.com", "login": "novo.usuario", "perfil": "recrutador", "ativo": True}
    assert client.put(f"/api/recrutadores/{criado['id']}", headers=admin, json=sem_mudanca).status_code == 200
    assert db_session.query(AuditoriaEvento).filter_by(acao="editou usuário").count() == 0

    client.put(f"/api/recrutadores/{criado['id']}", headers=admin,
               json={**sem_mudanca, "nome": "Nome Corrigido", "ativo": False, "senha": "Segredo#123"})
    edicao = db_session.query(AuditoriaEvento).filter_by(acao="editou usuário").one()
    assert edicao.entidade_id == criado["id"] and edicao.responsavel == "Admin Teste"
    assert '"Novo Usuário" → "Nome Corrigido"' in edicao.descricao
    assert "conta desativada" in edicao.descricao and "senha local redefinida" in edicao.descricao
    assert "Segredo#123" not in edicao.descricao
