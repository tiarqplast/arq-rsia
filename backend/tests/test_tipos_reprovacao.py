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
