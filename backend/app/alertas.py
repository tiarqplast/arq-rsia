"""Alertas exibidos no sino do cabeçalho do painel.

Cada tipo do catálogo `TIPOS` pode ser ativado/desativado e ter a lista de
perfis de acesso que o recebem em Configurações › Alertas (somente admin).
Sem configuração salva, os alertas do processo seletivo vão para os perfis
com acesso à tela relacionada e os das rotinas do sistema, só para o Admin.

Quem recebe um tipo vê os alertas pendentes e pode marcá-los como
resolvidos (rotas em app/routers/alertas.py). Alertas com `chave` não se
repetem enquanto houver um pendente igual e são resolvidos sozinhos
(`resolver_automaticamente`) quando o problema deixa de existir.
"""
import json
import time
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy.orm import Session

from .models import Alerta, Candidato, Candidatura, ConfiguracaoSistema, Entrevista, PerfilAcesso, Vaga

TIPO_CANDIDATURA_RECUSADA = "candidatura_recusada"
TIPO_EMAIL_CURRICULO_ERRO = "email_curriculo_erro"
TIPO_ENTREVISTA_SEM_RESULTADO = "entrevista_sem_resultado"
TIPO_OUTLOOK_FALHA = "outlook_falha"
TIPO_ADERENCIA_FALHA = "aderencia_falha"
TIPO_BACKUP_FALHA = "backup_falha"
TIPO_SHAREPOINT_FALHA = "sharepoint_falha"
TIPO_CAIXA_EMAIL_FALHA = "caixa_email_falha"

GRUPO_PROCESSO = "Processo seletivo"
GRUPO_ROTINAS = "Rotinas do sistema"

# "tela": permissão que define quem recebe por padrão; None = só Admin.
TIPOS = {
    TIPO_CANDIDATURA_RECUSADA: {
        "nome": "Candidatura recusada pelo site", "grupo": GRUPO_PROCESSO, "tela": "banco_talentos",
        "descricao": "O e-mail e o CPF informados no site não conferem com o cadastro existente; nada foi alterado.",
    },
    TIPO_EMAIL_CURRICULO_ERRO: {
        "nome": "Currículo por e-mail não importado", "grupo": GRUPO_PROCESSO, "tela": "banco_talentos",
        "descricao": "Um e-mail da caixa de currículos foi para a pasta \"Com erro\" e precisa de importação manual.",
    },
    TIPO_ENTREVISTA_SEM_RESULTADO: {
        "nome": "Entrevista sem resultado", "grupo": GRUPO_PROCESSO, "tela": "agenda_entrevistas",
        "descricao": "A entrevista continua \"agendada\" um dia depois do horário; o candidato fica parado na etapa.",
    },
    TIPO_OUTLOOK_FALHA: {
        "nome": "Falha ao sincronizar entrevista com o Outlook", "grupo": GRUPO_PROCESSO, "tela": "agenda_entrevistas",
        "descricao": "O convite, a alteração ou o cancelamento da entrevista não chegou ao Outlook.",
    },
    TIPO_ADERENCIA_FALHA: {
        "nome": "Análise de aderência com falha", "grupo": GRUPO_PROCESSO, "tela": "pipeline",
        "descricao": "A IAAP não concluiu a análise de aderência pedida no Pipeline.",
    },
    TIPO_BACKUP_FALHA: {
        "nome": "Backup diário com falha", "grupo": GRUPO_ROTINAS, "tela": None,
        "descricao": "O backup do banco de dados falhou ou não foi gerado no horário agendado.",
    },
    TIPO_SHAREPOINT_FALHA: {
        "nome": "Cópia para o SharePoint com falha", "grupo": GRUPO_ROTINAS, "tela": None,
        "descricao": "A cópia dos backups e dos currículos para o SharePoint não foi concluída.",
    },
    TIPO_CAIXA_EMAIL_FALHA: {
        "nome": "Leitura da caixa de currículos com falha", "grupo": GRUPO_ROTINAS, "tela": None,
        "descricao": "A leitura da caixa de e-mail de currículos falhou (pasta, permissão ou credencial do Microsoft 365).",
    },
}

CHAVE_CONFIGURACAO = "alertas.configuracao"
BACKUP_TOLERANCIA_HORAS = 2
ENTREVISTA_SEM_RESULTADO_HORAS = 24


# ---- Configuração (Configurações › Alertas) ----

def _perfis_padrao(db: Session, tela: Optional[str]) -> list[str]:
    perfis = ["admin"]
    if tela:
        for perfil in db.query(PerfilAcesso).order_by(PerfilAcesso.nome).all():
            try:
                nivel = json.loads(perfil.permissoes or "{}").get(tela, "nenhum")
            except ValueError:
                nivel = "nenhum"
            if perfil.codigo != "admin" and nivel in {"visualizar", "editar"}:
                perfis.append(perfil.codigo)
    return perfis


def configuracao(db: Session) -> dict:
    """{tipo: {"ativo": bool, "perfis": [códigos], "personalizado": bool}}."""
    registro = db.get(ConfiguracaoSistema, CHAVE_CONFIGURACAO)
    try:
        salvo = json.loads(registro.valor) if registro else {}
    except ValueError:
        salvo = {}
    resultado = {}
    for tipo, definicao in TIPOS.items():
        item = salvo.get(tipo) or {}
        resultado[tipo] = {
            "ativo": bool(item.get("ativo", True)),
            "perfis": list(item["perfis"]) if "perfis" in item else _perfis_padrao(db, definicao["tela"]),
            "personalizado": "perfis" in item,
        }
    return resultado


def salvar_configuracao(db: Session, tipo: str, ativo: bool, perfis: list[str], autor: str) -> None:
    registro = db.get(ConfiguracaoSistema, CHAVE_CONFIGURACAO)
    try:
        salvo = json.loads(registro.valor) if registro else {}
    except ValueError:
        salvo = {}
    salvo[tipo] = {"ativo": ativo, "perfis": perfis}
    valor = json.dumps(salvo, ensure_ascii=False)
    if registro:
        registro.valor, registro.atualizado_por = valor, autor
    else:
        db.add(ConfiguracaoSistema(chave=CHAVE_CONFIGURACAO, valor=valor, atualizado_por=autor))


def tipos_recebidos(db: Session, perfil: str) -> list[str]:
    """Tipos ativos que o perfil de acesso recebe."""
    return [tipo for tipo, item in configuracao(db).items() if item["ativo"] and perfil in item["perfis"]]


# ---- Criação e resolução ----

def criar_alerta(
    db: Session, tipo: str, titulo: str, mensagem: str,
    candidato_id: Optional[int] = None, dados: Optional[dict] = None, chave: Optional[str] = None,
) -> Optional[Alerta]:
    """Cria o alerta na transação do chamador. Tipo desativado não gera nada;
    com `chave`, um alerta pendente igual é atualizado em vez de repetido."""
    if not configuracao(db).get(tipo, {}).get("ativo", True):
        return None
    dados_limpos = {k: v for k, v in (dados or {}).items() if v}
    dados_json = json.dumps(dados_limpos, ensure_ascii=False) if dados_limpos else None
    if chave:
        existente = db.query(Alerta).filter(
            Alerta.tipo == tipo, Alerta.chave == chave, Alerta.status == "pendente",
        ).first()
        if existente:
            existente.titulo, existente.mensagem, existente.dados = titulo, mensagem, dados_json
            return existente
    alerta = Alerta(tipo=tipo, titulo=titulo, mensagem=mensagem, candidato_id=candidato_id, dados=dados_json, chave=chave)
    db.add(alerta)
    db.flush()  # a sessão não usa autoflush: o próximo criar_alerta precisa enxergá-lo
    return alerta


def resolver_automaticamente(db: Session, tipo: str, chave: str, motivo: str) -> int:
    """O problema deixou de existir: resolve os alertas pendentes da chave."""
    pendentes = db.query(Alerta).filter(Alerta.tipo == tipo, Alerta.chave == chave, Alerta.status == "pendente").all()
    for alerta in pendentes:
        alerta.status = "resolvido"
        alerta.resolvido_em = datetime.utcnow()
        alerta.resolvido_por = f"Sistema ({motivo})"
    return len(pendentes)


# ---- Verificações periódicas (rodam quando o sino consulta os alertas) ----

_ultima_verificacao = {"em": 0.0}
INTERVALO_VERIFICACAO_S = 120


def verificar_pendencias(db: Session, forcar: bool = False) -> None:
    """Entrevistas sem resultado e backup atrasado não têm um evento que os
    dispare; são conferidos a cada 2 minutos, quando alguém abre o painel."""
    agora = time.monotonic()
    if not forcar and agora - _ultima_verificacao["em"] < INTERVALO_VERIFICACAO_S:
        return
    _ultima_verificacao["em"] = agora
    _verificar_entrevistas_sem_resultado(db)
    _verificar_backup_atrasado(db)
    db.commit()


def _agora_local() -> datetime:
    # Mesma regra de routers/candidaturas.agora_horario_local (Boituva, UTC-3).
    return datetime.utcnow() - timedelta(hours=3)


def _verificar_entrevistas_sem_resultado(db: Session) -> None:
    limite = _agora_local() - timedelta(hours=ENTREVISTA_SEM_RESULTADO_HORAS)
    atrasadas = (
        db.query(Entrevista, Candidato, Vaga)
        .join(Candidatura, Candidatura.id == Entrevista.candidatura_id)
        .join(Candidato, Candidato.id == Candidatura.candidato_id)
        .join(Vaga, Vaga.id == Candidatura.vaga_id)
        .filter(Entrevista.status == "agendada", Entrevista.data_hora < limite)
        .all()
    )
    chaves_atrasadas = set()
    for entrevista, candidato, vaga in atrasadas:
        chave = f"entrevista:{entrevista.id}"
        chaves_atrasadas.add(chave)
        criar_alerta(
            db, TIPO_ENTREVISTA_SEM_RESULTADO, f"Entrevista sem resultado: {candidato.nome}",
            f"A entrevista de {entrevista.data_hora.strftime('%d/%m/%Y às %H:%M')} continua agendada. Registre na "
            "Agenda de Entrevistas se foi realizada, se o candidato não compareceu ou se foi cancelada.",
            candidato_id=candidato.id, chave=chave,
            dados={"vaga": f"{vaga.codigo} · {vaga.titulo}" if vaga.codigo else vaga.titulo,
                   "entrevistador": entrevista.entrevistador},
        )
    # Resultado registrado, reagendada ou excluída: o alerta perde o motivo.
    pendentes = db.query(Alerta).filter(Alerta.tipo == TIPO_ENTREVISTA_SEM_RESULTADO, Alerta.status == "pendente").all()
    for alerta in pendentes:
        if alerta.chave not in chaves_atrasadas:
            resolver_automaticamente(db, TIPO_ENTREVISTA_SEM_RESULTADO, alerta.chave, "resultado registrado")


def _verificar_backup_atrasado(db: Session) -> None:
    from . import backup_agendamento
    from .backup import DESTINO

    backups = sorted(DESTINO.glob("arq-rsia-*.dump"), key=lambda p: p.stat().st_mtime) if DESTINO.exists() else []
    if not backups:
        return  # ambiente sem backup automático
    previsto = backup_agendamento.ultimo_horario_previsto(backup_agendamento.obter(db))
    if previsto is None or backup_agendamento.agora_local() - previsto < timedelta(hours=BACKUP_TOLERANCIA_HORAS):
        return  # agendamento desligado, ou ainda dentro da folga para o horário
    ultimo = datetime.utcfromtimestamp(backups[-1].stat().st_mtime) - timedelta(hours=3)
    if ultimo < previsto:
        criar_alerta(
            db, TIPO_BACKUP_FALHA, "O backup agendado não foi gerado",
            f"O backup agendado para {previsto.strftime('%d/%m/%Y às %H:%M')} não foi gerado; o último é de "
            f"{ultimo.strftime('%d/%m/%Y às %H:%M')}. Confira o serviço arq-rsia-backup no servidor ou gere um "
            "backup em Configurações › Backup.",
            chave="backup", dados={"ultimo_backup": backups[-1].name},
        )


def alertar_falha_backup(db: Session, erro: str) -> None:
    criar_alerta(
        db, TIPO_BACKUP_FALHA, "O backup diário falhou",
        "O backup automático do banco de dados não foi gerado. Gere um backup manual em Configurações "
        "e confira o serviço arq-rsia-backup no servidor.",
        chave="backup", dados={"motivo": erro},
    )
