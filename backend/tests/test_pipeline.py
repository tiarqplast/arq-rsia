"""Transições do Pipeline e etapa "Analisados IAAP" (item 2 do tópico de
testes da PENDENCIAS_TECNICAS.md)."""


def _headers_admin(criar_recrutador, token_recrutador):
    admin = criar_recrutador()
    return token_recrutador(admin)


def test_transicao_sequencial_valida(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga())
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.put(f"/api/candidaturas/{candidatura.id}", json={"status": "analisados"}, headers=headers)

    assert resposta.status_code == 200
    assert resposta.json()["status"] == "analisados"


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
        json={"status": "reprovado", "motivo_reprovacao": "Não atende aos requisitos técnicos."},
        headers=headers,
    )

    assert resposta.status_code == 200


def test_reprovar_sem_motivo_e_bloqueado(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador):
    candidatura = criar_candidatura(criar_candidato(), criar_vaga(), status="entrevista")
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.put(f"/api/candidaturas/{candidatura.id}", json={"status": "reprovado"}, headers=headers)
    assert resposta.status_code == 400

    resposta_espacos = client.put(
        f"/api/candidaturas/{candidatura.id}", json={"status": "reprovado", "motivo_reprovacao": "   "}, headers=headers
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
        json={"status": "reprovado", "motivo_reprovacao": "Pretensão salarial incompatível."},
        headers=headers,
    )

    banco = client.get("/api/candidatos", headers=headers).json()
    processo = banco[0]["processos"][0]
    assert processo["status_atual"] == "reprovado"
    assert processo["motivo_reprovacao"] == "Pretensão salarial incompatível."


def test_nao_pode_ir_direto_de_inscritos_para_analisados_iaap(client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador):
    # "Analisados IAAP" só é preenchida automaticamente pela análise de
    # aderência — mover manualmente pra lá a partir de Inscritos é bloqueado.
    candidatura = criar_candidatura(criar_candidato(), criar_vaga())
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.put(f"/api/candidaturas/{candidatura.id}", json={"status": "analisados_iaap"}, headers=headers)

    assert resposta.status_code == 400


def test_analisar_aderencia_move_para_analisados_iaap_e_salva_veredito(
    client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador, mock_ollama
):
    candidato = criar_candidato(curriculo_arquivo="curriculo-fake.pdf", curriculo_nome_original="curriculo.pdf")
    candidatura = criar_candidatura(candidato, criar_vaga())
    headers = _headers_admin(criar_recrutador, token_recrutador)

    resposta = client.post(f"/api/candidaturas/{candidatura.id}/analisar-aderencia", headers=headers)
    assert resposta.status_code == 200
    assert "aderente" in resposta.text.lower()

    # A escrita acontece no callback ao_concluir, fora do ciclo de vida da
    # requisição original (ver docstring de gerar_stream_ollama) — o
    # TestClient já espera o gerador terminar antes de devolver a resposta,
    # então a leitura seguinte já enxerga o resultado salvo.
    candidatura_atualizada = client.get("/api/candidaturas?vaga_id=" + str(candidatura.vaga_id), headers=headers).json()
    assert candidatura_atualizada[0]["status"] == "analisados_iaap"
    assert candidatura_atualizada[0]["analise_aderencia_veredito"] == "aderente"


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

    chamadas = {"n": 0}
    original = candidaturas_router.gerar_stream_ollama

    def contando(*args, **kwargs):
        chamadas["n"] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(candidaturas_router, "gerar_stream_ollama", contando)

    resposta = client.post(f"/api/candidaturas/{candidatura.id}/analisar-aderencia", headers=headers)

    assert resposta.status_code == 200
    assert chamadas["n"] == 0  # usou o texto em cache, não chamou a IA de novo
