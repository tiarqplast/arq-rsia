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


def test_cada_perfil_ve_so_os_tipos_que_recebe_e_quem_recebe_resolve(
    client, db_session, criar_recrutador, criar_perfil_acesso, token_recrutador
):
    db_session.add_all([
        Alerta(tipo="candidatura_recusada", titulo="Primeiro", mensagem="m"),
        Alerta(tipo="candidatura_recusada", titulo="Segundo", mensagem="m"),
        Alerta(tipo="backup_falha", titulo="Backup", mensagem="m"),
    ])
    db_session.commit()
    criar_perfil_acesso("so_ver", banco_talentos="visualizar")
    criar_perfil_acesso("sem_banco", banco_talentos="nenhum")
    so_ver = token_recrutador(criar_recrutador(email="ver@teste.com", perfil="so_ver", nome="Ana RH"))
    sem_banco = token_recrutador(criar_recrutador(email="sem@teste.com", perfil="sem_banco"))
    admin = token_recrutador(criar_recrutador(email="admin@teste.com"))

    # Padrão: processo seletivo para quem acessa a tela; rotinas só para o Admin.
    lista = client.get("/api/alertas", headers=so_ver).json()
    assert lista["recebe"] is True and [a["titulo"] for a in lista["alertas"]] == ["Segundo", "Primeiro"]
    assert client.get("/api/alertas", headers=sem_banco).json() == {"recebe": False, "pendentes": 0, "alertas": []}
    assert client.get("/api/alertas", headers=admin).json()["pendentes"] == 3

    backup_id = db_session.query(Alerta).filter_by(tipo="backup_falha").one().id
    assert client.post(f"/api/alertas/{backup_id}/resolver", headers=so_ver).status_code == 404
    resolvido = client.post(f"/api/alertas/{lista['alertas'][0]['id']}/resolver", headers=so_ver).json()

    assert (resolvido["status"], resolvido["resolvido_por"]) == ("resolvido", "Ana RH")
    assert client.get("/api/alertas", headers=so_ver).json()["pendentes"] == 1
    assert [a["titulo"] for a in client.get("/api/alertas?status=resolvido", headers=so_ver).json()["alertas"]] == ["Segundo"]
    assert db_session.query(AuditoriaEvento).filter_by(acao="resolveu alerta").count() == 1


def test_admin_configura_perfis_e_desativa_tipo(client, db_session, criar_recrutador, criar_perfil_acesso, token_recrutador):
    criar_perfil_acesso("recrutador", banco_talentos="editar")
    recrutador = token_recrutador(criar_recrutador(email="rec@teste.com", perfil="recrutador"))
    admin = token_recrutador(criar_recrutador(email="admin@teste.com", nome="Admin RH"))

    catalogo = client.get("/api/alertas/configuracao", headers=admin).json()
    tipos = {t["tipo"]: t for t in catalogo["tipos"]}
    assert tipos["candidatura_recusada"]["perfis"] == ["admin", "recrutador"]
    assert tipos["backup_falha"]["perfis"] == ["admin"]
    assert client.get("/api/alertas/configuracao", headers=recrutador).status_code == 403

    # Backup também para o recrutador; candidatura recusada desativada.
    assert client.put("/api/alertas/configuracao/backup_falha", headers=admin,
                      json={"ativo": True, "perfis": ["admin", "recrutador"]}).status_code == 200
    assert client.put("/api/alertas/configuracao/candidatura_recusada", headers=admin,
                      json={"ativo": False, "perfis": ["admin", "recrutador"]}).status_code == 200
    assert client.put("/api/alertas/configuracao/backup_falha", headers=admin,
                      json={"ativo": True, "perfis": ["inexistente"]}).status_code == 400
    assert client.put("/api/alertas/configuracao/backup_falha", headers=admin,
                      json={"ativo": True, "perfis": []}).status_code == 400

    from app import alertas
    assert alertas.criar_alerta(db_session, "candidatura_recusada", "t", "m") is None  # desativado
    alertas.criar_alerta(db_session, "backup_falha", "Backup", "m", chave="backup")
    db_session.commit()
    assert [a["tipo"] for a in client.get("/api/alertas", headers=recrutador).json()["alertas"]] == ["backup_falha"]
    assert db_session.query(AuditoriaEvento).filter_by(acao="configurou alerta").count() == 2


def test_alerta_com_chave_nao_repete_e_se_resolve_sozinho(db_session):
    from app import alertas

    alertas.criar_alerta(db_session, "sharepoint_falha", "Falhou", "primeira", chave="sharepoint")
    alertas.criar_alerta(db_session, "sharepoint_falha", "Falhou", "segunda", chave="sharepoint")
    db_session.commit()
    alerta = db_session.query(Alerta).one()
    assert alerta.mensagem == "segunda"

    assert alertas.resolver_automaticamente(db_session, "sharepoint_falha", "sharepoint", "cópia concluída") == 1
    assert alerta.resolvido_por == "Sistema (cópia concluída)"


def test_entrevista_sem_resultado_gera_alerta_e_resolve_ao_registrar(
    db_session, criar_vaga, criar_candidato, criar_candidatura
):
    from datetime import datetime, timedelta
    from app import alertas
    from app.models import Entrevista

    candidatura = criar_candidatura(criar_candidato(nome="Joao Teste"), criar_vaga(), status="entrevista")
    entrevista = Entrevista(candidatura_id=candidatura.id, data_hora=datetime.utcnow() - timedelta(days=2),
                            entrevistador="Carla", modalidade="presencial")
    db_session.add(entrevista)
    db_session.commit()

    alertas.verificar_pendencias(db_session, forcar=True)
    alerta = db_session.query(Alerta).one()
    assert alerta.tipo == "entrevista_sem_resultado" and "Joao Teste" in alerta.titulo

    entrevista.status = "realizada"
    db_session.commit()
    alertas.verificar_pendencias(db_session, forcar=True)
    assert alerta.status == "resolvido"


def test_rotinas_com_falha_alertam_os_admins(monkeypatch, db_session):
    from sqlalchemy.orm import sessionmaker
    import app.sharepoint_backup as sp

    monkeypatch.setattr(sp, "SessionLocal", sessionmaker(bind=db_session.bind, autoflush=False))
    monkeypatch.setattr(sp, "configurado", lambda: True)

    def negar():
        raise sp.graph.GraphError("Sem permissão no SharePoint", 403)

    monkeypatch.setattr(sp, "localizar_destino", negar)
    sp.sincronizar()

    db_session.expire_all()
    alerta = db_session.query(Alerta).one()
    assert alerta.tipo == "sharepoint_falha" and "Sem permissão" in alerta.dados
