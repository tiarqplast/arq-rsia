"""Candidatura, currículo e Banco de Talentos (item 2 do tópico de testes da
PENDENCIAS_TECNICAS.md)."""

from datetime import datetime, timedelta

from fastapi.responses import StreamingResponse

from app.models import AnaliseCompatibilidadeHistorico


def _cadastro_payload(vaga_id=None, **overrides):
    dados = dict(
        nome="Fulano de Tal",
        email="fulano@teste.com",
        cpf="111.111.111-11",
        consentimento_privacidade="true",
    )
    if vaga_id is not None:
        dados["vaga_id"] = vaga_id
    dados.update(overrides)
    return dados


def test_candidatura_publica_cria_candidato_e_historico(client, criar_vaga, criar_recrutador, token_recrutador):
    vaga = criar_vaga(status="publicada")

    resposta = client.post("/api/candidatos/cadastro", data=_cadastro_payload(vaga_id=vaga.id))

    assert resposta.status_code == 201
    corpo = resposta.json()
    assert corpo["candidatura_registrada"] is True
    assert corpo["ja_candidatado"] is False

    admin = criar_recrutador()
    banco = client.get("/api/candidatos", headers=token_recrutador(admin)).json()
    assert len(banco) == 1
    candidato = banco[0]
    assert candidato["nome"] == "Fulano de Tal"
    assert len(candidato["processos"]) == 1
    processo = candidato["processos"][0]
    assert processo["vaga_titulo"] == vaga.titulo
    assert processo["vaga_area"] == vaga.area
    assert processo["status_atual"] == "inscritos"
    assert [h["status"] for h in processo["historico"]] == ["inscritos"]


def test_segunda_candidatura_mesma_vaga_nao_duplica(client, criar_vaga):
    vaga = criar_vaga(status="publicada")
    client.post("/api/candidatos/cadastro", data=_cadastro_payload(vaga_id=vaga.id))

    resposta = client.post("/api/candidatos/cadastro", data=_cadastro_payload(vaga_id=vaga.id))

    assert resposta.status_code == 201
    corpo = resposta.json()
    assert corpo["candidatura_registrada"] is False
    assert corpo["ja_candidatado"] is True


def test_candidatura_para_vaga_nao_publicada_retorna_400(client, criar_vaga):
    vaga = criar_vaga(status="rascunho")

    resposta = client.post("/api/candidatos/cadastro", data=_cadastro_payload(vaga_id=vaga.id))

    assert resposta.status_code == 400


def test_cadastro_sem_vaga_nao_cria_candidatura(client):
    resposta = client.post("/api/candidatos/cadastro", data=_cadastro_payload())

    assert resposta.status_code == 201
    corpo = resposta.json()
    assert corpo["candidatura_registrada"] is False
    assert corpo["ja_candidatado"] is False


def test_banco_talentos_usa_melhor_analise_recente_de_cada_vaga(
    client, db_session, criar_vaga, criar_candidato, criar_recrutador, token_recrutador
):
    candidato = criar_candidato()
    sem_analise = criar_candidato(email="sem.analise@teste.com")
    vaga_a = criar_vaga(titulo="Analista")
    vaga_b = criar_vaga(titulo="Coordenador")
    agora = datetime.utcnow()

    def analise(vaga, nota, quando, veredito):
        return AnaliseCompatibilidadeHistorico(
            candidato_id=candidato.id, vaga_id=vaga.id, origem="pipeline",
            configuracao="{}", criterios_pontuacoes="{}", pontuacao=nota,
            elegivel=True, veredito=veredito, criado_em=quando,
        )

    db_session.add_all([
        analise(vaga_a, 95, agora - timedelta(days=2), "aderente"),
        analise(vaga_a, 70, agora - timedelta(days=1), "parcial"),
        analise(vaga_b, 84, agora, "aderente"),
    ])
    db_session.commit()

    resposta = client.get("/api/candidatos", headers=token_recrutador(criar_recrutador()))

    assert resposta.status_code == 200
    por_id = {item["id"]: item for item in resposta.json()}
    assert por_id[candidato.id]["melhor_aderencia_iaap_pontuacao"] == 84
    assert por_id[candidato.id]["melhor_aderencia_iaap_veredito"] == "aderente"
    assert por_id[candidato.id]["melhor_aderencia_iaap_vaga_titulo"] == "Coordenador"
    assert por_id[candidato.id]["melhor_aderencia_iaap_em"] is not None
    assert por_id[sem_analise.id]["melhor_aderencia_iaap_pontuacao"] is None


def test_download_curriculo_sem_anexo_retorna_404(client, criar_candidato, criar_recrutador, token_recrutador):
    candidato = criar_candidato()
    admin = criar_recrutador()

    resposta = client.get(f"/api/candidatos/{candidato.id}/curriculo", headers=token_recrutador(admin))

    assert resposta.status_code == 404


def test_download_curriculo_funciona_para_quem_tem_permissao(client, criar_candidato, criar_recrutador, token_recrutador, tmp_path):
    (tmp_path / "curriculos" / "arquivo.pdf").write_bytes(b"%PDF-1.4 conteudo fake")
    candidato = criar_candidato(curriculo_arquivo="arquivo.pdf", curriculo_nome_original="Curriculo Teste.pdf")
    admin = criar_recrutador()

    resposta = client.get(f"/api/candidatos/{candidato.id}/curriculo", headers=token_recrutador(admin))

    assert resposta.status_code == 200
    assert resposta.content == b"%PDF-1.4 conteudo fake"


def test_download_curriculo_sem_permissao_retorna_403(client, criar_candidato, criar_recrutador, criar_perfil_acesso, token_recrutador, tmp_path):
    (tmp_path / "curriculos" / "arquivo.pdf").write_bytes(b"conteudo")
    candidato = criar_candidato(curriculo_arquivo="arquivo.pdf")
    criar_perfil_acesso("sem_banco_talentos", banco_talentos="nenhum")
    recrutador = criar_recrutador(perfil="sem_banco_talentos")

    resposta = client.get(f"/api/candidatos/{candidato.id}/curriculo", headers=token_recrutador(recrutador))

    assert resposta.status_code == 403


def test_compartilhar_curriculo_exige_edicao_do_pipeline(
    client, criar_candidato, criar_recrutador, criar_perfil_acesso, token_recrutador, tmp_path
):
    (tmp_path / "curriculos" / "arquivo.pdf").write_bytes(b"%PDF-1.4 curriculo")
    candidato = criar_candidato(curriculo_arquivo="arquivo.pdf", curriculo_nome_original="Curriculo Candidato.pdf")
    criar_perfil_acesso("pipeline_so_visualiza", banco_talentos="nenhum", pipeline="visualizar")
    visualizador = criar_recrutador(perfil="pipeline_so_visualiza")

    bloqueada = client.get(
        f"/api/candidatos/{candidato.id}/curriculo-compartilhar",
        headers=token_recrutador(visualizador),
    )
    permitida = client.get(
        f"/api/candidatos/{candidato.id}/curriculo-compartilhar",
        headers=token_recrutador(criar_recrutador(email="editor.pipeline@teste.com")),
    )

    assert bloqueada.status_code == 403
    assert permitida.status_code == 200
    assert permitida.content == b"%PDF-1.4 curriculo"


def test_contagem_por_area_conta_candidatos_distintos(client, criar_vaga, criar_recrutador, token_recrutador):
    vaga_ti = criar_vaga(area="Tecnologia da Informação", status="publicada")
    vaga_rh = criar_vaga(area="Recursos Humanos", status="publicada")
    client.post("/api/candidatos/cadastro", data=_cadastro_payload(vaga_id=vaga_ti.id, email="a@teste.com", cpf="11111111111"))
    client.post("/api/candidatos/cadastro", data=_cadastro_payload(vaga_id=vaga_rh.id, email="b@teste.com", cpf="22222222222"))
    client.post("/api/candidatos/cadastro", data=_cadastro_payload(vaga_id=vaga_rh.id, email="c@teste.com", cpf="33333333333"))

    admin = criar_recrutador()
    resposta = client.get("/api/candidatos/contagem-por-area", headers=token_recrutador(admin))

    contagens = {linha["area"]: linha["total"] for linha in resposta.json()}
    assert contagens == {"Tecnologia da Informação": 1, "Recursos Humanos": 2}


def test_analisar_curriculo_retorna_sugestao_sem_criar_candidato(
    client, db_session, criar_recrutador, token_recrutador, monkeypatch
):
    from app.models import Candidato
    import app.routers.candidatos as candidatos_router

    admin = criar_recrutador()
    resposta_ia = '{"nome":"Ana Souza","email":"ana@teste.com","cpf":"","genero":"Feminino","pais":"Brasil","nascimento":"","telefone":"","cep":"","estado":"SP","cidade":"Boituva","estado_civil":"","formacao":"Ensino Médio","ultimo_cargo":"Auxiliar"}'
    monkeypatch.setattr(candidatos_router, "extrair_texto_curriculo", lambda caminho: "Currículo de Ana Souza")
    monkeypatch.setattr(candidatos_router, "gerar_stream_llm", lambda *args, **kwargs: StreamingResponse(iter([resposta_ia]), media_type="text/plain"))

    resposta = client.post(
        "/api/candidatos/importar-curriculo/analisar",
        headers=token_recrutador(admin),
        files={"curriculo": ("ana.pdf", b"%PDF-1.4 fake", "application/pdf")},
    )

    assert resposta.status_code == 200
    assert resposta.json()["nome"] == "Ana Souza"
    assert db_session.query(Candidato).count() == 0


def test_importar_curriculo_cria_candidato_arquivo_e_auditoria(
    client, db_session, criar_recrutador, token_recrutador, tmp_path
):
    from app.models import AuditoriaEvento, Candidato, Candidatura

    admin = criar_recrutador(nome="Maria RH")
    resposta = client.post(
        "/api/candidatos/importar-curriculo",
        headers=token_recrutador(admin),
        data={
            "nome": "ANA SOUZA DA SILVA",
            "email": "ANA@TESTE.COM",
            "cpf": "222.222.222-22",
            "cidade": "Boituva",
            "ultimo_cargo": "Auxiliar de Logística",
            "cargos_aderentes": '["Auxiliar de Logística", "Assistente de Expedição"]',
            "origem_autorizada": "true",
        },
        files={"curriculo": ("Curriculo Ana.pdf", b"%PDF-1.4 conteudo", "application/pdf")},
    )

    assert resposta.status_code == 201
    assert resposta.json()["nome"] == "Ana Souza da Silva"
    assert resposta.json()["email"] == "ana@teste.com"
    assert resposta.json()["cargos_aderentes"] == ["Auxiliar de Logística", "Assistente de Expedição"]
    candidato = db_session.query(Candidato).one()
    assert candidato.cargos_aderentes == '["Auxiliar de Logística", "Assistente de Expedição"]'
    assert candidato.curriculo_nome_original == "Curriculo Ana.pdf"
    assert candidato.consentimento_privacidade_em is None
    assert (tmp_path / "curriculos" / candidato.curriculo_arquivo).read_bytes() == b"%PDF-1.4 conteudo"
    assert db_session.query(Candidatura).count() == 0
    auditoria = db_session.query(AuditoriaEvento).one()
    assert auditoria.responsavel == "Maria RH"
    assert auditoria.entidade_id == candidato.id


def test_banco_de_talentos_retorna_cargos_aderentes_normalizados(
    client, criar_candidato, criar_recrutador, token_recrutador
):
    criar_candidato(cargos_aderentes='["Operador de Produção", "operador de producao", "Auxiliar Industrial"]')
    admin = criar_recrutador()

    resposta = client.get("/api/candidatos", headers=token_recrutador(admin))

    assert resposta.status_code == 200
    assert resposta.json()[0]["cargos_aderentes"] == ["Operador de Produção", "Auxiliar Industrial"]


def test_importar_curriculo_bloqueia_duplicidade(client, criar_candidato, criar_recrutador, token_recrutador):
    criar_candidato(email="existente@teste.com")
    admin = criar_recrutador()

    resposta = client.post(
        "/api/candidatos/importar-curriculo",
        headers=token_recrutador(admin),
        data={
            "nome": "Outra Pessoa",
            "email": "EXISTENTE@TESTE.COM",
            "cpf": "333.333.333-33",
            "origem_autorizada": "true",
        },
        files={"curriculo": ("curriculo.pdf", b"conteudo", "application/pdf")},
    )

    assert resposta.status_code == 409
    assert "Já existe" in resposta.json()["detail"]


def test_importar_curriculo_exige_permissao_de_edicao(
    client, criar_recrutador, criar_perfil_acesso, token_recrutador
):
    criar_perfil_acesso("somente_visualiza_banco", banco_talentos="visualizar")
    recrutador = criar_recrutador(perfil="somente_visualiza_banco")

    resposta = client.post(
        "/api/candidatos/importar-curriculo/analisar",
        headers=token_recrutador(recrutador),
        files={"curriculo": ("curriculo.pdf", b"conteudo", "application/pdf")},
    )

    assert resposta.status_code == 403


def test_importar_curriculo_exige_origem_autorizada(client, criar_recrutador, token_recrutador):
    admin = criar_recrutador()
    resposta = client.post(
        "/api/candidatos/importar-curriculo",
        headers=token_recrutador(admin),
        data={"nome": "Ana", "email": "ana@teste.com", "cpf": "444.444.444-44"},
        files={"curriculo": ("curriculo.pdf", b"conteudo", "application/pdf")},
    )

    assert resposta.status_code == 400
    assert "canal autorizado" in resposta.json()["detail"]


def test_editar_candidato_completa_dados_e_registra_auditoria(
    client, db_session, criar_candidato, criar_recrutador, token_recrutador
):
    from app.models import AuditoriaEvento

    candidato = criar_candidato(nome="JOAO CARLOS", cidade=None, telefone=None)
    admin = criar_recrutador(nome="Maria RH")
    resposta = client.put(
        f"/api/candidatos/{candidato.id}",
        headers=token_recrutador(admin),
        json={
            "nome": "JOAO CARLOS DOS SANTOS",
            "email": candidato.email.upper(),
            "cpf": candidato.cpf,
            "genero": "Masculino",
            "pais": "Brasil",
            "nascimento": "10/05/1990",
            "telefone": "(15) 99999-9999",
            "cep": "18550-000",
            "estado": "SP",
            "cidade": "Boituva",
            "estado_civil": "Casado(a)",
            "formacao": "Ensino Médio",
            "ultimo_cargo": "Operador de Produção",
        },
    )

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["nome"] == "Joao Carlos dos Santos"
    assert corpo["email"] == candidato.email
    assert corpo["cidade"] == "Boituva"
    db_session.expire_all()
    evento = db_session.query(AuditoriaEvento).one()
    assert evento.acao == "atualizou cadastro"
    assert evento.responsavel == "Maria RH"
    assert "telefone" in evento.descricao


def test_editar_candidato_bloqueia_email_ou_cpf_duplicado(
    client, criar_candidato, criar_recrutador, token_recrutador
):
    primeiro = criar_candidato(email="primeiro@teste.com", cpf="11111111111")
    segundo = criar_candidato(email="segundo@teste.com", cpf="22222222222")
    admin = criar_recrutador()

    resposta = client.put(
        f"/api/candidatos/{segundo.id}",
        headers=token_recrutador(admin),
        json={"nome": segundo.nome, "email": primeiro.email.upper(), "cpf": segundo.cpf},
    )

    assert resposta.status_code == 409
    assert primeiro.nome in resposta.json()["detail"]


def test_editar_candidato_exige_permissao_de_edicao(
    client, criar_candidato, criar_recrutador, criar_perfil_acesso, token_recrutador
):
    candidato = criar_candidato()
    criar_perfil_acesso("banco_somente_leitura", banco_talentos="visualizar")
    recrutador = criar_recrutador(perfil="banco_somente_leitura")

    resposta = client.put(
        f"/api/candidatos/{candidato.id}",
        headers=token_recrutador(recrutador),
        json={"nome": candidato.nome, "email": candidato.email, "cpf": candidato.cpf},
    )

    assert resposta.status_code == 403


def test_iaap_persiste_sugestoes_apenas_para_vagas_abertas(
    client, db_session, criar_candidato, criar_vaga, criar_recrutador,
    token_recrutador, monkeypatch, tmp_path
):
    from fastapi.responses import StreamingResponse
    from app.models import AuditoriaEvento
    import app.routers.candidatos as candidatos_router

    (tmp_path / "curriculos" / "perfil.pdf").write_bytes(b"%PDF fake")
    candidato = criar_candidato(curriculo_arquivo="perfil.pdf", ultimo_cargo="Auxiliar de Logística")
    vaga_aberta = criar_vaga(titulo="Auxiliar de Logística", status="publicada")
    criar_vaga(titulo="Vaga encerrada", status="encerrada")
    admin = criar_recrutador()
    resposta_ia = (
        '[{"vaga_id":' + str(vaga_aberta.id) + ',"pontuacao":88,'
        '"justificativa":"Experiência compatível.","pontos_fortes":["Logística"],'
        '"pontos_atencao":["Confirmar horário"]}]'
    )
    monkeypatch.setattr(candidatos_router, "curriculo_para_analise", lambda sessao, candidato: "Experiência em logística")

    callbacks = {}

    def gerar(prompt, ao_concluir=None, ao_erro=None, **kwargs):
        assert "Vaga encerrada" not in prompt
        callbacks["concluir"] = ao_concluir
        callbacks["erro"] = ao_erro
        return StreamingResponse(iter([resposta_ia]), media_type="application/json")

    monkeypatch.setattr(candidatos_router, "gerar_stream_llm", gerar)
    resposta = client.post(
        f"/api/candidatos/{candidato.id}/sugestoes-vagas/analisar",
        headers=token_recrutador(admin),
    )
    assert resposta.status_code == 200
    # O callback real roda durante/depois do streaming, quando a sessão da
    # requisição já pode estar fechada. Ele não pode depender do objeto ORM do
    # recrutador que foi carregado naquela sessão.
    callbacks["concluir"](resposta_ia)

    sugestoes = client.get(
        f"/api/candidatos/{candidato.id}/sugestoes-vagas",
        headers=token_recrutador(admin),
    ).json()
    assert len(sugestoes) == 1
    assert sugestoes[0]["vaga_id"] == vaga_aberta.id
    assert sugestoes[0]["pontuacao"] == 88
    assert sugestoes[0]["status"] == "pendente"
    db_session.expire_all()
    eventos = db_session.query(AuditoriaEvento).filter_by(
        entidade="candidato", entidade_id=candidato.id,
    ).order_by(AuditoriaEvento.id).all()
    assert [evento.acao for evento in eventos] == [
        "solicitou triagem IAAP", "concluiu triagem IAAP",
    ]
    assert eventos[0].responsavel == admin.nome
    assert eventos[1].responsavel == "IAAP"


def test_adicionar_sugestoes_cria_candidaturas_em_inscritos(
    client, db_session, criar_candidato, criar_vaga, criar_recrutador, token_recrutador
):
    from app.models import AuditoriaEvento, Candidatura, CandidaturaHistorico, SugestaoVagaIAAP

    candidato = criar_candidato()
    vaga_um = criar_vaga(titulo="Vaga Um", status="publicada")
    vaga_dois = criar_vaga(titulo="Vaga Dois", status="publicada")
    for vaga, nota in [(vaga_um, 91), (vaga_dois, 76)]:
        db_session.add(SugestaoVagaIAAP(
            candidato_id=candidato.id, vaga_id=vaga.id, pontuacao=nota,
            justificativa="Perfil compatível", status="pendente",
            avaliacao_versao=vaga.avaliacao_iaap_versao, elegivel=True,
        ))
    db_session.commit()
    admin = criar_recrutador(nome="Maria RH")

    resposta = client.post(
        f"/api/candidatos/{candidato.id}/sugestoes-vagas/adicionar",
        headers=token_recrutador(admin),
        json={"vaga_ids": [vaga_um.id, vaga_dois.id]},
    )

    assert resposta.status_code == 200
    assert resposta.json()["candidaturas_adicionadas"] == 2
    db_session.expire_all()
    candidaturas = db_session.query(Candidatura).order_by(Candidatura.vaga_id).all()
    assert len(candidaturas) == 2
    assert {c.status for c in candidaturas} == {"inscritos"}
    historicos = db_session.query(CandidaturaHistorico).all()
    assert len(historicos) == 2
    assert all("sugestão da IAAP" in h.observacao for h in historicos)
    assert all(h.alterado_por == "Maria RH" for h in historicos)
    assert {s.status for s in db_session.query(SugestaoVagaIAAP).all()} == {"aceita"}
    assert db_session.query(AuditoriaEvento).filter_by(acao="adicionou sugestões ao pipeline").count() == 1


def test_adicionar_sugestoes_exige_edicao_no_pipeline(
    client, db_session, criar_candidato, criar_vaga, criar_recrutador, criar_perfil_acesso, token_recrutador
):
    from app.models import SugestaoVagaIAAP

    candidato = criar_candidato()
    vaga = criar_vaga(status="publicada")
    db_session.add(SugestaoVagaIAAP(
        candidato_id=candidato.id, vaga_id=vaga.id, pontuacao=80, justificativa="Compatível",
    ))
    db_session.commit()
    criar_perfil_acesso("sem_edicao_pipeline", banco_talentos="editar", pipeline="visualizar")
    recrutador = criar_recrutador(perfil="sem_edicao_pipeline")

    resposta = client.post(
        f"/api/candidatos/{candidato.id}/sugestoes-vagas/adicionar",
        headers=token_recrutador(recrutador),
        json={"vaga_ids": [vaga.id]},
    )

    assert resposta.status_code == 403


def test_sugestoes_usam_uma_unica_origem_na_versao_mais_atual(
    db_session, criar_candidato, criar_vaga, criar_candidatura
):
    import json

    from app.models import SugestaoVagaIAAP
    from app.routers.candidatos import _listar_sugestoes_candidato

    vaga = criar_vaga(avaliacao_iaap_versao=2)
    candidato = criar_candidato()
    candidatura = criar_candidatura(candidato, vaga)
    candidatura.analise_aderencia_texto = json.dumps({
        "criterios": {"indispensaveis": 40},
        "pontos_fortes": ["Evidência antiga"],
        "pontos_atencao": ["Atenção antiga"],
        "resumo_pratico": "Pipeline antigo",
    })
    candidatura.analise_aderencia_pontuacao = 40
    candidatura.analise_aderencia_veredito = "parcial"
    candidatura.analise_aderencia_versao = 1
    db_session.add(SugestaoVagaIAAP(
        candidato_id=candidato.id, vaga_id=vaga.id, pontuacao=90,
        justificativa="Sugestão atual", pontos_fortes="Evidência atual",
        pontos_atencao="Atenção atual",
        criterios_pontuacoes=json.dumps({"indispensaveis": 90}),
        avaliacao_versao=2, elegivel=True,
    ))
    db_session.commit()

    sugestao_atual = _listar_sugestoes_candidato(db_session, candidato.id)[0]
    assert sugestao_atual["pontuacao"] == 90
    assert sugestao_atual["criterios"] == {"indispensaveis": 90}
    assert sugestao_atual["justificativa"] == "Sugestão atual"
    assert sugestao_atual["analise_desatualizada"] is False

    candidatura.analise_aderencia_versao = 2
    candidatura.analise_aderencia_texto = json.dumps({
        "criterios": {"indispensaveis": 40},
        "pontos_fortes": ["Evidência do Pipeline"],
        "pontos_atencao": ["Atenção do Pipeline"],
        "resumo_pratico": "Pipeline atual",
    })
    db_session.commit()

    pipeline_atual = _listar_sugestoes_candidato(db_session, candidato.id)[0]
    assert pipeline_atual["pontuacao"] == 40
    assert pipeline_atual["criterios"] == {"indispensaveis": 40}
    assert pipeline_atual["justificativa"] == "Pipeline atual"
    assert pipeline_atual["pontos_fortes"] == "Evidência do Pipeline"
    assert pipeline_atual["elegivel"] is False
    assert pipeline_atual["analise_desatualizada"] is False
