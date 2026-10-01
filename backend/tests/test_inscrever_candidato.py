"""Inscrição de um candidato numa vaga aberta pelo Banco de Talentos."""
from app.models import AuditoriaEvento, Candidatura, CandidaturaHistorico, SugestaoVagaIAAP


def _inscrever(client, headers, candidato, vaga):
    return client.post(f"/api/candidatos/{candidato.id}/inscrever", json={"vaga_id": vaga.id}, headers=headers)


def test_inscreve_em_vaga_aberta_e_registra_historico_e_auditoria(client, criar_recrutador, token_recrutador, criar_candidato, criar_vaga, db_session):
    admin = criar_recrutador(nome="Ana RH")
    candidato, vaga = criar_candidato(), criar_vaga(status="publicada", titulo="Eletricista")

    resposta = _inscrever(client, token_recrutador(admin), candidato, vaga)

    assert resposta.status_code == 201, resposta.text
    assert [(p["vaga_id"], p["status_atual"]) for p in resposta.json()["processos"]] == [(vaga.id, "inscritos")]
    historico = db_session.query(CandidaturaHistorico).one()
    assert (historico.status, historico.alterado_por) == ("inscritos", "Ana RH")
    assert db_session.query(AuditoriaEvento).filter_by(acao="inscreveu candidato em vaga").count() == 1


def test_aceita_sugestao_pendente_da_iaap_para_a_mesma_vaga(client, criar_recrutador, token_recrutador, criar_candidato, criar_vaga, db_session):
    candidato, vaga = criar_candidato(), criar_vaga(status="publicada")
    db_session.add(SugestaoVagaIAAP(candidato_id=candidato.id, vaga_id=vaga.id, pontuacao=60, justificativa="ok", elegivel=False))
    db_session.commit()

    assert _inscrever(client, token_recrutador(criar_recrutador()), candidato, vaga).status_code == 201

    db_session.expire_all()
    assert db_session.query(SugestaoVagaIAAP).one().status == "aceita"
    assert db_session.query(Candidatura).one().status == "inscritos"


def test_nao_inscreve_duas_vezes_nem_em_vaga_fechada(client, criar_recrutador, token_recrutador, criar_candidato, criar_vaga, criar_candidatura):
    headers = token_recrutador(criar_recrutador())
    candidato = criar_candidato()
    vaga = criar_vaga(status="publicada")
    criar_candidatura(candidato, vaga, status="reprovado")

    repetida = _inscrever(client, headers, candidato, vaga)
    fechada = _inscrever(client, headers, candidato, criar_vaga(status="encerrada"))

    assert repetida.status_code == 409 and "reprovado" in repetida.json()["detail"]
    assert fechada.status_code == 400


def test_exige_permissao_de_editar_pipeline(client, criar_recrutador, criar_perfil_acesso, token_recrutador, criar_candidato, criar_vaga):
    criar_perfil_acesso("so_banco", banco_talentos="editar", pipeline="visualizar")
    headers = token_recrutador(criar_recrutador(email="b@teste.com", perfil="so_banco"))

    assert _inscrever(client, headers, criar_candidato(), criar_vaga(status="publicada")).status_code == 403
