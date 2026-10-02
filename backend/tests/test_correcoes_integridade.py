"""Correções da revisão de 02/10/2026: exclusões que o PostgreSQL recusava
(erro 500), e-mail/login duplicado na edição de usuário e CPF/e-mail de
candidato gravados em formatos diferentes."""
from app.models import Candidato, PerfilVaga, SugestaoVagaIAAP, Vaga
from app.routers.candidatos import buscar_candidato_existente


def _cadastro(**extra):
    return {"nome": "Fulano de Tal", "email": "fulano@teste.com", "cpf": "111.111.111-11",
            "consentimento_privacidade": "true", **extra}


def test_excluir_vaga_com_candidaturas_e_bloqueado_com_mensagem(
    client, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador
):
    vaga = criar_vaga()
    criar_candidatura(criar_candidato(), vaga)

    resposta = client.delete(f"/api/vagas/{vaga.id}", headers=token_recrutador(criar_recrutador()))

    assert resposta.status_code == 409
    assert "1 candidatura" in resposta.json()["detail"]


def test_excluir_vaga_sem_candidaturas_leva_sugestoes_e_mantem_copias(
    client, db_session, criar_vaga, criar_candidato, criar_recrutador, token_recrutador
):
    vaga_id = criar_vaga().id
    copia_id = criar_vaga(titulo="Cópia", vaga_origem_id=vaga_id).id
    db_session.add(SugestaoVagaIAAP(candidato_id=criar_candidato().id, vaga_id=vaga_id, pontuacao=70,
                                    justificativa="ok", status="pendente"))
    db_session.commit()

    assert client.delete(f"/api/vagas/{vaga_id}", headers=token_recrutador(criar_recrutador())).status_code == 204

    db_session.expire_all()
    assert db_session.get(Vaga, vaga_id) is None
    assert db_session.get(Vaga, copia_id).vaga_origem_id is None
    assert db_session.query(SugestaoVagaIAAP).count() == 0


def test_excluir_perfil_de_vaga_em_uso_e_bloqueado(client, db_session, criar_vaga, criar_recrutador, token_recrutador):
    perfil = PerfilVaga(titulo="Operador", area="Produção", descricao="desc")
    db_session.add(perfil)
    db_session.commit()
    criar_vaga(perfil_vaga_id=perfil.id, codigo="VAG-2026-000009")

    resposta = client.delete(f"/api/perfis-vaga/{perfil.id}", headers=token_recrutador(criar_recrutador()))

    assert resposta.status_code == 409
    assert "VAG-2026-000009" in resposta.json()["detail"]


def test_editar_usuario_com_email_ou_login_de_outro_retorna_409(client, db_session, criar_recrutador, token_recrutador):
    admin = criar_recrutador(email="admin@teste.com")
    outro = criar_recrutador(email="outro@teste.com")
    outro.login = "outro.login"
    db_session.commit()
    alvo = criar_recrutador(email="alvo@teste.com")
    headers = token_recrutador(admin)

    por_email = client.put(f"/api/recrutadores/{alvo.id}", json={"email": "OUTRO@teste.com"}, headers=headers)
    por_login = client.put(f"/api/recrutadores/{alvo.id}", json={"login": "outro.login"}, headers=headers)
    proprio = client.put(f"/api/recrutadores/{outro.id}", json={"email": "outro@teste.com", "login": "outro.login"}, headers=headers)

    assert (por_email.status_code, por_login.status_code, proprio.status_code) == (409, 409, 200)


def test_cpf_e_email_do_site_sao_padronizados_e_reconhecem_a_mesma_pessoa(client, db_session):
    assert client.post("/api/candidatos/cadastro", data=_cadastro()).status_code == 201
    candidato = db_session.query(Candidato).one()
    assert candidato.cpf == "11111111111"

    # Mesma pessoa: e-mail com maiúsculas e CPF sem pontuação.
    resposta = client.post("/api/candidatos/cadastro", data=_cadastro(email=" Fulano@Teste.COM ", cpf="11111111111"))

    assert resposta.status_code == 201
    db_session.expire_all()
    assert db_session.query(Candidato).count() == 1
    assert db_session.query(Candidato).one().email == "fulano@teste.com"


def test_cpf_incompleto_digitado_e_recusado(client):
    resposta = client.post("/api/candidatos/cadastro", data=_cadastro(cpf="111.111"))

    assert resposta.status_code == 400
    assert "11 dígitos" in resposta.json()["detail"]


def test_importacao_reconhece_cpf_formatado_e_descarta_cpf_incompleto(db_session, criar_candidato):
    existente = criar_candidato(email="maria@teste.com", cpf="12345678901")

    assert buscar_candidato_existente(db_session, "outro@teste.com", "123.456.789-01").id == existente.id
    assert buscar_candidato_existente(db_session, "outro@teste.com", "123.456") is None
