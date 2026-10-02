"""Fechamento, reabertura e disponibilidade de posições da vaga (item 2 da
PENDENCIAS_TECNICAS.md — Vaga.quantidade / quantidade_preenchida /
quantidade_disponivel e a lógica de aprovar/reprovar em candidaturas.py)."""

SEQUENCIA_ATE_APROVADO = ["analisados", "entrevista", "proposta", "aprovado"]


def _mover_ate(client, headers, candidatura_id, sequencia, data_futura_iso):
    resposta = None
    for status in sequencia:
        if status == "proposta":
            # Entrevista → Proposta só é permitido marcando a entrevista como
            # "Realizada" (com avanço) na Agenda de Entrevistas — não mais via
            # PUT direto em /candidaturas (ver test_pipeline.py).
            entrevistas = client.get("/api/entrevistas", headers=headers).json()
            entrevista_id = [e for e in entrevistas if e["candidatura_id"] == candidatura_id][-1]["id"]
            resposta = client.put(
                f"/api/entrevistas/{entrevista_id}/status",
                json={"status": "realizada", "avancar_pipeline": True},
                headers=headers,
            )
            assert resposta.status_code == 200, resposta.text
            continue
        payload = {"status": status}
        if status == "entrevista":
            payload.update({
                "entrevista_data_hora": data_futura_iso(),
                "entrevista_entrevistador": "Maria Recrutadora",
                "entrevista_modalidade": "online",
            })
        resposta = client.put(f"/api/candidaturas/{candidatura_id}", json=payload, headers=headers)
        assert resposta.status_code == 200, resposta.text
    return resposta


def test_aprovar_consome_posicao_e_encerra_vaga_ao_zerar(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, data_futura_iso):
    vaga = criar_vaga(quantidade=1, status="publicada")
    candidato = criar_candidato()
    candidatura = criar_candidatura(candidato, vaga)
    admin = criar_recrutador()
    headers = token_recrutador(admin)

    _mover_ate(client, headers, candidatura.id, SEQUENCIA_ATE_APROVADO, data_futura_iso)

    vaga_atualizada = client.get(f"/api/vagas/{vaga.id}", headers=headers).json()
    assert vaga_atualizada["quantidade_preenchida"] == 1
    assert vaga_atualizada["quantidade_disponivel"] == 0
    assert vaga_atualizada["status"] == "encerrada"


def test_aprovar_falha_quando_vaga_sem_posicao_disponivel(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, data_futura_iso):
    vaga = criar_vaga(quantidade=1, status="publicada")
    admin = criar_recrutador()
    headers = token_recrutador(admin)

    primeiro = criar_candidatura(criar_candidato(), vaga)
    _mover_ate(client, headers, primeiro.id, SEQUENCIA_ATE_APROVADO, data_futura_iso)

    segundo = criar_candidatura(criar_candidato(), vaga)
    _mover_ate(client, headers, segundo.id, SEQUENCIA_ATE_APROVADO[:-1], data_futura_iso)  # até "proposta"
    resposta = client.put(f"/api/candidaturas/{segundo.id}", json={"status": "aprovado"}, headers=headers)

    assert resposta.status_code == 400


def test_reprovar_aprovado_libera_posicao_e_reabre_vaga_encerrada(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, data_futura_iso):
    vaga = criar_vaga(quantidade=1, status="publicada")
    candidatura = criar_candidatura(criar_candidato(), vaga)
    admin = criar_recrutador()
    headers = token_recrutador(admin)

    _mover_ate(client, headers, candidatura.id, SEQUENCIA_ATE_APROVADO, data_futura_iso)
    assert client.get(f"/api/vagas/{vaga.id}", headers=headers).json()["status"] == "encerrada"

    resposta = client.put(f"/api/candidaturas/{candidatura.id}", json={"status": "reprovado", "tipo_reprovacao": "Reprovação pela Diretoria", "motivo_reprovacao": "Motivo de teste."}, headers=headers)
    assert resposta.status_code == 200

    vaga_atualizada = client.get(f"/api/vagas/{vaga.id}", headers=headers).json()
    assert vaga_atualizada["quantidade_preenchida"] == 0
    assert vaga_atualizada["quantidade_disponivel"] == 1
    # Decisão de negócio confirmada: reabertura automática direto para "publicada".
    assert vaga_atualizada["status"] == "publicada"


def test_regredir_aprovado_para_proposta_libera_posicao_e_reabre_vaga(
    client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, data_futura_iso
):
    vaga = criar_vaga(quantidade=1, status="publicada")
    candidatura = criar_candidatura(criar_candidato(), vaga)
    headers = token_recrutador(criar_recrutador())
    _mover_ate(client, headers, candidatura.id, SEQUENCIA_ATE_APROVADO, data_futura_iso)

    resposta = client.put(
        f"/api/candidaturas/{candidatura.id}",
        json={"status": "proposta", "justificativa_regressao": "Renegociar a proposta salarial."},
        headers=headers,
    )

    assert resposta.status_code == 200
    vaga_atualizada = client.get(f"/api/vagas/{vaga.id}", headers=headers).json()
    assert vaga_atualizada["quantidade_preenchida"] == 0
    assert vaga_atualizada["quantidade_disponivel"] == 1
    assert vaga_atualizada["status"] == "publicada"


def test_regressao_entre_etapas_que_ocupam_vaga_mantem_posicao(
    client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, data_futura_iso
):
    vaga = criar_vaga(quantidade=2, status="publicada")
    candidatura = criar_candidatura(criar_candidato(), vaga)
    headers = token_recrutador(criar_recrutador())
    _mover_ate(client, headers, candidatura.id, SEQUENCIA_ATE_APROVADO + ["em_admissao"], data_futura_iso)

    resposta = client.put(
        f"/api/candidaturas/{candidatura.id}",
        json={"status": "aprovado", "justificativa_regressao": "Revisar documentação admissional."},
        headers=headers,
    )

    assert resposta.status_code == 200
    vaga_atualizada = client.get(f"/api/vagas/{vaga.id}", headers=headers).json()
    assert vaga_atualizada["quantidade_preenchida"] == 1
    assert vaga_atualizada["quantidade_disponivel"] == 1


def test_reprovar_em_admissao_tambem_libera_posicao(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, data_futura_iso):
    vaga = criar_vaga(quantidade=2, status="publicada")
    candidatura = criar_candidatura(criar_candidato(), vaga)
    admin = criar_recrutador()
    headers = token_recrutador(admin)

    _mover_ate(client, headers, candidatura.id, SEQUENCIA_ATE_APROVADO + ["em_admissao"], data_futura_iso)
    assert client.get(f"/api/vagas/{vaga.id}", headers=headers).json()["quantidade_preenchida"] == 1

    resposta = client.put(f"/api/candidaturas/{candidatura.id}", json={"status": "reprovado", "tipo_reprovacao": "Reprovação pela Diretoria", "motivo_reprovacao": "Motivo de teste."}, headers=headers)
    assert resposta.status_code == 200
    vaga_atualizada = client.get(f"/api/vagas/{vaga.id}", headers=headers).json()
    assert vaga_atualizada["quantidade_preenchida"] == 0
    assert vaga_atualizada["status"] == "publicada"  # nunca tinha chegado a encerrar (quantidade=2)


def test_mover_em_admissao_para_banco_talentos_libera_posicao(
    client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, data_futura_iso
):
    vaga = criar_vaga(quantidade=2, status="publicada")
    candidatura = criar_candidatura(criar_candidato(), vaga)
    headers = token_recrutador(criar_recrutador())
    _mover_ate(client, headers, candidatura.id, SEQUENCIA_ATE_APROVADO + ["em_admissao"], data_futura_iso)
    assert client.get(f"/api/vagas/{vaga.id}", headers=headers).json()["quantidade_preenchida"] == 1

    resposta = client.put(
        f"/api/candidaturas/{candidatura.id}",
        json={"status": "banco_talentos", "black_flag_desistente": True},
        headers=headers,
    )

    assert resposta.status_code == 200
    vaga_atualizada = client.get(f"/api/vagas/{vaga.id}", headers=headers).json()
    assert vaga_atualizada["quantidade_preenchida"] == 0
    assert vaga_atualizada["quantidade_disponivel"] == 2


def test_reprovar_antes_de_aprovar_nao_mexe_em_posicao(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador):
    vaga = criar_vaga(quantidade=1, status="publicada")
    candidatura = criar_candidatura(criar_candidato(), vaga)
    admin = criar_recrutador()
    headers = token_recrutador(admin)

    client.put(f"/api/candidaturas/{candidatura.id}", json={"status": "analisados"}, headers=headers)
    resposta = client.put(f"/api/candidaturas/{candidatura.id}", json={"status": "reprovado", "tipo_reprovacao": "Reprovação pela Diretoria", "motivo_reprovacao": "Motivo de teste."}, headers=headers)

    assert resposta.status_code == 200
    vaga_atualizada = client.get(f"/api/vagas/{vaga.id}", headers=headers).json()
    assert vaga_atualizada["quantidade_preenchida"] == 0
    assert vaga_atualizada["quantidade_disponivel"] == 1


def test_editar_quantidade_abaixo_do_preenchido_e_bloqueado(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, data_futura_iso):
    vaga = criar_vaga(quantidade=2, status="publicada")
    candidatura = criar_candidatura(criar_candidato(), vaga)
    admin = criar_recrutador()
    headers = token_recrutador(admin)
    _mover_ate(client, headers, candidatura.id, SEQUENCIA_ATE_APROVADO, data_futura_iso)  # preenchida=1

    resposta_invalida = client.put(f"/api/vagas/{vaga.id}", json={"quantidade": 0}, headers=headers)
    assert resposta_invalida.status_code == 400

    # Igual ao preenchido, a vaga não pode continuar publicada (sem posição livre).
    resposta_sem_posicao = client.put(f"/api/vagas/{vaga.id}", json={"quantidade": 1}, headers=headers)
    assert resposta_sem_posicao.status_code == 400

    resposta_valida = client.put(f"/api/vagas/{vaga.id}", json={"quantidade": 1, "status": "encerrada"}, headers=headers)
    assert resposta_valida.status_code == 200
