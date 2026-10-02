def test_catalogo_inicial_disponivel_para_recrutador_autenticado(
    client, criar_recrutador, token_recrutador
):
    recrutador = criar_recrutador(perfil="recrutador")

    resposta = client.get(
        "/api/sistema/tipos-reprovacao",
        headers=token_recrutador(recrutador),
    )

    assert resposta.status_code == 200
    assert resposta.json() == [
        "Reprovação pela Diretoria",
        "Sem experiência na indústria de plástico",
    ]


def test_somente_admin_cadastra_tipo_e_duplicidade_e_bloqueada(
    client, criar_recrutador, token_recrutador
):
    admin = criar_recrutador()
    recrutador = criar_recrutador(
        email="recrutador.comum@teste.com",
        perfil="recrutador",
    )

    bloqueada = client.post(
        "/api/sistema/tipos-reprovacao",
        json={"nome": "Requisitos técnicos não atendidos"},
        headers=token_recrutador(recrutador),
    )
    criada = client.post(
        "/api/sistema/tipos-reprovacao",
        json={"nome": "  Requisitos   técnicos não atendidos  "},
        headers=token_recrutador(admin),
    )
    duplicada = client.post(
        "/api/sistema/tipos-reprovacao",
        json={"nome": "requisitos técnicos NÃO ATENDIDOS"},
        headers=token_recrutador(admin),
    )

    assert bloqueada.status_code == 403
    assert criada.status_code == 201
    assert criada.json()[-1] == "Requisitos técnicos não atendidos"
    assert duplicada.status_code == 409


def test_pipeline_exige_tipo_cadastrado_ao_reprovar(
    client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador
):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="entrevista")
    headers = token_recrutador(criar_recrutador())

    sem_tipo = client.put(
        f"/api/candidaturas/{candidatura.id}",
        json={"status": "reprovado", "motivo_reprovacao": "Não atende ao perfil."},
        headers=headers,
    )
    invalido = client.put(
        f"/api/candidaturas/{candidatura.id}",
        json={
            "status": "reprovado",
            "tipo_reprovacao": "Tipo inexistente",
            "motivo_reprovacao": "Não atende ao perfil.",
        },
        headers=headers,
    )

    assert sem_tipo.status_code == 400
    assert invalido.status_code == 400


def test_uso_dos_tipos_conta_candidaturas_reprovadas_e_e_so_do_admin(
    client, criar_recrutador, token_recrutador, criar_vaga, criar_candidato, criar_candidatura, db_session
):
    vaga = criar_vaga()
    for _ in range(2):
        candidatura = criar_candidatura(criar_candidato(), vaga, status="reprovado")
        candidatura.tipo_reprovacao = "Reprovação pela Diretoria"
    db_session.commit()
    admin = token_recrutador(criar_recrutador())
    recrutador = token_recrutador(criar_recrutador(email="rec@teste.com", perfil="recrutador"))

    uso = client.get("/api/sistema/tipos-reprovacao/uso", headers=admin).json()

    assert uso == [
        {"nome": "Reprovação pela Diretoria", "usos": 2},
        {"nome": "Sem experiência na indústria de plástico", "usos": 0},
    ]
    assert client.get("/api/sistema/tipos-reprovacao/uso", headers=recrutador).status_code == 403
