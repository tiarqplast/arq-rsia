"""Integração da Agenda de Entrevistas com o Outlook: criação do evento na
agenda do recrutador com os participantes, lista padrão, reagendamento,
cancelamento, Teams, falha do Graph sem bloquear o agendamento, repetição e
redirecionamento de convites no desenvolvimento. O Graph nunca é chamado de
verdade — as funções graph_* são substituídas por fakes."""
import json

import httpx
import pytest
from sqlalchemy.orm import sessionmaker

from app import config, graph, outlook_agenda
from app.models import AuditoriaEvento, ConfiguracaoSistema, Entrevista


@pytest.fixture()
def graph_fake(monkeypatch, db_session):
    monkeypatch.setattr(config, "OUTLOOK_AGENDA_HABILITADA", True)
    monkeypatch.setattr(config, "GRAPH_TENANT_ID", "tenant")
    monkeypatch.setattr(config, "GRAPH_CLIENT_ID", "cliente")
    monkeypatch.setattr(config, "GRAPH_CLIENT_SECRET", "segredo")
    monkeypatch.setattr(config, "OUTLOOK_DOMINIOS_PERMITIDOS", ["arqplast.com.br"])
    monkeypatch.setattr(config, "OUTLOOK_REDIRECIONAR_CONVITES_PARA", "")
    monkeypatch.setattr(outlook_agenda, "SessionLocal", sessionmaker(bind=db_session.bind, autoflush=False, autocommit=False))

    estado = {"chamadas": [], "falhar": None, "contador": 0}

    def _talvez_falhar():
        if estado["falhar"]:
            raise estado["falhar"]

    def criar(organizador, evento):
        _talvez_falhar()
        estado["contador"] += 1
        estado["chamadas"].append(("criar", organizador, evento))
        resposta = {"id": f"evento-{estado['contador']}"}
        if evento.get("isOnlineMeeting"):
            resposta["onlineMeeting"] = {"joinUrl": "https://teams.microsoft.com/l/meetup-join/abc"}
        return resposta

    def atualizar(organizador, event_id, evento):
        _talvez_falhar()
        estado["chamadas"].append(("atualizar", organizador, event_id, evento))
        return {"id": event_id}

    def cancelar(organizador, event_id, comentario, com_convidados):
        _talvez_falhar()
        estado["chamadas"].append(("cancelar", organizador, event_id, com_convidados))

    monkeypatch.setattr(outlook_agenda, "graph_criar_evento", criar)
    monkeypatch.setattr(outlook_agenda, "graph_atualizar_evento", atualizar)
    monkeypatch.setattr(outlook_agenda, "graph_cancelar_evento", cancelar)
    return estado


@pytest.fixture()
def admin_headers(criar_recrutador, token_recrutador):
    return token_recrutador(criar_recrutador(email="rh@arqplast.com.br"))


def _mover_para_entrevista(client, headers, candidatura_id, data_hora, **extra):
    payload = {
        "status": "entrevista",
        "entrevista_data_hora": data_hora,
        "entrevista_entrevistador": "Maria Recrutadora",
        "entrevista_modalidade": "presencial",
        "entrevista_local_ou_link": "Sala de reuniões ARQ1",
    }
    payload.update(extra)
    resposta = client.put(f"/api/candidaturas/{candidatura_id}", json=payload, headers=headers)
    assert resposta.status_code == 200, resposta.text
    return client.get("/api/entrevistas", headers=headers).json()[-1]


def _candidatura(criar_candidatura, criar_candidato, criar_vaga, status="analisados"):
    return criar_candidatura(criar_candidato(nome="Ana Candidata"), criar_vaga(titulo="Operador de Extrusora"), status=status)


def test_admin_altera_situacao_da_integracao_no_painel(client, graph_fake, admin_headers, db_session):
    resposta = client.put(
        "/api/sistema/agenda-outlook/habilitada", json={"habilitada": False}, headers=admin_headers,
    )

    assert resposta.status_code == 200
    assert resposta.json()["habilitada"] is False
    assert resposta.json()["disponivel"] is True
    assert db_session.get(ConfiguracaoSistema, outlook_agenda.CHAVE_INTEGRACAO_HABILITADA).valor == "false"
    assert db_session.query(AuditoriaEvento).filter_by(acao="alterou integração com Outlook").one()

    resposta = client.put(
        "/api/sistema/agenda-outlook/habilitada", json={"habilitada": True}, headers=admin_headers,
    )
    assert resposta.status_code == 200
    assert resposta.json()["habilitada"] is True


def test_agendamento_cria_evento_na_agenda_do_recrutador_com_lista_padrao(
    client, graph_fake, admin_headers, criar_candidatura, criar_candidato, criar_vaga, data_futura_iso,
):
    resposta = client.put(
        "/api/sistema/agenda-outlook/participantes-padrao",
        json={"participantes": ["Diretoria@arqplast.com.br", "diretor.industrial@arqplast.com.br"]},
        headers=admin_headers,
    )
    assert resposta.status_code == 200
    assert resposta.json()["participantes_padrao"] == ["diretoria@arqplast.com.br", "diretor.industrial@arqplast.com.br"]
    candidatura = _candidatura(criar_candidatura, criar_candidato, criar_vaga)

    entrevista = _mover_para_entrevista(client, admin_headers, candidatura.id, data_futura_iso())

    acao, organizador, evento = graph_fake["chamadas"][0]
    assert (acao, organizador) == ("criar", "rh@arqplast.com.br")
    assert [a["emailAddress"]["address"] for a in evento["attendees"]] == [
        "diretoria@arqplast.com.br", "diretor.industrial@arqplast.com.br",
    ]
    assert evento["subject"] == "Entrevista — Ana Candidata · Operador de Extrusora"
    assert evento["start"]["timeZone"] == outlook_agenda.FUSO_GRAPH
    assert evento["location"]["displayName"] == "Sala de reuniões ARQ1"
    assert "isOnlineMeeting" not in evento
    assert entrevista["outlook_status"] == "sincronizado"
    assert entrevista["outlook_organizador"] == "rh@arqplast.com.br"


def test_participantes_informados_substituem_a_lista_padrao_e_externos_sao_recusados(
    client, graph_fake, admin_headers, criar_candidatura, criar_candidato, criar_vaga, data_futura_iso,
):
    candidatura = _candidatura(criar_candidatura, criar_candidato, criar_vaga)
    externo = client.put(
        f"/api/candidaturas/{candidatura.id}",
        json={
            "status": "entrevista", "entrevista_data_hora": data_futura_iso(),
            "entrevista_entrevistador": "Maria", "entrevista_modalidade": "presencial",
            "entrevista_participantes": ["candidato@gmail.com"],
        },
        headers=admin_headers,
    )
    assert externo.status_code == 400
    assert graph_fake["chamadas"] == []

    entrevista = _mover_para_entrevista(
        client, admin_headers, candidatura.id, data_futura_iso(),
        entrevista_participantes=["gerente@arqplast.com.br", "rh@arqplast.com.br"],
    )
    evento = graph_fake["chamadas"][0][2]
    # O organizador não é convidado de si mesmo.
    assert [a["emailAddress"]["address"] for a in evento["attendees"]] == ["gerente@arqplast.com.br"]
    assert entrevista["outlook_participantes"] == ["gerente@arqplast.com.br"]


def test_sem_enviar_outlook_ou_com_integracao_desligada_nada_e_chamado(
    client, graph_fake, admin_headers, criar_candidatura, criar_candidato, criar_vaga, data_futura_iso, monkeypatch,
):
    candidatura = _candidatura(criar_candidatura, criar_candidato, criar_vaga)
    entrevista = _mover_para_entrevista(
        client, admin_headers, candidatura.id, data_futura_iso(), entrevista_enviar_outlook=False,
    )
    assert entrevista["outlook_status"] == "nao_enviado"

    monkeypatch.setattr(config, "OUTLOOK_AGENDA_HABILITADA", False)
    resposta = client.post(
        "/api/entrevistas",
        json={"candidatura_id": candidatura.id, "data_hora": data_futura_iso(8), "entrevistador": "João", "modalidade": "telefone"},
        headers=admin_headers,
    )
    assert resposta.json()["outlook_status"] == "nao_enviado"
    assert graph_fake["chamadas"] == []


def test_online_gera_reuniao_teams_e_grava_o_link(
    client, graph_fake, admin_headers, criar_candidatura, criar_candidato, criar_vaga, data_futura_iso,
):
    candidatura = _candidatura(criar_candidatura, criar_candidato, criar_vaga)
    entrevista = _mover_para_entrevista(
        client, admin_headers, candidatura.id, data_futura_iso(),
        entrevista_modalidade="online", entrevista_local_ou_link="",
    )
    evento = graph_fake["chamadas"][0][2]
    assert evento["isOnlineMeeting"] is True
    assert evento["onlineMeetingProvider"] == "teamsForBusiness"
    assert evento["location"]["displayName"] == "Microsoft Teams"
    assert entrevista["local_ou_link"] == "https://teams.microsoft.com/l/meetup-join/abc"
    assert entrevista["outlook_link_teams"] == entrevista["local_ou_link"]


def test_reagendar_atualiza_e_cancelar_cancela_o_evento(
    client, graph_fake, admin_headers, criar_candidatura, criar_candidato, criar_vaga, data_futura_iso,
):
    candidatura = _candidatura(criar_candidatura, criar_candidato, criar_vaga)
    entrevista = _mover_para_entrevista(
        client, admin_headers, candidatura.id, data_futura_iso(),
        entrevista_participantes=["diretoria@arqplast.com.br"],
    )

    nova_data = data_futura_iso(9)
    resposta = client.put(
        f"/api/entrevistas/{entrevista['id']}",
        json={"data_hora": nova_data, "participantes": ["diretoria@arqplast.com.br", "gerente@arqplast.com.br"]},
        headers=admin_headers,
    )
    assert resposta.status_code == 200
    acao, organizador, event_id, evento = graph_fake["chamadas"][1]
    assert (acao, organizador, event_id) == ("atualizar", "rh@arqplast.com.br", "evento-1")
    assert evento["start"]["dateTime"] == nova_data
    assert len(evento["attendees"]) == 2

    resposta = client.put(f"/api/entrevistas/{entrevista['id']}/status", json={"status": "cancelada"}, headers=admin_headers)
    assert resposta.status_code == 200
    assert graph_fake["chamadas"][2] == ("cancelar", "rh@arqplast.com.br", "evento-1", True)
    atual = client.get("/api/entrevistas", headers=admin_headers).json()[0]
    assert atual["outlook_status"] == "cancelado"


def test_realizada_mantem_o_evento_e_reprovar_no_pipeline_cancela(
    client, graph_fake, admin_headers, criar_candidatura, criar_candidato, criar_vaga, data_futura_iso,
):
    candidatura = _candidatura(criar_candidatura, criar_candidato, criar_vaga)
    entrevista = _mover_para_entrevista(client, admin_headers, candidatura.id, data_futura_iso())
    client.put(f"/api/entrevistas/{entrevista['id']}/status", json={"status": "realizada"}, headers=admin_headers)
    assert [c[0] for c in graph_fake["chamadas"]] == ["criar"]

    segunda = client.post(
        "/api/entrevistas",
        json={"candidatura_id": candidatura.id, "data_hora": data_futura_iso(10), "entrevistador": "Diretor", "modalidade": "presencial"},
        headers=admin_headers,
    ).json()
    resposta = client.put(
        f"/api/candidaturas/{candidatura.id}",
        json={"status": "reprovado", "tipo_reprovacao": "Reprovação pela Diretoria", "motivo_reprovacao": "Perfil não aderente."},
        headers=admin_headers,
    )
    assert resposta.status_code == 200
    assert graph_fake["chamadas"][-1][:3] == ("cancelar", "rh@arqplast.com.br", "evento-2")
    por_id = {e["id"]: e for e in client.get("/api/entrevistas", headers=admin_headers).json()}
    assert por_id[entrevista["id"]]["outlook_status"] == "sincronizado"
    assert por_id[segunda["id"]]["outlook_status"] == "cancelado"


def test_falha_do_graph_nao_impede_o_agendamento_e_pode_ser_repetida(
    client, graph_fake, admin_headers, criar_candidatura, criar_candidato, criar_vaga, data_futura_iso,
):
    graph_fake["falhar"] = outlook_agenda.OutlookAgendaError("Sem permissão para acessar a agenda.", 403)
    candidatura = _candidatura(criar_candidatura, criar_candidato, criar_vaga)
    entrevista = _mover_para_entrevista(client, admin_headers, candidatura.id, data_futura_iso())
    assert entrevista["outlook_status"] == "erro"
    assert "Sem permissão" in entrevista["outlook_erro"]
    alertas = client.get("/api/alertas", headers=admin_headers).json()
    assert [a["tipo"] for a in alertas["alertas"]] == ["outlook_falha"]

    graph_fake["falhar"] = None
    resposta = client.post(f"/api/entrevistas/{entrevista['id']}/outlook/sincronizar", headers=admin_headers)
    assert resposta.status_code == 200
    atual = client.get("/api/entrevistas", headers=admin_headers).json()[0]
    assert atual["outlook_status"] == "sincronizado"
    assert atual["outlook_erro"] is None
    # Sincronizou: o alerta se resolve sozinho.
    assert client.get("/api/alertas", headers=admin_headers).json()["pendentes"] == 0


def test_evento_excluido_no_outlook_e_recriado_ao_reagendar(
    client, graph_fake, admin_headers, criar_candidatura, criar_candidato, criar_vaga, data_futura_iso, monkeypatch,
):
    candidatura = _candidatura(criar_candidatura, criar_candidato, criar_vaga)
    entrevista = _mover_para_entrevista(client, admin_headers, candidatura.id, data_futura_iso())

    def _nao_encontrado(*args):
        raise outlook_agenda.OutlookAgendaError("não encontrado", 404)

    monkeypatch.setattr(outlook_agenda, "graph_atualizar_evento", _nao_encontrado)
    client.put(f"/api/entrevistas/{entrevista['id']}", json={"data_hora": data_futura_iso(9)}, headers=admin_headers)
    assert [c[0] for c in graph_fake["chamadas"]] == ["criar", "criar"]
    assert client.get("/api/entrevistas", headers=admin_headers).json()[0]["outlook_status"] == "sincronizado"


def test_recrutador_sem_email_corporativo_fica_com_erro_sem_chamar_o_graph(
    client, graph_fake, criar_recrutador, token_recrutador, criar_candidatura, criar_candidato, criar_vaga, data_futura_iso,
):
    headers = token_recrutador(criar_recrutador(email="local@teste.com"))
    candidatura = _candidatura(criar_candidatura, criar_candidato, criar_vaga)
    entrevista = _mover_para_entrevista(client, headers, candidatura.id, data_futura_iso())
    assert entrevista["outlook_status"] == "erro"
    assert "e-mail corporativo" in entrevista["outlook_erro"]
    assert graph_fake["chamadas"] == []


def test_redirecionamento_do_desenvolvimento_troca_os_convidados(
    client, graph_fake, admin_headers, criar_candidatura, criar_candidato, criar_vaga, data_futura_iso, monkeypatch,
):
    monkeypatch.setattr(config, "OUTLOOK_REDIRECIONAR_CONVITES_PARA", "ti@arqplast.com.br")
    candidatura = _candidatura(criar_candidatura, criar_candidato, criar_vaga)
    entrevista = _mover_para_entrevista(
        client, admin_headers, candidatura.id, data_futura_iso(), entrevista_participantes=["diretoria@arqplast.com.br"],
    )
    evento = graph_fake["chamadas"][0][2]
    assert [a["emailAddress"]["address"] for a in evento["attendees"]] == ["ti@arqplast.com.br"]
    assert "diretoria@arqplast.com.br" in evento["body"]["content"]
    # A lista real continua registrada na entrevista.
    assert entrevista["outlook_participantes"] == ["diretoria@arqplast.com.br"]


def test_participantes_padrao_exige_admin_para_alterar(
    client, graph_fake, criar_recrutador, token_recrutador, criar_perfil_acesso,
):
    criar_perfil_acesso("recrutador_teste", agenda_entrevistas="editar")
    headers = token_recrutador(criar_recrutador(email="rec@arqplast.com.br", perfil="recrutador_teste"))

    assert client.get("/api/sistema/agenda-outlook", headers=headers).status_code == 200
    resposta = client.put(
        "/api/sistema/agenda-outlook/participantes-padrao",
        json={"participantes": ["diretoria@arqplast.com.br"]},
        headers=headers,
    )
    assert resposta.status_code == 403


def test_graph_mapeia_permissao_negada_e_reaproveita_o_token(monkeypatch):
    monkeypatch.setattr(config, "GRAPH_TENANT_ID", "tenant")
    monkeypatch.setattr(config, "GRAPH_CLIENT_ID", "cliente")
    monkeypatch.setattr(config, "GRAPH_CLIENT_SECRET", "segredo")
    monkeypatch.setattr(graph, "_token_cache", {"valor": None, "expira_em": 0.0})
    pedidos = []

    def handler(request: httpx.Request):
        pedidos.append(request.url.host)
        if request.url.host == "login.microsoftonline.com":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        assert request.headers["Authorization"] == "Bearer tok"
        return httpx.Response(403, json={"error": {"code": "ErrorAccessDenied", "message": "Access is denied."}})

    monkeypatch.setattr(graph, "_cliente_http", lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    for _ in range(2):
        with pytest.raises(outlook_agenda.OutlookAgendaError) as erro:
            outlook_agenda.graph_criar_evento("rh@arqplast.com.br", {"subject": "x"})
        assert erro.value.status == 403
        assert "Calendars.ReadWrite" in str(erro.value)
    assert pedidos.count("login.microsoftonline.com") == 1


def test_reagendar_apos_falta_cancela_evento_nao_cancelado_da_entrevista_descartada(
    client, graph_fake, admin_headers, criar_candidatura, criar_candidato, criar_vaga, data_futura_iso, db_session,
):
    candidatura = _candidatura(criar_candidatura, criar_candidato, criar_vaga)
    entrevista = _mover_para_entrevista(client, admin_headers, candidatura.id, data_futura_iso())
    graph_fake["falhar"] = outlook_agenda.OutlookAgendaError("indisponível", 503)
    client.put(f"/api/entrevistas/{entrevista['id']}/status", json={"status": "nao_compareceu"}, headers=admin_headers)
    graph_fake["falhar"] = None
    db_session.expire_all()
    assert db_session.get(Entrevista, entrevista["id"]).outlook_status == "erro"

    _mover_para_entrevista(client, admin_headers, candidatura.id, data_futura_iso(9))
    assert ("cancelar", "rh@arqplast.com.br", "evento-1", False) in graph_fake["chamadas"]
    assert json.loads(db_session.query(Entrevista).one().outlook_participantes) == []
