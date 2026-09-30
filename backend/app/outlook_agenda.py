"""Integração da Agenda de Entrevistas com o Outlook (Microsoft Graph).

O evento é criado na agenda do recrutador que agendou (organizador), com os
participantes internos como convidados — o próprio Exchange envia o convite,
as atualizações de horário e o cancelamento a cada um deles. O candidato nunca
é convidado.

A autenticação é de aplicação (client credentials), com o mesmo App
Registration usado pelo pipeline-ai para enviar e-mails; ele precisa da
permissão de aplicação Calendars.ReadWrite com consentimento de admin.

A sincronização nunca bloqueia o agendamento: as rotas gravam a entrevista,
marcam `outlook_status="pendente"` e agendam `sincronizar_entrevista` em
segundo plano, que grava o resultado ("sincronizado"/"erro"/"cancelado").
"""
import html
import json
import threading
import time
from datetime import datetime, timedelta

import httpx
from email_validator import EmailNotValidError, validate_email
from fastapi import HTTPException
from sqlalchemy.orm import Session

from . import config
from .auditoria import registrar_auditoria
from .database import SessionLocal
from .models import Candidato, Candidatura, ConfiguracaoSistema, Entrevista, Recrutador, Vaga

GRAPH_BASE = "https://graph.microsoft.com/v1.0"
# Nome Windows do fuso de Brasília — `Entrevista.data_hora` é gravada no
# horário local de Boituva, sem fuso (ver agora_horario_local()).
FUSO_GRAPH = "E. South America Standard Time"
CHAVE_PARTICIPANTES_PADRAO = "agenda.participantes_padrao"
# Situações em que ainda há (ou deveria haver) um evento no Outlook.
STATUS_COM_EVENTO = {"pendente", "sincronizado", "erro"}
MODALIDADE_ROTULO = {"presencial": "Presencial", "online": "Online (Microsoft Teams)", "telefone": "Telefone"}


class OutlookAgendaError(Exception):
    def __init__(self, mensagem: str, status: int | None = None, detalhe: str | None = None):
        super().__init__(mensagem)
        self.status = status
        self.detalhe = detalhe


def integracao_habilitada() -> bool:
    return bool(
        config.OUTLOOK_AGENDA_HABILITADA
        and config.GRAPH_TENANT_ID
        and config.GRAPH_CLIENT_ID
        and config.GRAPH_CLIENT_SECRET
    )


# ---------------------------------------------------------------------------
# Participantes
# ---------------------------------------------------------------------------

def normalizar_email_interno(valor: str) -> str:
    """Valida o e-mail e exige um dos domínios permitidos. Levanta ValueError."""
    try:
        email = validate_email((valor or "").strip(), check_deliverability=False).normalized.lower()
    except EmailNotValidError as erro:
        raise ValueError(f'E-mail inválido: "{valor}".') from erro
    dominio = email.rsplit("@", 1)[1]
    if config.OUTLOOK_DOMINIOS_PERMITIDOS and dominio not in config.OUTLOOK_DOMINIOS_PERMITIDOS:
        permitidos = ", ".join("@" + d for d in config.OUTLOOK_DOMINIOS_PERMITIDOS)
        raise ValueError(f'"{email}" não é um e-mail interno ({permitidos}).')
    return email


def normalizar_participantes(valores: list[str] | None, organizador: str | None = None) -> list[str]:
    """Valida, remove duplicados e o próprio organizador. Levanta HTTP 400."""
    resultado: list[str] = []
    for valor in valores or []:
        if not (valor or "").strip():
            continue
        try:
            email = normalizar_email_interno(valor)
        except ValueError as erro:
            raise HTTPException(status_code=400, detail=str(erro)) from erro
        if email != (organizador or "").lower() and email not in resultado:
            resultado.append(email)
    return resultado


def listar_participantes_padrao(db: Session) -> list[str]:
    registro = db.get(ConfiguracaoSistema, CHAVE_PARTICIPANTES_PADRAO)
    if not registro:
        return []
    try:
        valores = json.loads(registro.valor)
    except (TypeError, json.JSONDecodeError):
        return []
    return [v for v in valores if isinstance(v, str)] if isinstance(valores, list) else []


def salvar_participantes_padrao(db: Session, participantes: list[str], atualizado_por: str | None) -> None:
    valor = json.dumps(participantes, ensure_ascii=False)
    registro = db.get(ConfiguracaoSistema, CHAVE_PARTICIPANTES_PADRAO)
    if registro:
        registro.valor = valor
        registro.atualizado_por = atualizado_por
    else:
        db.add(ConfiguracaoSistema(chave=CHAVE_PARTICIPANTES_PADRAO, valor=valor, atualizado_por=atualizado_por))


def participantes_da_entrevista(entrevista: Entrevista) -> list[str]:
    try:
        valores = json.loads(entrevista.outlook_participantes or "[]")
    except (TypeError, json.JSONDecodeError):
        return []
    return [v for v in valores if isinstance(v, str)] if isinstance(valores, list) else []


def preparar_envio(
    db: Session,
    entrevista: Entrevista,
    recrutador: Recrutador,
    enviar: bool,
    participantes: list[str] | None,
) -> bool:
    """Marca a entrevista (ainda não sincronizada) para ir ao Outlook. Chamado
    antes do commit da rota; devolve True quando a sincronização em segundo
    plano deve ser agendada. `participantes=None` usa a lista padrão."""
    if not integracao_habilitada() or not enviar:
        entrevista.outlook_status = "nao_enviado"
        return False
    organizador = (recrutador.email or "").strip().lower()
    try:
        organizador = normalizar_email_interno(organizador)
    except ValueError:
        entrevista.outlook_status = "erro"
        entrevista.outlook_erro = (
            "O usuário que agendou não tem um e-mail corporativo com caixa no Outlook; "
            "a entrevista não pôde ser enviada para a agenda."
        )
        return False
    if participantes is None:
        participantes = listar_participantes_padrao(db)
    entrevista.outlook_organizador = organizador
    entrevista.outlook_participantes = json.dumps(normalizar_participantes(participantes, organizador))
    entrevista.outlook_status = "pendente"
    entrevista.outlook_erro = None
    return True


def atualizar_participantes(entrevista: Entrevista, participantes: list[str]) -> None:
    entrevista.outlook_participantes = json.dumps(
        normalizar_participantes(participantes, entrevista.outlook_organizador)
    )


def precisa_sincronizar(entrevista: Entrevista) -> bool:
    """Após reagendar/mudar status: só entrevistas que já foram (ou deveriam
    ter sido) enviadas ao Outlook precisam de sincronização."""
    return (
        integracao_habilitada()
        and bool(entrevista.outlook_organizador)
        and (entrevista.outlook_status in STATUS_COM_EVENTO or bool(entrevista.outlook_event_id))
    )


# ---------------------------------------------------------------------------
# Microsoft Graph
# ---------------------------------------------------------------------------

_token_lock = threading.Lock()
_token_cache: dict = {"valor": None, "expira_em": 0.0}


def _cliente_http() -> httpx.Client:
    return httpx.Client(timeout=30)


def _obter_token() -> str:
    with _token_lock:
        if _token_cache["valor"] and time.monotonic() < _token_cache["expira_em"]:
            return _token_cache["valor"]
        with _cliente_http() as cliente:
            try:
                resposta = cliente.post(
                    f"https://login.microsoftonline.com/{config.GRAPH_TENANT_ID}/oauth2/v2.0/token",
                    data={
                        "client_id": config.GRAPH_CLIENT_ID,
                        "client_secret": config.GRAPH_CLIENT_SECRET,
                        "scope": "https://graph.microsoft.com/.default",
                        "grant_type": "client_credentials",
                    },
                )
            except httpx.HTTPError as erro:
                raise OutlookAgendaError(f"Falha ao conectar ao Microsoft Graph: {erro}") from erro
        if resposta.status_code != 200:
            raise OutlookAgendaError(
                f"Falha ao autenticar no Microsoft Graph (HTTP {resposta.status_code}). Verifique as credenciais GRAPH_*.",
                resposta.status_code, resposta.text[:500],
            )
        corpo = resposta.json()
        token = corpo.get("access_token")
        if not token:
            raise OutlookAgendaError("Microsoft Graph não retornou access_token.")
        # Renova um minuto antes do vencimento informado.
        _token_cache["valor"] = token
        _token_cache["expira_em"] = time.monotonic() + max(int(corpo.get("expires_in", 3600)) - 60, 60)
        return token


def _mensagem_erro_graph(status: int, corpo: str) -> str:
    try:
        erro = json.loads(corpo).get("error", {})
        codigo, mensagem = erro.get("code", ""), erro.get("message", "")
    except (ValueError, AttributeError):
        codigo, mensagem = "", corpo[:200]
    if status in {401, 403}:
        return (
            "Sem permissão para acessar a agenda no Microsoft Graph — verifique se o aplicativo tem "
            f"Calendars.ReadWrite (aplicação) com consentimento de admin e acesso à caixa do organizador. ({codigo})"
        )
    if status == 404 and codigo in {"ErrorInvalidUser", "MailboxNotEnabledForRESTAPI", "ResourceNotFound"}:
        return f"A caixa de e-mail do organizador não foi encontrada no Outlook. ({codigo})"
    return f"Microsoft Graph retornou erro {status}: {codigo} {mensagem}".strip()


def _requisicao(metodo: str, caminho: str, corpo: dict | None = None) -> dict | None:
    token = _obter_token()
    with _cliente_http() as cliente:
        try:
            resposta = cliente.request(
                metodo, f"{GRAPH_BASE}{caminho}", json=corpo,
                headers={"Authorization": f"Bearer {token}"},
            )
        except httpx.HTTPError as erro:
            raise OutlookAgendaError(f"Falha ao conectar ao Microsoft Graph: {erro}") from erro
    if resposta.status_code >= 400:
        raise OutlookAgendaError(
            _mensagem_erro_graph(resposta.status_code, resposta.text),
            resposta.status_code, resposta.text[:500],
        )
    if resposta.status_code == 204 or not resposta.content:
        return None
    return resposta.json()


def graph_criar_evento(organizador: str, evento: dict) -> dict:
    return _requisicao("POST", f"/users/{organizador}/events", evento) or {}


def graph_atualizar_evento(organizador: str, event_id: str, evento: dict) -> dict:
    return _requisicao("PATCH", f"/users/{organizador}/events/{event_id}", evento) or {}


def graph_cancelar_evento(organizador: str, event_id: str, comentario: str, com_convidados: bool) -> None:
    """Com convidados, `cancel` avisa cada um; sem eles (compromisso só na
    agenda do organizador) o Graph não aceita cancel e o evento é excluído."""
    if com_convidados:
        _requisicao("POST", f"/users/{organizador}/events/{event_id}/cancel", {"comment": comentario})
    else:
        _requisicao("DELETE", f"/users/{organizador}/events/{event_id}")


# ---------------------------------------------------------------------------
# Montagem e sincronização do evento
# ---------------------------------------------------------------------------

def _convidados_efetivos(participantes: list[str]) -> list[str]:
    if config.OUTLOOK_REDIRECIONAR_CONVITES_PARA and participantes:
        return [config.OUTLOOK_REDIRECIONAR_CONVITES_PARA]
    return participantes


def montar_evento(entrevista: Entrevista, candidato: Candidato, vaga: Vaga, participantes: list[str]) -> dict:
    """Corpo do evento no formato do Graph. Só leva o necessário para a
    reunião — nada de CPF, telefone ou e-mail do candidato."""
    inicio = entrevista.data_hora
    fim = inicio + timedelta(minutes=config.OUTLOOK_DURACAO_PADRAO_MIN)
    online = entrevista.modalidade == "online"
    local = (entrevista.local_ou_link or "").strip()
    # O link do Teams gerado aqui volta para local_ou_link; não repeti-lo como
    # "local" evita um texto enorme no campo Local do Outlook.
    if online and (not local or local == entrevista.outlook_link_teams):
        local_exibido = "Microsoft Teams"
    elif entrevista.modalidade == "telefone":
        local_exibido = f"Telefone: {local}" if local else "Telefone"
    else:
        local_exibido = local

    linhas = [
        ("Candidato", candidato.nome),
        ("Vaga", vaga.titulo),
        ("Entrevistador", entrevista.entrevistador),
        ("Modalidade", MODALIDADE_ROTULO.get(entrevista.modalidade, entrevista.modalidade)),
    ]
    if local and local_exibido != "Microsoft Teams":
        linhas.append(("Local / link", local))
    corpo_html = "<p><strong>Entrevista — processo seletivo Arqplast</strong></p><table>" + "".join(
        f"<tr><td style='padding-right:12px'><strong>{html.escape(r)}</strong></td><td>{html.escape(v or '')}</td></tr>"
        for r, v in linhas
    ) + "</table>"
    if config.PAINEL_URL:
        corpo_html += f"<p>Detalhes e histórico do candidato: <a href='{html.escape(config.PAINEL_URL)}'>painel de recrutamento</a>.</p>"
    if config.OUTLOOK_REDIRECIONAR_CONVITES_PARA and participantes:
        corpo_html += "<p><em>Ambiente de testes — convidados originais: " + html.escape(", ".join(participantes)) + "</em></p>"

    evento = {
        "subject": f"Entrevista — {candidato.nome} · {vaga.titulo}",
        "body": {"contentType": "HTML", "content": corpo_html},
        "start": {"dateTime": inicio.strftime("%Y-%m-%dT%H:%M:%S"), "timeZone": FUSO_GRAPH},
        "end": {"dateTime": fim.strftime("%Y-%m-%dT%H:%M:%S"), "timeZone": FUSO_GRAPH},
        "location": {"displayName": local_exibido},
        "attendees": [
            {"emailAddress": {"address": email}, "type": "required"}
            for email in _convidados_efetivos(participantes)
        ],
        "allowNewTimeProposals": False,
        "isReminderOn": True,
        "reminderMinutesBeforeStart": 15,
    }
    if online:
        evento["isOnlineMeeting"] = True
        evento["onlineMeetingProvider"] = "teamsForBusiness"
    return evento


def _aplicar_link_teams(entrevista: Entrevista, resposta: dict) -> None:
    link = ((resposta or {}).get("onlineMeeting") or {}).get("joinUrl")
    if not link:
        return
    local = (entrevista.local_ou_link or "").strip()
    # Só substitui o link se o recrutador não informou outro (ou se era o
    # link do Teams gerado antes).
    if not local or local == entrevista.outlook_link_teams:
        entrevista.local_ou_link = link
    entrevista.outlook_link_teams = link


def _evento_deve_existir(entrevista: Entrevista, candidatura: Candidatura) -> bool:
    if entrevista.status == "realizada":
        return True
    return entrevista.status == "agendada" and candidatura.status == "entrevista"


def sincronizar_entrevista(entrevista_id: int, responsavel: str | None = None) -> None:
    """Leva o estado atual da entrevista para o Outlook: cria, atualiza ou
    cancela o evento. Roda em segundo plano, com sessão própria."""
    sessao = SessionLocal()
    try:
        entrevista = sessao.get(Entrevista, entrevista_id)
        if not entrevista or not entrevista.outlook_organizador:
            return
        candidatura = sessao.get(Candidatura, entrevista.candidatura_id)
        candidato = sessao.get(Candidato, candidatura.candidato_id)
        vaga = sessao.get(Vaga, candidatura.vaga_id)
        participantes = participantes_da_entrevista(entrevista)
        organizador = entrevista.outlook_organizador
        acao = None
        try:
            if not _evento_deve_existir(entrevista, candidatura):
                if entrevista.outlook_event_id and entrevista.outlook_status != "cancelado":
                    graph_cancelar_evento(
                        organizador, entrevista.outlook_event_id,
                        "Entrevista cancelada no sistema de recrutamento.",
                        bool(_convidados_efetivos(participantes)),
                    )
                    acao = "cancelou entrevista no Outlook"
                entrevista.outlook_status = "cancelado"
            elif entrevista.status == "realizada":
                # Nada muda no Outlook: o evento fica como registro.
                return
            else:
                corpo = montar_evento(entrevista, candidato, vaga, participantes)
                resposta = None
                if entrevista.outlook_event_id:
                    try:
                        resposta = graph_atualizar_evento(organizador, entrevista.outlook_event_id, corpo)
                        acao = "atualizou entrevista no Outlook"
                    except OutlookAgendaError as erro:
                        if erro.status != 404:
                            raise
                        # Excluído à mão no Outlook: cria de novo.
                        entrevista.outlook_event_id = None
                if not entrevista.outlook_event_id:
                    corpo["transactionId"] = f"arq-rsia-{_ambiente()}-entrevista-{entrevista.id}-{int(time.time())}"
                    resposta = graph_criar_evento(organizador, corpo)
                    entrevista.outlook_event_id = resposta.get("id")
                    acao = "enviou entrevista ao Outlook"
                _aplicar_link_teams(entrevista, resposta)
                entrevista.outlook_status = "sincronizado"
            entrevista.outlook_erro = None
            entrevista.outlook_sincronizado_em = datetime.utcnow()
            if acao:
                registrar_auditoria(
                    sessao, acao, "entrevista", entrevista.id,
                    f"Agenda de {organizador}; convidados: {', '.join(participantes) or 'nenhum'}.",
                    responsavel,
                )
        except OutlookAgendaError as erro:
            entrevista.outlook_status = "erro"
            entrevista.outlook_erro = str(erro)
            registrar_auditoria(
                sessao, "falha ao sincronizar com o Outlook", "entrevista", entrevista.id, str(erro), responsavel,
            )
            if erro.detalhe:
                print(f"[outlook-agenda] entrevista {entrevista.id}: {erro} — {erro.detalhe}")
        sessao.commit()
    except Exception as erro:  # nunca derrubar a tarefa em segundo plano
        sessao.rollback()
        print(f"[outlook-agenda] entrevista {entrevista_id}: falha inesperada ({erro})")
    finally:
        sessao.close()


def cancelar_evento_removido(organizador: str, event_id: str, com_convidados: bool) -> None:
    """Cancela o evento de uma entrevista que foi apagada do banco (ex.: a
    entrevista perdida é descartada quando o candidato é reagendado) e cujo
    cancelamento anterior no Outlook não havia sido concluído."""
    try:
        graph_cancelar_evento(organizador, event_id, "Entrevista cancelada no sistema de recrutamento.", com_convidados)
    except OutlookAgendaError as erro:
        print(f"[outlook-agenda] evento {event_id}: não foi possível cancelar ({erro})")


def _ambiente() -> str:
    return config.DATABASE_URL.rsplit("/", 1)[-1][:40] or "arq-rsia"
