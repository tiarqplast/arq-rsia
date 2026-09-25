from app.auditoria import registrar_auditoria


def test_admin_ve_a_auditoria_do_mais_recente_para_o_mais_antigo(client, db_session, criar_recrutador, token_recrutador):
    registrar_auditoria(db_session, "criou", "vaga", 1, "Primeiro evento.", "Fulano")
    registrar_auditoria(db_session, "excluiu", "vaga", 1, "Segundo evento.", "Fulano")
    db_session.commit()

    resposta = client.get("/api/auditoria", headers=token_recrutador(criar_recrutador()))

    assert resposta.status_code == 200
    assert [e["descricao"] for e in resposta.json()] == ["Segundo evento.", "Primeiro evento."]


def test_perfil_recrutador_nao_acessa_a_auditoria_mesmo_vendo_o_dashboard(client, criar_recrutador, criar_perfil_acesso, token_recrutador):
    criar_perfil_acesso("recrutador_dashboard", dashboard="editar")
    recrutador = criar_recrutador(perfil="recrutador_dashboard")

    resposta = client.get("/api/auditoria", headers=token_recrutador(recrutador))

    assert resposta.status_code == 403


def test_limite_de_eventos_vai_ate_1000(client, db_session, criar_recrutador, token_recrutador):
    for i in range(3):
        registrar_auditoria(db_session, "criou", "vaga", i, f"Evento {i}.", "Fulano")
    db_session.commit()
    headers = token_recrutador(criar_recrutador())

    assert len(client.get("/api/auditoria?limite=2", headers=headers).json()) == 2
    assert len(client.get("/api/auditoria?limite=5000", headers=headers).json()) == 3
