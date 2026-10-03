"""Modo da IAAP por tarefa (Configurações › IAAP): cada tarefa segue o modo
geral ou um modo/sequência próprio, definido só pelo admin."""
import app.llm_gateway as gateway
from app.models import AnaliseIAAPJob, AuditoriaEvento, ExecucaoLLM


def _com_secundario(monkeypatch):
    monkeypatch.setattr(gateway.config, "LLM_SECONDARY_CONFIGURED", True)
    monkeypatch.setattr(gateway.config, "LLM_SECONDARY_MODEL", "modelo-secundario")


def _tarefa(resposta, chave):
    return next(t for t in resposta.json()["tarefas"] if t["chave"] == chave)


def test_sem_escolha_todas_as_tarefas_seguem_o_modo_geral(client, criar_recrutador, token_recrutador):
    admin = criar_recrutador()
    client.put("/api/ia/configuracao/modo", json={"modo": "local"}, headers=token_recrutador(admin))

    resposta = client.get("/api/ia/tarefas", headers=token_recrutador(admin))

    assert resposta.status_code == 200
    assert {t["chave"] for t in resposta.json()["tarefas"]} == set(gateway.TAREFAS_IAAP)
    assert all(t["modo"] == "padrao" and t["modo_efetivo"] == "local" for t in resposta.json()["tarefas"])


def test_modo_da_tarefa_vale_so_para_ela_e_fica_na_auditoria(
    client, db_session, monkeypatch, criar_recrutador, token_recrutador
):
    _com_secundario(monkeypatch)
    admin = criar_recrutador()

    resposta = client.put("/api/ia/tarefas/candidaturas.aderencia", json={"modo": "secundario_local"},
                          headers=token_recrutador(admin))

    assert resposta.status_code == 200
    assert _tarefa(resposta, "candidaturas.aderencia")["modo_efetivo"] == "secundario_local"
    assert _tarefa(resposta, "banco.busca.interpretar")["modo_efetivo"] == "automatico"
    evento = db_session.query(AuditoriaEvento).filter_by(acao="alterou modelo da IAAP").one()
    assert '"Análise de aderência"' in evento.descricao and "depois IAAP local" in evento.descricao


def test_voltar_ao_padrao_segue_o_modo_geral(client, monkeypatch, criar_recrutador, token_recrutador):
    _com_secundario(monkeypatch)
    cabecalhos = token_recrutador(criar_recrutador())
    client.put("/api/ia/tarefas/candidatos.experiencias", json={"modo": "secundario"}, headers=cabecalhos)

    resposta = client.put("/api/ia/tarefas/candidatos.experiencias", json={"modo": "padrao"}, headers=cabecalhos)

    assert _tarefa(resposta, "candidatos.experiencias")["modo"] == "padrao"
    assert _tarefa(resposta, "candidatos.experiencias")["modo_efetivo"] == "automatico"


def test_secundario_desconfigurado_depois_da_escolha_volta_ao_modo_geral(
    client, db_session, monkeypatch, criar_recrutador, token_recrutador
):
    _com_secundario(monkeypatch)
    admin = criar_recrutador()
    client.put("/api/ia/configuracao/modo", json={"modo": "local"}, headers=token_recrutador(admin))
    client.put("/api/ia/tarefas/candidaturas.aderencia", json={"modo": "secundario"}, headers=token_recrutador(admin))
    monkeypatch.setattr(gateway.config, "LLM_SECONDARY_CONFIGURED", False)

    assert gateway.modo_llm_tarefa(db_session, "candidaturas.aderencia") == "local"


def test_analise_de_aderencia_usa_o_modo_da_tarefa(
    client, db_session, monkeypatch, criar_vaga, criar_candidato, criar_candidatura, criar_recrutador, token_recrutador
):
    _com_secundario(monkeypatch)
    admin = criar_recrutador()
    client.put("/api/ia/configuracao/modo", json={"modo": "local"}, headers=token_recrutador(admin))
    client.put("/api/ia/tarefas/candidaturas.aderencia", json={"modo": "secundario"}, headers=token_recrutador(admin))
    candidato = criar_candidato(curriculo_arquivo="curriculo-fake.pdf", curriculo_nome_original="curriculo.pdf")
    candidatura = criar_candidatura(candidato, criar_vaga())

    client.post(f"/api/candidaturas/{candidatura.id}/analisar-aderencia", headers=token_recrutador(admin))

    db_session.expire_all()
    assert db_session.query(AnaliseIAAPJob).one().modo_llm == "secundario"


def test_desempenho_agrupa_versoes_da_tarefa(client, db_session, criar_recrutador, token_recrutador):
    db_session.add_all([
        ExecucaoLLM(tarefa="candidaturas.aderencia.v1", modo_solicitado="automatico", provedor_usado="local",
                    sucesso=True, duracao_ms=300000),
        ExecucaoLLM(tarefa="candidaturas.aderencia.v2", modo_solicitado="automatico", provedor_usado="local",
                    sucesso=True, duracao_ms=100000),
        ExecucaoLLM(tarefa="candidaturas.aderencia.v2", modo_solicitado="automatico", sucesso=False, duracao_ms=500),
    ])
    db_session.commit()

    resposta = client.get("/api/ia/tarefas", headers=token_recrutador(criar_recrutador()))

    desempenho = _tarefa(resposta, "candidaturas.aderencia")["desempenho"]
    assert desempenho["execucoes"] == 3 and desempenho["falhas"] == 1
    assert desempenho["provedores"]["local"] == {"execucoes": 2, "tempo_medio_ms": 200000}


def test_somente_admin_altera_e_valida_a_tarefa(client, monkeypatch, criar_recrutador, criar_perfil_acesso, token_recrutador):
    criar_perfil_acesso("recrutador", pipeline="editar")
    recrutador = criar_recrutador(email="comum@teste.com", perfil="recrutador")
    admin = token_recrutador(criar_recrutador())

    assert client.put("/api/ia/tarefas/candidaturas.aderencia", json={"modo": "local"},
                      headers=token_recrutador(recrutador)).status_code == 403
    assert client.get("/api/ia/tarefas", headers=token_recrutador(recrutador)).status_code == 403
    assert client.put("/api/ia/tarefas/inexistente", json={"modo": "local"}, headers=admin).status_code == 404
    assert client.put("/api/ia/tarefas/candidaturas.aderencia", json={"modo": "qualquer"}, headers=admin).status_code == 400
    assert client.put("/api/ia/tarefas/candidaturas.aderencia", json={"modo": "secundario_local"},
                      headers=admin).status_code == 503


def test_sequencia_secundario_depois_local(monkeypatch):
    _com_secundario(monkeypatch)
    chamadas = []
    monkeypatch.setattr(gateway, "_gerar_texto_secundario",
                        lambda *a, **k: chamadas.append("secundario") or (_ for _ in ()).throw(RuntimeError("fora do ar")))
    monkeypatch.setattr(gateway, "gerar_texto_ollama", lambda *a, **k: chamadas.append("local") or "resposta local")

    resultado = gateway.gerar_texto_llm("prompt", modo="secundario_local", tarefa="teste.sequencia")

    assert chamadas == ["secundario", "local"]
    assert resultado.provedor_usado == "local" and resultado.fallback_utilizado is True
