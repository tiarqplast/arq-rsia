"""Alertas do sino do cabeçalho (app/alertas.py, app/routers/alertas.py)."""
from app.models import Alerta, AuditoriaEvento


def _cadastro(**extra):
    return {"nome": "Outra Pessoa", "email": "outra@teste.com", "cpf": "123.456.789-01",
            "telefone": "(15) 99999-0000", "consentimento_privacidade": "true", **extra}


def test_candidatura_recusada_gera_alerta_com_dados_de_contato(client, db_session, criar_candidato, criar_vaga):
    existente = criar_candidato(nome="Maria Original", email="maria@teste.com", cpf="12345678901")
    vaga = criar_vaga(codigo="VAG-2026-000007", titulo="Operador")

    assert client.post("/api/candidatos/cadastro", data=_cadastro(vaga_id=vaga.id)).status_code == 409

    alerta = db_session.query(Alerta).one()
    assert (alerta.tipo, alerta.status, alerta.candidato_id) == ("candidatura_recusada", "pendente", existente.id)
    assert "Maria Original" in alerta.mensagem
    assert "outra@teste.com" in alerta.dados and "VAG-2026-000007" in alerta.dados


def test_quem_ve_o_banco_lista_e_quem_edita_resolve(
    client, db_session, criar_recrutador, criar_perfil_acesso, token_recrutador
):
    db_session.add_all([Alerta(tipo="t", titulo="Primeiro", mensagem="m"), Alerta(tipo="t", titulo="Segundo", mensagem="m")])
    db_session.commit()
    criar_perfil_acesso("so_ver", banco_talentos="visualizar")
    criar_perfil_acesso("sem_banco", banco_talentos="nenhum")
    so_ver = token_recrutador(criar_recrutador(email="ver@teste.com", perfil="so_ver"))
    sem_banco = token_recrutador(criar_recrutador(email="sem@teste.com", perfil="sem_banco"))
    admin = token_recrutador(criar_recrutador(email="admin@teste.com", nome="Admin RH"))

    lista = client.get("/api/alertas", headers=so_ver).json()
    assert lista["pendentes"] == 2 and [a["titulo"] for a in lista["alertas"]] == ["Segundo", "Primeiro"]
    assert client.get("/api/alertas", headers=sem_banco).status_code == 403

    alerta_id = lista["alertas"][0]["id"]
    assert client.post(f"/api/alertas/{alerta_id}/resolver", headers=so_ver).status_code == 403
    resolvido = client.post(f"/api/alertas/{alerta_id}/resolver", headers=admin).json()

    assert (resolvido["status"], resolvido["resolvido_por"]) == ("resolvido", "Admin RH")
    assert client.get("/api/alertas", headers=admin).json()["pendentes"] == 1
    assert [a["titulo"] for a in client.get("/api/alertas?status=resolvido", headers=admin).json()["alertas"]] == ["Segundo"]
    assert db_session.query(AuditoriaEvento).filter_by(acao="resolveu alerta").count() == 1
