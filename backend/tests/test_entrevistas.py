"""Agenda de Entrevistas: criação junto com a transição de etapa, entrevista
extra, marcar realizada (com/sem avanço de etapa), cancelar/falta revertendo
a etapa, bloqueio de agendamento no passado, e permissão da tela nova."""

from datetime import datetime

from app.routers.candidaturas import agora_horario_local


def _headers_admin(criar_recrutador, token_recrutador):
    admin = criar_recrutador()
    return token_recrutador(admin)


def _payload_entrevista(data_hora, **overrides):
    dados = {
        "status": "entrevista",
        "entrevista_data_hora": data_hora,
        "entrevista_entrevistador": "Maria Recrutadora",
        "entrevista_modalidade": "online",
        "entrevista_local_ou_link": "https://meet.exemplo.com/abc",
    }
    dados.update(overrides)
    return dados


def _horario_retroativo_de_hoje():
    return agora_horario_local().replace(hour=0, minute=0, second=0, microsecond=0).isoformat()


def test_mover_para_entrevista_sem_dados_e_bloqueado(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="analisados")
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.put(f"/api/candidaturas/{candidatura.id}", json={"status": "entrevista"}, headers=headers)

    assert resposta.status_code == 400


def test_mover_para_entrevista_no_passado_e_bloqueado(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, data_futura_iso):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="analisados")
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.put(
        f"/api/candidaturas/{candidatura.id}",
        json=_payload_entrevista(data_futura_iso(dias=-1)),
        headers=headers,
    )

    assert resposta.status_code == 400
    assert "passado" in resposta.json()["detail"]


def test_mover_para_entrevista_aceita_horario_retroativo_no_mesmo_dia(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="analisados")
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.put(
        f"/api/candidaturas/{candidatura.id}",
        json=_payload_entrevista(_horario_retroativo_de_hoje()),
        headers=headers,
    )

    assert resposta.status_code == 200


def test_mover_para_entrevista_cria_a_entrevista(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, data_futura_iso):
    candidato = criar_candidato()
    candidatura = criar_candidatura(candidato, criar_vaga(), status="analisados")
    headers = _headers_admin(criar_recrutador, token_recrutador)

    data_agendada = data_futura_iso()
    resposta = client.put(f"/api/candidaturas/{candidatura.id}", json=_payload_entrevista(data_agendada), headers=headers)
    assert resposta.status_code == 200
    assert resposta.json()["status"] == "entrevista"

    entrevistas = client.get("/api/entrevistas", headers=headers).json()
    assert len(entrevistas) == 1
    assert entrevistas[0]["candidatura_id"] == candidatura.id
    assert entrevistas[0]["entrevistador"] == "Maria Recrutadora"
    assert entrevistas[0]["modalidade"] == "online"
    assert entrevistas[0]["status"] == "agendada"
    assert entrevistas[0]["vaga_titulo"]
    assert entrevistas[0]["candidato_nome"]

    processo = client.get(f"/api/candidatos/{candidato.id}", headers=headers).json()["processos"][0]
    entrada_entrevista = next(h for h in processo["historico"] if h["status"] == "entrevista")
    horario_formatado = datetime.fromisoformat(data_agendada).strftime("%d/%m/%Y às %H:%M")
    assert entrada_entrevista["observacao"] == "Entrevista agendada para " + horario_formatado + "."


def test_modalidade_invalida_e_rejeitada(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, data_futura_iso):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="analisados")
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.put(
        f"/api/candidaturas/{candidatura.id}",
        json=_payload_entrevista(data_futura_iso(), entrevista_modalidade="hibrido"),
        headers=headers,
    )

    assert resposta.status_code == 400


def test_modalidade_telefone_e_aceita(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, data_futura_iso):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="analisados")
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.put(
        f"/api/candidaturas/{candidatura.id}",
        json=_payload_entrevista(
            data_futura_iso(),
            entrevista_modalidade="telefone",
            entrevista_local_ou_link="(15) 99999-1234",
        ),
        headers=headers,
    )

    assert resposta.status_code == 200
    entrevista = client.get("/api/entrevistas", headers=headers).json()[0]
    assert entrevista["modalidade"] == "telefone"
    assert entrevista["local_ou_link"] == "(15) 99999-1234"


def test_agendar_entrevista_extra_para_candidatura_em_entrevista(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, data_futura_iso):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="entrevista")
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.post(
        "/api/entrevistas",
        json={
            "candidatura_id": candidatura.id,
            "data_hora": data_futura_iso(dias=10),
            "entrevistador": "João Técnico",
            "modalidade": "presencial",
            "local_ou_link": "Sala 3",
        },
        headers=headers,
    )

    assert resposta.status_code == 201
    assert resposta.json()["modalidade"] == "presencial"


def test_agendar_entrevista_extra_no_passado_e_bloqueado(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, data_futura_iso):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="entrevista")
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.post(
        "/api/entrevistas",
        json={
            "candidatura_id": candidatura.id,
            "data_hora": data_futura_iso(dias=-2),
            "entrevistador": "João Técnico",
            "modalidade": "presencial",
        },
        headers=headers,
    )

    assert resposta.status_code == 400
    assert "passado" in resposta.json()["detail"]


def test_agendar_entrevista_extra_aceita_horario_retroativo_no_mesmo_dia(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="entrevista")
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.post(
        "/api/entrevistas",
        json={
            "candidatura_id": candidatura.id,
            "data_hora": _horario_retroativo_de_hoje(),
            "entrevistador": "João Técnico",
            "modalidade": "presencial",
        },
        headers=headers,
    )

    assert resposta.status_code == 201


def test_agendar_entrevista_extra_fora_da_etapa_entrevista_e_bloqueado(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, data_futura_iso):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="analisados")
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.post(
        "/api/entrevistas",
        json={
            "candidatura_id": candidatura.id,
            "data_hora": data_futura_iso(),
            "entrevistador": "João Técnico",
            "modalidade": "presencial",
        },
        headers=headers,
    )

    assert resposta.status_code == 400


def test_marcar_realizada_sem_avancar_nao_muda_etapa(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, data_futura_iso):
    candidato = criar_candidato()
    candidatura = criar_candidatura(candidato, criar_vaga(), status="analisados")
    headers = _headers_admin(criar_recrutador, token_recrutador)
    client.put(f"/api/candidaturas/{candidatura.id}", json=_payload_entrevista(data_futura_iso()), headers=headers)
    entrevista_id = client.get("/api/entrevistas", headers=headers).json()[0]["id"]

    resposta = client.put(
        f"/api/entrevistas/{entrevista_id}/status",
        json={"status": "realizada", "anotacoes": "Boa conversa, precisa de uma segunda avaliação técnica."},
        headers=headers,
    )

    assert resposta.status_code == 200
    assert resposta.json()["status"] == "realizada"
    candidatura_atualizada = client.get("/api/candidaturas?vaga_id=" + str(candidatura.vaga_id), headers=headers).json()
    assert candidatura_atualizada[0]["status"] == "entrevista"
    assert candidatura_atualizada[0]["tem_entrevista_realizada"] is True
    processo = client.get(f"/api/candidatos/{candidato.id}", headers=headers).json()["processos"][0]
    realizada = [h for h in processo["historico"] if h["status"] == "entrevista"][-1]
    assert "Boa conversa, precisa de uma segunda avaliação técnica." in realizada["observacao"]


def test_marcar_realizada_com_avancar_move_para_proposta(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, data_futura_iso):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="analisados")
    headers = _headers_admin(criar_recrutador, token_recrutador)
    client.put(f"/api/candidaturas/{candidatura.id}", json=_payload_entrevista(data_futura_iso()), headers=headers)
    entrevista_id = client.get("/api/entrevistas", headers=headers).json()[0]["id"]

    resposta = client.put(
        f"/api/entrevistas/{entrevista_id}/status",
        json={"status": "realizada", "avancar_pipeline": True},
        headers=headers,
    )

    assert resposta.status_code == 200
    candidatura_atualizada = client.get("/api/candidaturas?vaga_id=" + str(candidatura.vaga_id), headers=headers).json()
    assert candidatura_atualizada[0]["status"] == "proposta"
    assert candidatura_atualizada[0]["tem_entrevista_realizada"] is True


def test_reprovar_pela_entrevista_exige_e_registra_tipo(
    client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, data_futura_iso
):
    candidato = criar_candidato()
    candidatura = criar_candidatura(candidato, criar_vaga(), status="analisados")
    headers = _headers_admin(criar_recrutador, token_recrutador)
    client.put(f"/api/candidaturas/{candidatura.id}", json=_payload_entrevista(data_futura_iso()), headers=headers)
    entrevista_id = client.get("/api/entrevistas", headers=headers).json()[0]["id"]

    resposta = client.put(
        f"/api/entrevistas/{entrevista_id}/status",
        json={
            "status": "realizada",
            "reprovar": True,
            "tipo_reprovacao": "Sem experiência na indústria de plástico",
            "motivo_reprovacao": "Experiência profissional somente no varejo.",
        },
        headers=headers,
    )

    assert resposta.status_code == 200
    processo = client.get(f"/api/candidatos/{candidato.id}", headers=headers).json()["processos"][0]
    assert processo["status_atual"] == "reprovado"
    assert processo["tipo_reprovacao"] == "Sem experiência na indústria de plástico"
    assert processo["motivo_reprovacao"] == "Experiência profissional somente no varejo."
    entrada = next(h for h in processo["historico"] if h["status"] == "reprovado")
    assert "Tipo de reprovação: Sem experiência na indústria de plástico." in entrada["observacao"]


def test_anotacoes_da_entrevista_aparecem_no_historico_do_candidato(
    client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, data_futura_iso
):
    candidato = criar_candidato()
    candidatura = criar_candidatura(candidato, criar_vaga(), status="analisados")
    headers = _headers_admin(criar_recrutador, token_recrutador)
    client.put(f"/api/candidaturas/{candidatura.id}", json=_payload_entrevista(data_futura_iso()), headers=headers)
    entrevista_id = client.get("/api/entrevistas", headers=headers).json()[0]["id"]

    client.put(
        f"/api/entrevistas/{entrevista_id}/status",
        json={"status": "realizada", "avancar_pipeline": True, "anotacoes": "Boa comunicação, segue para proposta."},
        headers=headers,
    )

    candidato_detalhado = client.get(f"/api/candidatos/{candidato.id}", headers=headers).json()
    historico = candidato_detalhado["processos"][0]["historico"]
    # A anotação é sobre a entrevista, então fica junto da etapa "Entrevista"
    # no histórico — não da etapa "Proposta" para onde o candidato avançou.
    entrada_entrevista = [h for h in historico if h["status"] == "entrevista"][-1]
    assert "Boa comunicação, segue para proposta." in entrada_entrevista["observacao"]
    entrada_proposta = next(h for h in historico if h["status"] == "proposta")
    assert entrada_proposta["observacao"] is None


def test_duas_entrevistas_preservam_anotacoes_separadas_e_so_avancam_na_decisao_final(
    client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, data_futura_iso
):
    candidato = criar_candidato()
    candidatura = criar_candidatura(candidato, criar_vaga(), status="analisados")
    headers = _headers_admin(criar_recrutador, token_recrutador)
    client.put(f"/api/candidaturas/{candidatura.id}", json=_payload_entrevista(data_futura_iso()), headers=headers)
    primeira_id = client.get("/api/entrevistas", headers=headers).json()[0]["id"]

    primeira = client.put(
        f"/api/entrevistas/{primeira_id}/status",
        json={"status": "realizada", "anotacoes": "Primeira entrevista com o RH."},
        headers=headers,
    )
    assert primeira.status_code == 200
    assert client.get(f"/api/candidaturas?vaga_id={candidatura.vaga_id}", headers=headers).json()[0]["status"] == "entrevista"

    segunda = client.post(
        "/api/entrevistas",
        json={
            "candidatura_id": candidatura.id,
            "data_hora": data_futura_iso(dias=5),
            "entrevistador": "Gestor Técnico",
            "modalidade": "online",
        },
        headers=headers,
    )
    assert segunda.status_code == 201
    conclusao = client.put(
        f"/api/entrevistas/{segunda.json()['id']}/status",
        json={"status": "realizada", "avancar_pipeline": True, "anotacoes": "Segunda entrevista com o gestor."},
        headers=headers,
    )
    assert conclusao.status_code == 200
    assert client.get(f"/api/candidaturas?vaga_id={candidatura.vaga_id}", headers=headers).json()[0]["status"] == "proposta"

    historico = client.get(f"/api/candidatos/{candidato.id}", headers=headers).json()["processos"][0]["historico"]
    observacoes_entrevista = [h["observacao"] for h in historico if h["status"] == "entrevista" and h["observacao"]]
    assert any("Primeira entrevista com o RH." in observacao for observacao in observacoes_entrevista)
    assert any("Segunda entrevista com o gestor." in observacao for observacao in observacoes_entrevista)


def test_cancelar_entrevista_reverte_para_analisados(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, data_futura_iso):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="analisados")
    headers = _headers_admin(criar_recrutador, token_recrutador)
    client.put(f"/api/candidaturas/{candidatura.id}", json=_payload_entrevista(data_futura_iso()), headers=headers)
    entrevista_id = client.get("/api/entrevistas", headers=headers).json()[0]["id"]

    resposta = client.put(f"/api/entrevistas/{entrevista_id}/status", json={"status": "cancelada"}, headers=headers)

    assert resposta.status_code == 200
    candidatura_atualizada = client.get("/api/candidaturas?vaga_id=" + str(candidatura.vaga_id), headers=headers).json()
    assert candidatura_atualizada[0]["status"] == "analisados"


def test_nao_compareceu_tambem_reverte_para_analisados(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, data_futura_iso):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="analisados")
    headers = _headers_admin(criar_recrutador, token_recrutador)
    client.put(f"/api/candidaturas/{candidatura.id}", json=_payload_entrevista(data_futura_iso()), headers=headers)
    entrevista_id = client.get("/api/entrevistas", headers=headers).json()[0]["id"]

    resposta = client.put(f"/api/entrevistas/{entrevista_id}/status", json={"status": "nao_compareceu"}, headers=headers)

    assert resposta.status_code == 200
    candidatura_atualizada = client.get("/api/candidaturas?vaga_id=" + str(candidatura.vaga_id), headers=headers).json()
    assert candidatura_atualizada[0]["status"] == "analisados"


def test_nao_compareceu_fica_registrado_no_historico(
    client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, data_futura_iso
):
    candidato = criar_candidato()
    candidatura = criar_candidatura(candidato, criar_vaga(), status="analisados")
    headers = _headers_admin(criar_recrutador, token_recrutador)
    client.put(f"/api/candidaturas/{candidatura.id}", json=_payload_entrevista(data_futura_iso()), headers=headers)
    entrevista_id = client.get("/api/entrevistas", headers=headers).json()[0]["id"]

    client.put(f"/api/entrevistas/{entrevista_id}/status", json={"status": "nao_compareceu"}, headers=headers)

    candidato_detalhado = client.get(f"/api/candidatos/{candidato.id}", headers=headers).json()
    historico = candidato_detalhado["processos"][0]["historico"]
    entrada_analisados = [h for h in historico if h["status"] == "analisados"][-1]
    assert "não compareceu" in entrada_analisados["observacao"]


def test_reagendar_apos_nao_comparecimento_remove_a_entrevista_antiga_da_agenda(
    client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, data_futura_iso
):
    # A entrevista antiga (não compareceu) não deve continuar aparecendo na
    # Agenda de Entrevistas depois que uma nova é agendada — a informação já
    # fica registrada no histórico do candidato (ver teste acima).
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="analisados")
    headers = _headers_admin(criar_recrutador, token_recrutador)
    client.put(f"/api/candidaturas/{candidatura.id}", json=_payload_entrevista(data_futura_iso()), headers=headers)
    entrevista_id = client.get("/api/entrevistas", headers=headers).json()[0]["id"]
    client.put(f"/api/entrevistas/{entrevista_id}/status", json={"status": "nao_compareceu"}, headers=headers)

    client.put(f"/api/candidaturas/{candidatura.id}", json=_payload_entrevista(data_futura_iso(dias=5)), headers=headers)

    entrevistas = client.get("/api/entrevistas", headers=headers).json()
    assert len(entrevistas) == 1
    assert entrevistas[0]["status"] == "agendada"


def test_reagendar_entrevista_agendada(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, data_futura_iso):
    candidato = criar_candidato()
    candidatura = criar_candidatura(candidato, criar_vaga(), status="analisados")
    headers = _headers_admin(criar_recrutador, token_recrutador)
    data_inicial = data_futura_iso()
    client.put(f"/api/candidaturas/{candidatura.id}", json=_payload_entrevista(data_inicial), headers=headers)
    entrevista_id = client.get("/api/entrevistas", headers=headers).json()[0]["id"]
    nova_data = data_futura_iso(dias=15)

    resposta = client.put(f"/api/entrevistas/{entrevista_id}", json={"data_hora": nova_data}, headers=headers)

    assert resposta.status_code == 200
    assert resposta.json()["data_hora"].startswith(nova_data)

    processo = client.get(f"/api/candidatos/{candidato.id}", headers=headers).json()["processos"][0]
    entrada_reagendamento = [h for h in processo["historico"] if h["status"] == "entrevista"][-1]
    anterior_formatado = datetime.fromisoformat(data_inicial).strftime("%d/%m/%Y às %H:%M")
    nova_formatada = datetime.fromisoformat(nova_data).strftime("%d/%m/%Y às %H:%M")
    assert entrada_reagendamento["observacao"] == f"Entrevista reagendada de {anterior_formatado} para {nova_formatada}."


def test_reagendar_entrevista_para_o_passado_e_bloqueado(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, data_futura_iso):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="analisados")
    headers = _headers_admin(criar_recrutador, token_recrutador)
    client.put(f"/api/candidaturas/{candidatura.id}", json=_payload_entrevista(data_futura_iso()), headers=headers)
    entrevista_id = client.get("/api/entrevistas", headers=headers).json()[0]["id"]

    resposta = client.put(
        f"/api/entrevistas/{entrevista_id}", json={"data_hora": data_futura_iso(dias=-3)}, headers=headers
    )

    assert resposta.status_code == 400
    assert "passado" in resposta.json()["detail"]


def test_reagendar_entrevista_aceita_horario_retroativo_no_mesmo_dia(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, data_futura_iso):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="analisados")
    headers = _headers_admin(criar_recrutador, token_recrutador)
    client.put(f"/api/candidaturas/{candidatura.id}", json=_payload_entrevista(data_futura_iso()), headers=headers)
    entrevista_id = client.get("/api/entrevistas", headers=headers).json()[0]["id"]

    resposta = client.put(
        f"/api/entrevistas/{entrevista_id}",
        json={"data_hora": _horario_retroativo_de_hoje()},
        headers=headers,
    )

    assert resposta.status_code == 200


def test_reagendar_entrevista_ja_finalizada_e_bloqueado(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, data_futura_iso):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="analisados")
    headers = _headers_admin(criar_recrutador, token_recrutador)
    client.put(f"/api/candidaturas/{candidatura.id}", json=_payload_entrevista(data_futura_iso()), headers=headers)
    entrevista_id = client.get("/api/entrevistas", headers=headers).json()[0]["id"]
    client.put(f"/api/entrevistas/{entrevista_id}/status", json={"status": "realizada"}, headers=headers)

    resposta = client.put(
        f"/api/entrevistas/{entrevista_id}", json={"data_hora": data_futura_iso(dias=20)}, headers=headers
    )

    assert resposta.status_code == 400


def test_permissao_agenda_entrevistas_bloqueia_sem_acesso(client, criar_recrutador, criar_perfil_acesso, token_recrutador):
    criar_perfil_acesso("sem_agenda", pipeline="editar")
    recrutador = criar_recrutador(perfil="sem_agenda")

    resposta = client.get("/api/entrevistas", headers=token_recrutador(recrutador))

    assert resposta.status_code == 403


def test_permissao_agenda_entrevistas_visualizar_permite_listar(client, criar_recrutador, criar_perfil_acesso, token_recrutador):
    criar_perfil_acesso("ve_agenda", agenda_entrevistas="visualizar")
    recrutador = criar_recrutador(perfil="ve_agenda")

    resposta = client.get("/api/entrevistas", headers=token_recrutador(recrutador))

    assert resposta.status_code == 200


def test_perfil_recrutador_visualiza_agenda_mas_nao_edita(
    client, criar_recrutador, criar_perfil_acesso, token_recrutador, data_futura_iso
):
    criar_perfil_acesso("recrutador", pipeline="editar")
    recrutador = criar_recrutador(perfil="recrutador")
    headers = token_recrutador(recrutador)

    assert client.get("/api/entrevistas", headers=headers).status_code == 200
    resposta_edicao = client.post(
        "/api/entrevistas",
        json={
            "candidatura_id": 999,
            "data_hora": data_futura_iso(),
            "entrevistador": "Maria",
            "modalidade": "presencial",
        },
        headers=headers,
    )
    assert resposta_edicao.status_code == 403


def _status_das_entrevistas(client, headers):
    return {e["candidatura_id"]: e["status"] for e in client.get("/api/entrevistas", headers=headers).json()}


def test_reprovar_pelo_pipeline_cancela_a_entrevista_agendada(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, data_futura_iso):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="analisados")
    headers = _headers_admin(criar_recrutador, token_recrutador)
    client.put(f"/api/candidaturas/{candidatura.id}", json=_payload_entrevista(data_futura_iso()), headers=headers)

    resposta = client.put(
        f"/api/candidaturas/{candidatura.id}",
        json={"status": "reprovado", "tipo_reprovacao": "Reprovação pela Diretoria", "motivo_reprovacao": "Perfil não aderente."},
        headers=headers,
    )

    assert resposta.status_code == 200
    # "cancelada" é filtrada da Agenda de Entrevistas no painel.
    assert _status_das_entrevistas(client, headers) == {candidatura.id: "cancelada"}


def test_banco_de_talentos_e_regressao_cancelam_a_entrevista_agendada(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, data_futura_iso):
    vaga = criar_vaga()
    para_banco = criar_candidatura(criar_candidato(), vaga, status="analisados")
    regredida = criar_candidatura(criar_candidato(), vaga, status="analisados")
    headers = _headers_admin(criar_recrutador, token_recrutador)
    for candidatura in (para_banco, regredida):
        client.put(f"/api/candidaturas/{candidatura.id}", json=_payload_entrevista(data_futura_iso()), headers=headers)

    client.put(f"/api/candidaturas/{para_banco.id}", json={"status": "banco_talentos"}, headers=headers)
    client.put(
        f"/api/candidaturas/{regredida.id}",
        json={"status": "analisados", "justificativa_regressao": "Reavaliar antes da entrevista."},
        headers=headers,
    )

    assert _status_das_entrevistas(client, headers) == {para_banco.id: "cancelada", regredida.id: "cancelada"}


def test_vaga_esgotada_cancela_entrevistas_dos_candidatos_movidos_ao_banco(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, data_futura_iso):
    vaga = criar_vaga(quantidade=1)
    aprovada = criar_candidatura(criar_candidato(), vaga, status="proposta")
    pendente = criar_candidatura(criar_candidato(), vaga, status="analisados")
    headers = _headers_admin(criar_recrutador, token_recrutador)
    client.put(f"/api/candidaturas/{pendente.id}", json=_payload_entrevista(data_futura_iso()), headers=headers)

    resposta = client.put(f"/api/candidaturas/{aprovada.id}", json={"status": "aprovado"}, headers=headers)

    assert resposta.status_code == 200
    assert _status_das_entrevistas(client, headers) == {pendente.id: "cancelada"}


def test_reintegrar_e_reagendar_apos_reprovacao_mostra_so_a_nova_entrevista(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, data_futura_iso):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="analisados")
    headers = _headers_admin(criar_recrutador, token_recrutador)
    client.put(f"/api/candidaturas/{candidatura.id}", json=_payload_entrevista(data_futura_iso()), headers=headers)
    client.put(
        f"/api/candidaturas/{candidatura.id}",
        json={"status": "reprovado", "tipo_reprovacao": "Reprovação pela Diretoria", "motivo_reprovacao": "Perfil não aderente."},
        headers=headers,
    )
    client.put(
        f"/api/candidaturas/{candidatura.id}",
        json={"status": "analisados", "justificativa_regressao": "Diretoria pediu nova avaliação."},
        headers=headers,
    )

    client.put(f"/api/candidaturas/{candidatura.id}", json=_payload_entrevista(data_futura_iso(9)), headers=headers)

    entrevistas = client.get("/api/entrevistas", headers=headers).json()
    assert [(e["status"], e["data_hora"][:10]) for e in entrevistas] == [("agendada", data_futura_iso(9)[:10])]
