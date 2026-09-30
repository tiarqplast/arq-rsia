"""Visibilidade pública versus administrativa de vagas (item 1 da
PENDENCIAS_TECNICAS.md — GET /api/vagas e /api/vagas/{id})."""

from app.models import AuditoriaEvento, Candidatura, CandidaturaHistorico, PerfilVaga, Vaga


def test_listagem_sem_auth_so_mostra_publicada(client, criar_vaga):
    criar_vaga(titulo="Publicada", status="publicada")
    criar_vaga(titulo="Rascunho", status="rascunho")

    resposta = client.get("/api/vagas")

    assert resposta.status_code == 200
    titulos = [v["titulo"] for v in resposta.json()]
    assert titulos == ["Publicada"]


def test_status_all_sem_auth_e_ignorado_mostra_so_publicada(client, criar_vaga):
    criar_vaga(titulo="Publicada", status="publicada")
    criar_vaga(titulo="Aguardando", status="aguardando_aprovacao")

    resposta = client.get("/api/vagas?status=all")

    assert resposta.status_code == 200
    titulos = [v["titulo"] for v in resposta.json()]
    assert titulos == ["Publicada"]


def test_status_especifico_nao_publico_sem_auth_e_ignorado(client, criar_vaga):
    criar_vaga(titulo="Publicada", status="publicada")
    criar_vaga(titulo="Rascunho", status="rascunho")

    resposta = client.get("/api/vagas?status=rascunho")

    titulos = [v["titulo"] for v in resposta.json()]
    assert titulos == ["Publicada"]


def test_recrutador_sem_permissao_de_vagas_ve_so_publicada(client, criar_vaga, criar_recrutador, criar_perfil_acesso, token_recrutador):
    criar_vaga(titulo="Publicada", status="publicada")
    criar_vaga(titulo="Rascunho", status="rascunho")
    criar_perfil_acesso("so_dashboard", dashboard="visualizar")
    recrutador = criar_recrutador(perfil="so_dashboard")

    resposta = client.get("/api/vagas?status=all", headers=token_recrutador(recrutador))

    titulos = [v["titulo"] for v in resposta.json()]
    assert titulos == ["Publicada"]


def test_recrutador_com_permissao_de_vagas_ve_status_all(client, criar_vaga, criar_recrutador, criar_perfil_acesso, token_recrutador):
    criar_vaga(titulo="Publicada", status="publicada")
    criar_vaga(titulo="Rascunho", status="rascunho")
    criar_perfil_acesso("ve_vagas", vagas="visualizar")
    recrutador = criar_recrutador(perfil="ve_vagas")

    resposta = client.get("/api/vagas?status=all", headers=token_recrutador(recrutador))

    titulos = {v["titulo"] for v in resposta.json()}
    assert titulos == {"Publicada", "Rascunho"}


def test_obter_vaga_nao_publica_sem_permissao_da_404(client, criar_vaga):
    vaga = criar_vaga(titulo="Rascunho", status="rascunho")

    resposta = client.get(f"/api/vagas/{vaga.id}")

    assert resposta.status_code == 404


def test_obter_vaga_nao_publica_com_permissao_funciona(client, criar_vaga, criar_recrutador, criar_perfil_acesso, token_recrutador):
    vaga = criar_vaga(titulo="Rascunho", status="rascunho")
    criar_perfil_acesso("ve_vagas", vagas="visualizar")
    recrutador = criar_recrutador(perfil="ve_vagas")

    resposta = client.get(f"/api/vagas/{vaga.id}", headers=token_recrutador(recrutador))

    assert resposta.status_code == 200
    assert resposta.json()["titulo"] == "Rascunho"


def test_obter_vaga_publica_sem_auth_funciona(client, criar_vaga):
    vaga = criar_vaga(titulo="Publicada", status="publicada")

    resposta = client.get(f"/api/vagas/{vaga.id}")

    assert resposta.status_code == 200


def test_vaga_encerrada_nao_pode_ser_alterada(client, criar_vaga, criar_recrutador, token_recrutador):
    vaga = criar_vaga(titulo="Vaga encerrada", status="encerrada")
    headers = token_recrutador(criar_recrutador())

    resposta = client.put(f"/api/vagas/{vaga.id}", json={"titulo": "Título indevido"}, headers=headers)

    assert resposta.status_code == 400
    assert resposta.json()["detail"] == "Vagas encerradas não podem ser alteradas."
    assert client.get(f"/api/vagas/{vaga.id}", headers=headers).json()["titulo"] == "Vaga encerrada"


def test_criar_vaga_do_mesmo_perfil_lista_e_reaproveita_somente_apos_confirmacao(
    client, db_session, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador
):
    perfil = PerfilVaga(titulo="Operador de Máquina", area="Produção", descricao="Perfil")
    db_session.add(perfil)
    db_session.commit()
    anterior = criar_vaga(titulo="Operador de Máquina", status="encerrada", perfil_vaga_id=perfil.id)
    pendente = criar_candidato()
    aprovado = criar_candidato()
    criar_candidatura(pendente, anterior, status="entrevista")
    criar_candidatura(aprovado, anterior, status="aprovado")
    recrutador = criar_recrutador()

    resposta = client.post("/api/vagas", json={
        "titulo": "Operador de Máquina", "perfil_vaga_id": perfil.id, "area": "Produção", "quantidade": 1,
        "descricao": "Nova abertura.", "requisitos_indispensaveis": "Disponibilidade.", "status": "rascunho",
    }, headers=token_recrutador(recrutador))

    assert resposta.status_code == 201
    nova = resposta.json()
    assert nova["titulo"] == "Operador de Máquina"
    assert nova["candidatos_reaproveitados"] == 0
    assert [c["candidato_id"] for c in nova["candidatos_reaproveitaveis"]] == [pendente.id]
    candidaturas = client.get(f"/api/candidaturas?vaga_id={nova['id']}", headers=token_recrutador(recrutador)).json()
    assert candidaturas == []
    confirmado = client.post(f"/api/vagas/{nova['id']}/reaproveitar-candidatos", json={
        "candidaturas_origem_ids": [nova["candidatos_reaproveitaveis"][0]["candidatura_origem_id"]]
    }, headers=token_recrutador(recrutador))
    assert confirmado.status_code == 200
    assert confirmado.json()["candidatos_reaproveitados"] == 1
    candidaturas = client.get(f"/api/candidaturas?vaga_id={nova['id']}", headers=token_recrutador(recrutador)).json()
    assert [(c["candidato_id"], c["status"]) for c in candidaturas] == [(pendente.id, "inscritos")]
    historico = db_session.query(CandidaturaHistorico).filter_by(candidatura_id=candidaturas[0]["id"]).one()
    assert "Reaproveitado da vaga encerrada" in historico.observacao


def test_clonar_vaga_encerrada_lista_e_reaproveita_somente_apos_confirmacao(
    client, db_session, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador
):
    anterior = criar_vaga(titulo="Auxiliar de Produção", status="encerrada")
    pendente = criar_candidato()
    reprovado = criar_candidato()
    criar_candidatura(pendente, anterior, status="analisados")
    criar_candidatura(reprovado, anterior, status="reprovado")
    recrutador = criar_recrutador()

    total_antes = db_session.query(Vaga).count()
    headers = token_recrutador(recrutador)
    resposta = client.post(f"/api/vagas/{anterior.id}/clonar", headers=headers)

    assert resposta.status_code == 200
    dados_clonados = resposta.json()
    assert "id" not in dados_clonados
    assert "codigo" not in dados_clonados
    assert dados_clonados["status"] == "rascunho"
    assert dados_clonados["vaga_clonada_de_id"] == anterior.id
    assert db_session.query(Vaga).count() == total_antes
    assert db_session.query(AuditoriaEvento).filter_by(acao="clonou").count() == 0

    criada = client.post("/api/vagas", json=dados_clonados, headers=headers)

    assert criada.status_code == 201
    nova = criada.json()
    assert nova["vaga_origem_id"] == anterior.id
    assert db_session.query(Vaga).count() == total_antes + 1
    assert db_session.query(AuditoriaEvento).filter_by(acao="clonou", entidade_id=nova["id"]).count() == 1
    assert [c["candidato_id"] for c in nova["candidatos_reaproveitaveis"]] == [pendente.id]
    candidaturas = client.get(f"/api/candidaturas?vaga_id={nova['id']}", headers=token_recrutador(recrutador)).json()
    assert candidaturas == []
    confirmado = client.post(f"/api/vagas/{nova['id']}/reaproveitar-candidatos", json={
        "candidaturas_origem_ids": [nova["candidatos_reaproveitaveis"][0]["candidatura_origem_id"]]
    }, headers=token_recrutador(recrutador))
    assert confirmado.status_code == 200
    candidaturas = client.get(f"/api/candidaturas?vaga_id={nova['id']}", headers=token_recrutador(recrutador)).json()
    assert [(c["candidato_id"], c["status"]) for c in candidaturas] == [(pendente.id, "inscritos")]


def test_clonar_vaga_aberta_reaproveita_candidatos_de_encerradas_do_mesmo_perfil(
    client, db_session, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador
):
    perfil = PerfilVaga(titulo="Operador", area="Produção", descricao="Perfil")
    db_session.add(perfil)
    db_session.commit()
    encerrada = criar_vaga(titulo="Operador anterior", status="encerrada", perfil_vaga_id=perfil.id)
    aberta = criar_vaga(titulo="Operador atual", status="publicada", perfil_vaga_id=perfil.id)
    candidato = criar_candidato()
    criar_candidatura(candidato, encerrada, status="entrevista")
    headers = token_recrutador(criar_recrutador())

    dados_clonados = client.post(f"/api/vagas/{aberta.id}/clonar", headers=headers).json()
    criada = client.post("/api/vagas", json=dados_clonados, headers=headers)

    assert criada.status_code == 201
    nova = criada.json()
    assert nova["vaga_origem_id"] is None
    assert [item["candidato_id"] for item in nova["candidatos_reaproveitaveis"]] == [candidato.id]
    assert db_session.query(AuditoriaEvento).filter_by(acao="clonou", entidade_id=nova["id"]).count() == 1


def test_publicar_vaga_sugere_e_inclui_talentos_por_cargo_aderente(
    client, db_session, criar_candidato, criar_recrutador, token_recrutador
):
    aderente = criar_candidato(
        nome="Ana Operadora",
        email="ana.operadora@teste.com",
        cargos_aderentes='["Operador de Produção", "Auxiliar Industrial"]',
    )
    criar_candidato(
        nome="Bruno Administrativo",
        email="bruno.adm@teste.com",
        cpf="222",
        cargos_aderentes='["Auxiliar Administrativo"]',
    )
    criar_candidato(
        nome="Carla Desistente",
        email="carla.desistente@teste.com",
        cpf="333",
        cargos_aderentes='["Operador de Produção"]',
        black_flag_desistente=True,
    )
    recrutador = criar_recrutador(nome="Maria RH")
    headers = token_recrutador(recrutador)

    resposta = client.post("/api/vagas", json={
        "titulo": "Operador de Produção II", "area": "Produção", "quantidade": 1,
        "descricao": "Nova abertura.", "requisitos_indispensaveis": "Disponibilidade.", "status": "publicada",
    }, headers=headers)

    assert resposta.status_code == 201
    vaga = resposta.json()
    assert [item["candidato_id"] for item in vaga["candidatos_sugeridos"]] == [aderente.id]
    sugestao = vaga["candidatos_sugeridos"][0]
    assert sugestao["origem"] == "cargo_aderente"
    assert sugestao["cargo_aderente"] == "Operador de Produção"

    confirmacao = client.post(
        f"/api/vagas/{vaga['id']}/reaproveitar-candidatos",
        json={"candidato_ids": [aderente.id]},
        headers=headers,
    )

    assert confirmacao.status_code == 200
    assert confirmacao.json()["candidatos_reaproveitados"] == 1
    candidatura = db_session.query(Candidatura).filter_by(vaga_id=vaga["id"], candidato_id=aderente.id).one()
    historico = db_session.query(CandidaturaHistorico).filter_by(candidatura_id=candidatura.id).one()
    assert "aderência ao cargo" in historico.observacao
    assert "Operador de Produção" in historico.observacao


def test_sugestoes_por_cargo_aparecem_ao_publicar_um_rascunho(
    client, criar_candidato, criar_recrutador, token_recrutador
):
    candidato = criar_candidato(cargos_aderentes='["Analista de Qualidade"]')
    headers = token_recrutador(criar_recrutador())
    criada = client.post("/api/vagas", json={
        "titulo": "Analista de Qualidade", "area": "Qualidade", "quantidade": 1,
        "descricao": "Nova abertura.", "requisitos_indispensaveis": "Experiência.", "status": "rascunho",
    }, headers=headers).json()
    assert criada["candidatos_sugeridos"] == []

    publicada = client.put(
        f"/api/vagas/{criada['id']}", json={"status": "publicada"}, headers=headers
    )

    assert publicada.status_code == 200
    assert [item["candidato_id"] for item in publicada.json()["candidatos_sugeridos"]] == [candidato.id]


def test_stats_exige_permissao_de_dashboard(client, criar_vaga, criar_recrutador, criar_perfil_acesso, token_recrutador):
    criar_vaga(status="publicada")

    assert client.get("/api/stats").status_code == 401

    criar_perfil_acesso("sem_dashboard", vagas="editar")
    recrutador_sem_dashboard = criar_recrutador(email="a@teste.com", perfil="sem_dashboard")
    assert client.get("/api/stats", headers=token_recrutador(recrutador_sem_dashboard)).status_code == 403

    criar_perfil_acesso("com_dashboard", dashboard="visualizar")
    recrutador_com_dashboard = criar_recrutador(email="b@teste.com", perfil="com_dashboard")
    assert client.get("/api/stats", headers=token_recrutador(recrutador_com_dashboard)).status_code == 200
