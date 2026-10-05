"""Transições do Pipeline e etapa "Analisados IAAP" (item 2 do tópico de
testes da PENDENCIAS_TECNICAS.md)."""

from datetime import datetime, timedelta


def _headers_admin(criar_recrutador, token_recrutador):
    admin = criar_recrutador()
    return token_recrutador(admin)


def test_transicao_sequencial_valida(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga())
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.put(f"/api/candidaturas/{candidatura.id}", json={"status": "analisados"}, headers=headers)

    assert resposta.status_code == 200
    assert resposta.json()["status"] == "analisados"


def test_card_do_pipeline_recebe_data_da_ultima_atualizacao(
    client, db_session, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador
):
    from app.models import CandidaturaHistorico

    candidatura = criar_candidatura(criar_candidato(), criar_vaga())
    primeira = datetime(2026, 9, 20, 10, 0)
    ultima = primeira + timedelta(hours=5, minutes=30)
    db_session.add_all([
        CandidaturaHistorico(candidatura_id=candidatura.id, status="inscritos", alterado_em=primeira),
        CandidaturaHistorico(candidatura_id=candidatura.id, status="inscritos", alterado_em=ultima, observacao="Contato atualizado."),
    ])
    db_session.commit()
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.get(f"/api/candidaturas?vaga_id={candidatura.vaga_id}", headers=headers)

    assert resposta.status_code == 200
    assert datetime.fromisoformat(resposta.json()[0]["ultima_atualizacao_em"]) == ultima


def test_card_do_pipeline_informa_curriculo_anexado(
    client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador
):
    candidato = criar_candidato(
        curriculo_arquivo="curriculo-salvo.pdf",
        curriculo_nome_original="Curriculo Maria.pdf",
    )
    candidatura = criar_candidatura(candidato, criar_vaga())
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.get(f"/api/candidaturas?vaga_id={candidatura.vaga_id}", headers=headers)

    assert resposta.status_code == 200
    assert resposta.json()[0]["tem_curriculo"] is True
    assert resposta.json()[0]["curriculo_nome_original"] == "Curriculo Maria.pdf"


def test_regressao_para_etapa_anterior_exige_justificativa_e_registra_historico(
    client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador
):
    candidato = criar_candidato()
    candidatura = criar_candidatura(candidato, criar_vaga(), status="proposta")
    recrutador = criar_recrutador(nome="Maria RH")
    headers = token_recrutador(recrutador)

    sem_justificativa = client.put(
        f"/api/candidaturas/{candidatura.id}",
        json={"status": "analisados"},
        headers=headers,
    )
    assert sem_justificativa.status_code == 400
    assert "justificativa" in sem_justificativa.json()["detail"].lower()

    resposta = client.put(
        f"/api/candidaturas/{candidatura.id}",
        json={"status": "analisados", "justificativa_regressao": "Reavaliar os requisitos técnicos."},
        headers=headers,
    )

    assert resposta.status_code == 200
    assert resposta.json()["status"] == "analisados"
    candidato_detalhado = client.get(f"/api/candidatos/{candidato.id}", headers=headers).json()
    entrada = candidato_detalhado["processos"][0]["historico"][-1]
    assert entrada["status"] == "analisados"
    assert entrada["alterado_por"] == "Maria RH"
    assert entrada["observacao"] == (
        "Regressão de Proposta para Analisados. Justificativa: Reavaliar os requisitos técnicos."
    )


def test_regressao_para_entrevista_nao_exige_novo_agendamento(
    client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador
):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="proposta")
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.put(
        f"/api/candidaturas/{candidatura.id}",
        json={"status": "entrevista", "justificativa_regressao": "Agendar uma segunda conversa."},
        headers=headers,
    )

    assert resposta.status_code == 200
    assert resposta.json()["status"] == "entrevista"
    assert client.get("/api/entrevistas", headers=headers).json() == []


def test_regressao_nao_pode_ultrapassar_analisados(
    client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador
):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="proposta")
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.put(
        f"/api/candidaturas/{candidatura.id}",
        json={"status": "analisados_iaap", "justificativa_regressao": "Tentativa inválida."},
        headers=headers,
    )

    assert resposta.status_code == 400
    assert "até Analisados" in resposta.json()["detail"]


def test_reprovado_pode_retornar_somente_para_analisados_com_justificativa(
    client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador
):
    candidato = criar_candidato()
    candidatura = criar_candidatura(candidato, criar_vaga(), status="reprovado")
    headers = _headers_admin(criar_recrutador, token_recrutador)

    destino_invalido = client.put(
        f"/api/candidaturas/{candidatura.id}",
        json={"status": "entrevista", "justificativa_regressao": "Retomar o processo."},
        headers=headers,
    )
    assert destino_invalido.status_code == 400

    resposta = client.put(
        f"/api/candidaturas/{candidatura.id}",
        json={"status": "analisados", "justificativa_regressao": "Reconsiderado após nova avaliação."},
        headers=headers,
    )

    assert resposta.status_code == 200
    assert resposta.json()["status"] == "analisados"
    historico = client.get(f"/api/candidatos/{candidato.id}", headers=headers).json()["processos"][0]["historico"]
    assert historico[-1]["observacao"] == (
        "Regressão de Reprovado para Analisados. Justificativa: Reconsiderado após nova avaliação."
    )


def test_banco_talentos_pode_retornar_para_analisados(
    client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador
):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="banco_talentos")
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.put(
        f"/api/candidaturas/{candidatura.id}",
        json={"status": "analisados", "justificativa_regressao": "Candidato reconsiderado para a vaga."},
        headers=headers,
    )

    assert resposta.status_code == 200
    assert resposta.json()["status"] == "analisados"


def test_observacoes_avulsas_multiplas_na_etapa_atual(
    client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador
):
    candidato = criar_candidato()
    candidatura = criar_candidatura(candidato, criar_vaga(), status="banco_talentos")
    recrutador = criar_recrutador(nome="Maria RH")
    headers = token_recrutador(recrutador)

    primeira = client.post(
        f"/api/candidaturas/{candidatura.id}/observacoes",
        json={"observacao": "Entrar em contato novamente em janeiro."},
        headers=headers,
    )
    segunda = client.post(
        f"/api/candidaturas/{candidatura.id}/observacoes",
        json={"observacao": "Confirmou disponibilidade para o turno da tarde."},
        headers=headers,
    )

    assert primeira.status_code == 201
    assert segunda.status_code == 201
    assert primeira.json()["status"] == "banco_talentos"
    assert primeira.json()["alterado_por"] == "Maria RH"
    candidato_detalhado = client.get(f"/api/candidatos/{candidato.id}", headers=headers).json()
    historico = candidato_detalhado["processos"][0]["historico"]
    assert [h["observacao"] for h in historico] == [
        "Entrar em contato novamente em janeiro.",
        "Confirmou disponibilidade para o turno da tarde.",
    ]
    assert all(h["status"] == "banco_talentos" for h in historico)


def test_observacao_avulsa_exige_texto_e_permissao_de_edicao(
    client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, criar_perfil_acesso, token_recrutador
):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="analisados")
    admin_headers = _headers_admin(criar_recrutador, token_recrutador)
    vazia = client.post(
        f"/api/candidaturas/{candidatura.id}/observacoes",
        json={"observacao": "   "},
        headers=admin_headers,
    )
    assert vazia.status_code == 400

    criar_perfil_acesso("pipeline_so_ver", pipeline="visualizar")
    somente_leitura = criar_recrutador(email="pipeline.ver@teste.com", perfil="pipeline_so_ver")
    bloqueada = client.post(
        f"/api/candidaturas/{candidatura.id}/observacoes",
        json={"observacao": "Não deve ser salva."},
        headers=token_recrutador(somente_leitura),
    )
    assert bloqueada.status_code == 403


def test_entrevista_para_proposta_bloqueado_fora_da_agenda(
    client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador
):
    # Avançar de Entrevista para Proposta só pode acontecer marcando a
    # entrevista como "Realizada" na Agenda de Entrevistas — mover direto
    # pelo Pipeline (drag-and-drop no Kanban, que usa esta mesma rota) deve
    # ser bloqueado.
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="entrevista")
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.put(f"/api/candidaturas/{candidatura.id}", json={"status": "proposta"}, headers=headers)

    assert resposta.status_code == 400
    assert "Realizada" in resposta.json()["detail"]


def test_resumo_do_pipeline_inclui_vaga_sem_candidaturas(client, criar_vaga, criar_recrutador, token_recrutador):
    vaga = criar_vaga()
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.get("/api/candidaturas/vagas-resumo", headers=headers)

    assert resposta.status_code == 200
    resumo = next(item for item in resposta.json() if item["vaga_id"] == vaga.id)
    assert resumo["total_candidatos"] == 0


def test_listagem_do_pipeline_inclui_status_de_analise_iaap_ativa(
    client,
    db_session,
    criar_vaga,
    criar_candidato,
    criar_candidatura,
    criar_recrutador,
    token_recrutador,
):
    from app.models import AnaliseIAAPJob

    candidatura = criar_candidatura(criar_candidato(), criar_vaga())
    db_session.add(AnaliseIAAPJob(candidatura_id=candidatura.id, status="pendente"))
    db_session.commit()
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.get(f"/api/candidaturas?vaga_id={candidatura.vaga_id}", headers=headers)

    assert resposta.status_code == 200
    assert resposta.json()[0]["analise_iaap_status"] == "pendente"


def test_nao_pode_pular_etapas(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga())
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.put(f"/api/candidaturas/{candidatura.id}", json={"status": "entrevista"}, headers=headers)

    assert resposta.status_code == 400


def test_nao_pode_voltar_para_inscritos(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="analisados")
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.put(f"/api/candidaturas/{candidatura.id}", json={"status": "inscritos"}, headers=headers)

    assert resposta.status_code == 400


def test_reprovado_e_terminal(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="reprovado")
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.put(f"/api/candidaturas/{candidatura.id}", json={"status": "analisados"}, headers=headers)

    assert resposta.status_code == 400


def test_reprovado_alcancavel_de_qualquer_etapa_ativa(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="entrevista")
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.put(
        f"/api/candidaturas/{candidatura.id}",
        json={
            "status": "reprovado",
            "tipo_reprovacao": "Reprovação pela Diretoria",
            "motivo_reprovacao": "Não atende aos requisitos técnicos.",
        },
        headers=headers,
    )

    assert resposta.status_code == 200


def test_vaga_encerrada_continua_no_seletor_e_move_pendentes_para_banco_talentos(
    client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador
):
    vaga = criar_vaga(quantidade=1)
    aprovado = criar_candidatura(criar_candidato(), vaga, status="proposta")
    pendente = criar_candidatura(criar_candidato(), vaga, status="entrevista")
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.put(f"/api/candidaturas/{aprovado.id}", json={"status": "aprovado"}, headers=headers)
    assert resposta.status_code == 200

    # o candidato que ainda estava em etapa anterior à aprovação é varrido
    # automaticamente para o Banco de Talentos quando a vaga esgota.
    candidatura_pendente = client.get("/api/candidaturas?vaga_id=" + str(vaga.id), headers=headers).json()
    status_pendente = next(c["status"] for c in candidatura_pendente if c["id"] == pendente.id)
    assert status_pendente == "banco_talentos"

    # a vaga encerrada continua aparecendo no seletor do Pipeline (não some
    # mais, mesmo sem nenhum candidato "ativo" restando).
    resumo = client.get("/api/candidaturas/vagas-resumo", headers=headers).json()
    resumo_vaga = next(v for v in resumo if v["vaga_id"] == vaga.id)
    assert resumo_vaga["status"] == "encerrada"


def test_banco_talentos_e_terminal(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="banco_talentos")
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.put(f"/api/candidaturas/{candidatura.id}", json={"status": "analisados"}, headers=headers)

    assert resposta.status_code == 400


def test_banco_talentos_alcancavel_de_qualquer_etapa_ativa(
    client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador
):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="entrevista")
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.put(f"/api/candidaturas/{candidatura.id}", json={"status": "banco_talentos"}, headers=headers)

    assert resposta.status_code == 200


def test_observacao_do_banco_de_talentos_aparece_no_historico(
    client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador
):
    candidato = criar_candidato()
    candidatura = criar_candidatura(candidato, criar_vaga(), status="analisados")
    headers = _headers_admin(criar_recrutador, token_recrutador)
    observacao = "Bom perfil para oportunidades futuras."

    resposta = client.put(
        f"/api/candidaturas/{candidatura.id}",
        json={"status": "banco_talentos", "observacao_banco_talentos": observacao},
        headers=headers,
    )

    assert resposta.status_code == 200
    candidato_detalhado = client.get(f"/api/candidatos/{candidato.id}", headers=headers).json()
    historico = candidato_detalhado["processos"][0]["historico"]
    entrada_banco = next(h for h in historico if h["status"] == "banco_talentos")
    assert entrada_banco["observacao"] == observacao


def test_black_flag_desistente_fica_no_historico_e_no_card_do_pipeline(
    client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador
):
    candidato = criar_candidato()
    candidatura = criar_candidatura(candidato, criar_vaga(), status="analisados")
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.put(
        f"/api/candidaturas/{candidatura.id}",
        json={
            "status": "banco_talentos",
            "observacao_banco_talentos": "Candidato desistiu após aceitar a proposta.",
            "black_flag_desistente": True,
        },
        headers=headers,
    )

    assert resposta.status_code == 200
    assert resposta.json()["candidato_black_flag_desistente"] is True
    candidato_detalhado = client.get(f"/api/candidatos/{candidato.id}", headers=headers).json()
    historico = candidato_detalhado["processos"][0]["historico"]
    entrada_banco = next(h for h in historico if h["status"] == "banco_talentos")
    assert entrada_banco["observacao"] == "Candidato desistiu após aceitar a proposta.\nBlack flag: Desistente."
    assert entrada_banco["black_flag_desistente"] is True


def test_integracao_nao_pode_ser_reprovada(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="integracao")
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.put(
        f"/api/candidaturas/{candidatura.id}",
        json={"status": "reprovado", "tipo_reprovacao": "Reprovação pela Diretoria", "motivo_reprovacao": "Motivo qualquer."},
        headers=headers,
    )

    assert resposta.status_code == 400


def test_integracao_nao_pode_ir_para_banco_talentos(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="integracao")
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.put(f"/api/candidaturas/{candidatura.id}", json={"status": "banco_talentos"}, headers=headers)

    assert resposta.status_code == 400


def test_reprovar_sem_motivo_e_bloqueado(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="entrevista")
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.put(f"/api/candidaturas/{candidatura.id}", json={"status": "reprovado"}, headers=headers)
    assert resposta.status_code == 400

    resposta_espacos = client.put(
        f"/api/candidaturas/{candidatura.id}",
        json={"status": "reprovado", "tipo_reprovacao": "Reprovação pela Diretoria", "motivo_reprovacao": "   "},
        headers=headers,
    )
    assert resposta_espacos.status_code == 400


def test_motivo_reprovacao_fica_disponivel_no_banco_de_talentos(
    client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador
):
    candidato = criar_candidato()
    candidatura = criar_candidatura(candidato, criar_vaga(), status="entrevista")
    headers = _headers_admin(criar_recrutador, token_recrutador)

    client.put(
        f"/api/candidaturas/{candidatura.id}",
        json={
            "status": "reprovado",
            "tipo_reprovacao": "Reprovação pela Diretoria",
            "motivo_reprovacao": "Pretensão salarial incompatível.",
        },
        headers=headers,
    )

    banco = client.get("/api/candidatos", headers=headers).json()
    processo = banco[0]["processos"][0]
    assert processo["status_atual"] == "reprovado"
    assert processo["tipo_reprovacao"] == "Reprovação pela Diretoria"
    assert processo["motivo_reprovacao"] == "Pretensão salarial incompatível."
    entrada_reprovado = next(h for h in processo["historico"] if h["status"] == "reprovado")
    assert entrada_reprovado["observacao"] == "Tipo de reprovação: Reprovação pela Diretoria.\nJustificativa: Pretensão salarial incompatível."


def test_observacao_da_analise_aparece_no_historico(
    client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador
):
    candidato = criar_candidato()
    candidatura = criar_candidatura(candidato, criar_vaga(), status="inscritos")
    headers = _headers_admin(criar_recrutador, token_recrutador)

    client.put(
        f"/api/candidaturas/{candidatura.id}",
        json={"status": "analisados", "observacao_analise": "Perfil aderente, seguir para as próximas etapas."},
        headers=headers,
    )

    candidato_detalhado = client.get(f"/api/candidatos/{candidato.id}", headers=headers).json()
    historico = candidato_detalhado["processos"][0]["historico"]
    entrada_analisados = next(h for h in historico if h["status"] == "analisados")
    assert entrada_analisados["observacao"] == "Perfil aderente, seguir para as próximas etapas."


def test_observacao_da_proposta_aparece_na_etapa_proposta_do_historico(
    client,
    db_session,
    criar_vaga,
    criar_candidato,
    criar_candidatura,
    criar_recrutador,
    token_recrutador,
):
    from app.models import CandidaturaHistorico

    candidato = criar_candidato()
    candidatura = criar_candidatura(candidato, criar_vaga(), status="proposta")
    db_session.add(CandidaturaHistorico(candidatura_id=candidatura.id, status="proposta"))
    db_session.commit()
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.put(
        f"/api/candidaturas/{candidatura.id}",
        json={"status": "aprovado", "observacao_proposta": "Proposta aceita; início acordado para 05/10."},
        headers=headers,
    )

    assert resposta.status_code == 200
    candidato_detalhado = client.get(f"/api/candidatos/{candidato.id}", headers=headers).json()
    historico = candidato_detalhado["processos"][0]["historico"]
    entrada_proposta = next(h for h in historico if h["status"] == "proposta")
    assert entrada_proposta["observacao"] == "Proposta aceita; início acordado para 05/10."
    entrada_aprovado = next(h for h in historico if h["status"] == "aprovado")
    assert entrada_aprovado["observacao"] is None


def test_nao_pode_ir_direto_de_inscritos_para_analisados_iaap(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador):
    # "Analisados IAAP" só é preenchida automaticamente pela análise de
    # aderência — mover manualmente pra lá a partir de Inscritos é bloqueado.
    candidatura = criar_candidatura(criar_candidato(), criar_vaga())
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.put(f"/api/candidaturas/{candidatura.id}", json={"status": "analisados_iaap"}, headers=headers)

    assert resposta.status_code == 400


def test_analisar_aderencia_move_para_analisados_iaap_e_salva_veredito(
    client, db_session, criar_vaga, criar_candidato, criar_candidatura,
    criar_recrutador, token_recrutador, mock_ollama
):
    from app.models import AuditoriaEvento
    from app.routers.candidaturas import processar_proxima_analise_iaap

    candidato = criar_candidato(curriculo_arquivo="curriculo-fake.pdf", curriculo_nome_original="curriculo.pdf")
    candidatura = criar_candidatura(candidato, criar_vaga())
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.post(f"/api/candidaturas/{candidatura.id}/analisar-aderencia", headers=headers)
    assert resposta.status_code == 200
    assert resposta.json()["status"] == "pendente"
    assert processar_proxima_analise_iaap() is True

    # O trabalhador da fila persiste o resultado e move o candidato para a
    # etapa automática; a listagem seguinte já deve refletir ambos.
    candidatura_atualizada = client.get("/api/candidaturas?vaga_id=" + str(candidatura.vaga_id), headers=headers).json()
    assert candidatura_atualizada[0]["status"] == "analisados_iaap"
    assert candidatura_atualizada[0]["analise_aderencia_veredito"] == "aderente"
    db_session.expire_all()
    eventos = db_session.query(AuditoriaEvento).filter_by(
        entidade="candidatura", entidade_id=candidatura.id,
    ).order_by(AuditoriaEvento.id).all()
    assert [evento.acao for evento in eventos] == [
        "solicitou análise IAAP", "concluiu análise IAAP",
    ]
    assert eventos[0].responsavel == "Recrutador Teste"
    assert eventos[1].responsavel == "IAAP"
    assert "% (aderente)" in eventos[1].descricao


def test_falha_da_analise_iaap_fica_na_auditoria(
    client, db_session, criar_vaga, criar_candidato, criar_candidatura,
    criar_recrutador, token_recrutador, monkeypatch
):
    from app.models import AuditoriaEvento
    import app.routers.candidaturas as candidaturas_router

    candidato = criar_candidato(curriculo_arquivo="curriculo-fake.pdf")
    candidatura = criar_candidatura(candidato, criar_vaga())
    headers = _headers_admin(criar_recrutador, token_recrutador)
    monkeypatch.setattr(
        candidaturas_router, "gerar_texto_llm",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("modelo indisponível")),
    )
    monkeypatch.setattr(
        candidaturas_router, "curriculo_para_analise",
        lambda *args, **kwargs: "Currículo de teste",
    )

    resposta = client.post(f"/api/candidaturas/{candidatura.id}/analisar-aderencia", headers=headers)
    assert resposta.status_code == 200
    assert candidaturas_router.processar_proxima_analise_iaap() is True

    db_session.expire_all()
    evento = db_session.query(AuditoriaEvento).filter_by(
        acao="falhou análise IAAP", entidade_id=candidatura.id,
    ).one()
    assert evento.responsavel == "IAAP"
    assert "modelo indisponível" in evento.descricao


def test_analisar_aderencia_atualiza_cargos_aderentes_do_candidato(
    client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador,
    token_recrutador, mock_ollama
):
    import json
    from app.routers.candidaturas import processar_proxima_analise_iaap

    resposta_modelo = json.loads(mock_ollama["valor"])
    resposta_modelo["cargos_aderentes"] = [
        "Operador de Produção", "Auxiliar Industrial", "operador de producao"
    ]
    mock_ollama["valor"] = json.dumps(resposta_modelo, ensure_ascii=False)
    candidato = criar_candidato(curriculo_arquivo="curriculo-fake.pdf")
    candidatura = criar_candidatura(candidato, criar_vaga())
    headers = _headers_admin(criar_recrutador, token_recrutador)

    client.post(f"/api/candidaturas/{candidatura.id}/analisar-aderencia", headers=headers)
    assert processar_proxima_analise_iaap() is True

    detalhe = client.get(f"/api/candidatos/{candidato.id}", headers=headers).json()
    assert detalhe["cargos_aderentes"] == ["Operador de Produção", "Auxiliar Industrial"]


def test_analisar_aderencia_sem_curriculo_retorna_400(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, mock_ollama):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga())
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.post(f"/api/candidaturas/{candidatura.id}/analisar-aderencia", headers=headers)

    assert resposta.status_code == 400


def test_analise_ja_salva_nao_chama_ia_de_novo_sem_forcar(
    client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, mock_ollama, monkeypatch
):
    import app.routers.candidaturas as candidaturas_router

    candidato = criar_candidato(curriculo_arquivo="curriculo-fake.pdf")
    candidatura = criar_candidatura(candidato, criar_vaga())
    headers = _headers_admin(criar_recrutador, token_recrutador)

    client.post(f"/api/candidaturas/{candidatura.id}/analisar-aderencia", headers=headers)
    assert candidaturas_router.processar_proxima_analise_iaap() is True

    chamadas = {"n": 0}
    original = candidaturas_router.gerar_texto_llm

    def contando(*args, **kwargs):
        chamadas["n"] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(candidaturas_router, "gerar_texto_llm", contando)

    resposta = client.post(f"/api/candidaturas/{candidatura.id}/analisar-aderencia", headers=headers)

    assert resposta.status_code == 200
    assert resposta.json()["status"] == "concluida"
    assert chamadas["n"] == 0  # usou o texto em cache, não chamou a IA de novo
