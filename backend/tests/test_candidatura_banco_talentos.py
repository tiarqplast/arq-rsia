"""Candidatura, currículo e Banco de Talentos (item 2 do tópico de testes da
PENDENCIAS_TECNICAS.md)."""


def _cadastro_payload(vaga_id=None, **overrides):
    dados = dict(nome="Fulano de Tal", email="fulano@teste.com", cpf="111.111.111-11")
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


def test_contagem_por_area_conta_candidatos_distintos(client, criar_vaga, criar_recrutador, token_recrutador):
    vaga_ti = criar_vaga(area="Tecnologia da Informação", status="publicada")
    vaga_rh = criar_vaga(area="Recursos Humanos", status="publicada")
    client.post("/api/candidatos/cadastro", data=_cadastro_payload(vaga_id=vaga_ti.id, email="a@teste.com", cpf="1"))
    client.post("/api/candidatos/cadastro", data=_cadastro_payload(vaga_id=vaga_rh.id, email="b@teste.com", cpf="2"))
    client.post("/api/candidatos/cadastro", data=_cadastro_payload(vaga_id=vaga_rh.id, email="c@teste.com", cpf="3"))

    admin = criar_recrutador()
    resposta = client.get("/api/candidatos/contagem-por-area", headers=token_recrutador(admin))

    contagens = {linha["area"]: linha["total"] for linha in resposta.json()}
    assert contagens == {"Tecnologia da Informação": 1, "Recursos Humanos": 2}
