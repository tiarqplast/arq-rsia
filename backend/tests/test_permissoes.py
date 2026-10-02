"""Permissões de Ver/Editar e bloqueio de acesso direto à API (item 7,
primeiro tópico da PENDENCIAS_TECNICAS.md)."""

from app.models import PerfilAcesso


def test_sem_token_retorna_401(client):
    resposta = client.get("/api/candidatos")
    assert resposta.status_code == 401


def test_token_invalido_retorna_401(client):
    resposta = client.get("/api/candidatos", headers={"Authorization": "Bearer token-invalido"})
    assert resposta.status_code == 401


def test_perfil_sem_permissao_bloqueia_leitura(client, criar_recrutador, criar_perfil_acesso, token_recrutador):
    criar_perfil_acesso("sem_banco_talentos", banco_talentos="nenhum")
    recrutador = criar_recrutador(perfil="sem_banco_talentos")

    resposta = client.get("/api/candidatos", headers=token_recrutador(recrutador))

    assert resposta.status_code == 403


def test_perfil_visualizar_le_mas_nao_edita(client, criar_recrutador, criar_perfil_acesso, token_recrutador):
    criar_perfil_acesso("vagas_so_ver", vagas="visualizar")
    recrutador = criar_recrutador(perfil="vagas_so_ver")
    headers = token_recrutador(recrutador)

    payload = {
        "titulo": "Vaga qualquer",
        "area": "Produção",
        "descricao": "desc",
        "requisitos_indispensaveis": "req",
        "status": "rascunho",
    }
    resposta_criar = client.post("/api/vagas", json=payload, headers=headers)
    assert resposta_criar.status_code == 403

    # A mesma permissão "visualizar" já é suficiente para listar (GET).
    resposta_listar = client.get("/api/vagas?status=all", headers=headers)
    assert resposta_listar.status_code == 200


def test_perfil_editar_pode_criar_e_editar(client, criar_recrutador, criar_perfil_acesso, token_recrutador):
    criar_perfil_acesso("vagas_editar", vagas="editar")
    recrutador = criar_recrutador(perfil="vagas_editar")
    headers = token_recrutador(recrutador)

    payload = {
        "titulo": "Vaga qualquer",
        "area": "Produção",
        "descricao": "desc",
        "requisitos_indispensaveis": "req",
        "status": "rascunho",
    }
    resposta = client.post("/api/vagas", json=payload, headers=headers)
    assert resposta.status_code == 201


def test_admin_tem_acesso_total_mesmo_sem_perfil_acesso_cadastrado(client, criar_recrutador, token_recrutador):
    # Perfil "admin" tem acesso total mesmo sem nenhum PerfilAcesso salvo —
    # ver permissoes_recrutador() em security.py.
    admin = criar_recrutador(perfil="admin")
    headers = token_recrutador(admin)

    assert client.get("/api/candidatos", headers=headers).status_code == 200
    assert client.get("/api/vagas?status=all", headers=headers).status_code == 200


def test_gerar_descricao_ia_exige_permissao_de_editar_perfis_vaga(client, criar_recrutador, criar_perfil_acesso, token_recrutador):
    criar_perfil_acesso("perfis_vaga_ver", perfis_vaga="visualizar")
    recrutador = criar_recrutador(perfil="perfis_vaga_ver")

    resposta = client.post(
        "/api/perfis-vaga/gerar-descricao",
        json={"titulo": "Analista de RH"},
        headers=token_recrutador(recrutador),
    )

    # exigir_permissao roda antes do corpo do endpoint — não precisa mockar
    # o Ollama para confirmar que a permissão insuficiente barra a chamada.
    assert resposta.status_code == 403


def test_admin_pode_configurar_permissao_da_agenda(client, db_session, criar_recrutador, token_recrutador):
    perfil = PerfilAcesso(codigo="supervisor", nome="Supervisor", permissoes="{}")
    db_session.add(perfil)
    db_session.commit()

    resposta = client.put(
        f"/api/recrutadores/perfis-acesso/{perfil.id}",
        json={"permissoes": {"agenda_entrevistas": "visualizar"}},
        headers=token_recrutador(criar_recrutador()),
    )

    assert resposta.status_code == 200
    assert resposta.json()["permissoes"]["agenda_entrevistas"] == "visualizar"


def test_cadastro_de_vagas_lista_perfis_de_vaga_sem_poder_cadastra_los(
    client, criar_recrutador, criar_perfil_acesso, token_recrutador
):
    # Quem cadastra vagas usa os perfis para preencher a vaga, mas o cadastro
    # de perfis é uma permissão separada.
    criar_perfil_acesso("so_vagas", vagas="editar", perfis_vaga="nenhum")
    headers = token_recrutador(criar_recrutador(perfil="so_vagas"))

    assert client.get("/api/perfis-vaga", headers=headers).status_code == 200
    assert client.post("/api/perfis-vaga", json={"titulo": "Perfil", "descricao": "desc"}, headers=headers).status_code == 403


def test_sem_vagas_nem_perfis_nao_lista_perfis_de_vaga(client, criar_recrutador, criar_perfil_acesso, token_recrutador):
    criar_perfil_acesso("sem_vagas", vagas="nenhum", perfis_vaga="nenhum")
    headers = token_recrutador(criar_recrutador(perfil="sem_vagas"))

    assert client.get("/api/perfis-vaga", headers=headers).status_code == 403


def test_criacao_e_edicao_de_perfil_de_acesso_ficam_na_auditoria(client, db_session, criar_recrutador, token_recrutador):
    from app.models import AuditoriaEvento

    admin = token_recrutador(criar_recrutador(nome="Admin Teste"))
    criado = client.post("/api/recrutadores/perfis-acesso", headers=admin, json={
        "nome": "Cadastros", "permissoes": {"vagas": "editar", "perfis_vaga": "editar", "pipeline": "visualizar"},
    }).json()

    criacao = db_session.query(AuditoriaEvento).filter_by(acao="criou perfil de acesso").one()
    assert (criacao.entidade, criacao.entidade_id, criacao.responsavel) == ("perfil_acesso", criado["id"], "Admin Teste")
    assert "Cadastro de perfis de vaga: editar" in criacao.descricao

    # Reenviar sem mudanças não gera evento.
    url = f"/api/recrutadores/perfis-acesso/{criado['id']}"
    client.put(url, headers=admin, json={"nome": "Cadastros", "permissoes": criado["permissoes"]})
    assert db_session.query(AuditoriaEvento).filter_by(acao="editou perfil de acesso").count() == 0

    client.put(url, headers=admin, json={"nome": "Cadastro RH", "permissoes": {**criado["permissoes"], "perfis_vaga": "visualizar"}})
    edicao = db_session.query(AuditoriaEvento).filter_by(acao="editou perfil de acesso").one()
    assert edicao.entidade_id == criado["id"] and edicao.responsavel == "Admin Teste"
    assert 'nome: "Cadastros" → "Cadastro RH"' in edicao.descricao
    assert "Cadastro de perfis de vaga: editar → visualizar" in edicao.descricao
