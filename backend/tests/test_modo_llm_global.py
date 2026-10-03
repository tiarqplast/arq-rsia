"""O modelo da IAAP é escolhido só pelo admin e vale para todos os usuários."""
from app.models import AnaliseIAAPJob, AuditoriaEvento


def _perfil_recrutador(criar_recrutador, criar_perfil_acesso):
    criar_perfil_acesso("recrutador", dashboard="visualizar", pipeline="editar", banco_talentos="editar", vagas="editar")
    return criar_recrutador(email="comum@teste.com", perfil="recrutador", nome="Recrutador Comum")


def test_sem_escolha_vale_o_padrao_do_ambiente(client, criar_recrutador, token_recrutador):
    resposta = client.get("/api/ia/configuracao", headers=token_recrutador(criar_recrutador()))

    assert resposta.json()["modo_atual"] == "automatico"


def test_recrutador_nao_altera_o_modelo(client, criar_recrutador, criar_perfil_acesso, token_recrutador):
    recrutador = _perfil_recrutador(criar_recrutador, criar_perfil_acesso)

    resposta = client.put("/api/ia/configuracao/modo", json={"modo": "local"}, headers=token_recrutador(recrutador))

    assert resposta.status_code == 403


def test_escolha_do_admin_vale_para_todos_e_fica_na_auditoria(client, db_session, criar_recrutador, criar_perfil_acesso, token_recrutador):
    admin = criar_recrutador()
    recrutador = _perfil_recrutador(criar_recrutador, criar_perfil_acesso)

    resposta = client.put("/api/ia/configuracao/modo", json={"modo": "local"}, headers=token_recrutador(admin))

    assert resposta.status_code == 200
    assert client.get("/api/ia/configuracao", headers=token_recrutador(recrutador)).json()["modo_atual"] == "local"
    evento = db_session.query(AuditoriaEvento).filter_by(acao="alterou modelo da IAAP").one()
    assert "de Automático (IAAP local, depois secundário) para IAAP local" in evento.descricao and evento.responsavel == admin.nome


def test_analise_pedida_por_recrutador_usa_o_modo_global_e_ignora_o_navegador(
    client, db_session, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, criar_perfil_acesso, token_recrutador
):
    admin = criar_recrutador()
    recrutador = _perfil_recrutador(criar_recrutador, criar_perfil_acesso)
    client.put("/api/ia/configuracao/modo", json={"modo": "local"}, headers=token_recrutador(admin))
    candidato = criar_candidato(curriculo_arquivo="curriculo-fake.pdf", curriculo_nome_original="curriculo.pdf")
    candidatura = criar_candidatura(candidato, criar_vaga())

    # Mesmo que o navegador ainda mande a escolha antiga, ela não vale mais.
    cabecalhos = dict(token_recrutador(recrutador), **{"X-LLM-Mode": "automatico"})
    resposta = client.post(f"/api/candidaturas/{candidatura.id}/analisar-aderencia", headers=cabecalhos)

    assert resposta.status_code == 200
    db_session.expire_all()
    assert db_session.query(AnaliseIAAPJob).one().modo_llm == "local"


def test_modelo_secundario_nao_configurado_e_recusado(client, criar_recrutador, token_recrutador):
    resposta = client.put("/api/ia/configuracao/modo", json={"modo": "secundario"}, headers=token_recrutador(criar_recrutador()))

    assert resposta.status_code == 503


def test_modo_invalido_e_recusado(client, criar_recrutador, token_recrutador):
    resposta = client.put("/api/ia/configuracao/modo", json={"modo": "qualquer"}, headers=token_recrutador(criar_recrutador()))

    assert resposta.status_code == 400
