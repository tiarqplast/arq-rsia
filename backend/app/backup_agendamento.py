"""Agendamento do backup automático (Configurações › Backup › Agendamento).

O timer do systemd (deploy/arq-rsia-backup.timer) só verifica a cada 5
minutos; quem decide se é hora de gerar o backup é este módulo, a partir da
configuração salva no banco — assim o admin muda dias, horários e retenção
pela tela, sem mexer no servidor (mesmo modelo da leitura de currículos por
e-mail). Um horário perdido (servidor desligado) é executado na verificação
seguinte, como o Persistent=true do timer antigo.

Horários no fuso de Boituva (UTC-3, sem horário de verão), como o restante
do sistema.
"""
import json
import os
import re
import subprocess
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy.orm import Session

from . import backup
from .backup import RETENCAO_DIAS
from .models import ConfiguracaoSistema

CHAVE_CONFIG = "backup.agendamento"
CHAVE_ULTIMA_EXECUCAO = "backup.ultima_execucao_agendada"
AUTOR = "Agendador de backup"

DIAS_SEMANA = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]  # datetime.weekday()
RETENCOES_PERMITIDAS = [7, 15, 30, 60, 90]
MAXIMO_HORARIOS = 6
HORARIO = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
# O dev roda no mesmo servidor da produção: aponta para um timer próprio.
TIMER_SYSTEMD = os.getenv("BACKUP_TIMER_SYSTEMD", "arq-rsia-backup.timer")


def agora_local() -> datetime:
    return datetime.utcnow() - timedelta(hours=3)


def padrao() -> dict:
    return {"habilitado": True, "dias": list(range(7)), "horarios": ["02:15"],
            "retencao_dias": RETENCAO_DIAS if RETENCAO_DIAS in RETENCOES_PERMITIDAS else 30}


def _ler(db: Session, chave: str) -> Optional[str]:
    registro = db.get(ConfiguracaoSistema, chave)
    return registro.valor if registro else None


def _gravar(db: Session, chave: str, valor: str, autor: str) -> None:
    registro = db.get(ConfiguracaoSistema, chave)
    if registro:
        registro.valor, registro.atualizado_por = valor, autor
    else:
        db.add(ConfiguracaoSistema(chave=chave, valor=valor, atualizado_por=autor))


def obter(db: Session) -> dict:
    cfg = padrao()
    try:
        cfg.update(json.loads(_ler(db, CHAVE_CONFIG) or "{}"))
    except ValueError:
        pass
    return cfg


def validar(habilitado: bool, dias: list[int], horarios: list[str], retencao_dias: int) -> dict:
    dias = sorted(set(dias))
    if any(d not in range(7) for d in dias):
        raise ValueError("Dia da semana inválido.")
    horarios = sorted(set(h.strip() for h in horarios))
    if any(not HORARIO.match(h) for h in horarios):
        raise ValueError("Horário inválido: use HH:MM.")
    if len(horarios) > MAXIMO_HORARIOS:
        raise ValueError(f"Informe no máximo {MAXIMO_HORARIOS} horários.")
    if habilitado and (not dias or not horarios):
        raise ValueError("Escolha ao menos um dia e um horário para o backup automático.")
    if retencao_dias not in RETENCOES_PERMITIDAS:
        raise ValueError("Retenção inválida.")
    return {"habilitado": habilitado, "dias": dias, "horarios": horarios, "retencao_dias": retencao_dias}


def salvar(db: Session, cfg: dict, autor: str) -> None:
    _gravar(db, CHAVE_CONFIG, json.dumps(cfg), autor)


def _horarios_do_dia(cfg: dict, dia: datetime) -> list[datetime]:
    if dia.weekday() not in cfg["dias"]:
        return []
    return [dia.replace(hour=int(h[:2]), minute=int(h[3:]), second=0, microsecond=0) for h in cfg["horarios"]]


def ultimo_horario_previsto(cfg: dict, agora: Optional[datetime] = None) -> Optional[datetime]:
    """Horário agendado mais recente que já passou (até 8 dias atrás)."""
    if not cfg["habilitado"]:
        return None
    agora = agora or agora_local()
    for atras in range(8):
        dia = agora - timedelta(days=atras)
        passados = [h for h in _horarios_do_dia(cfg, dia) if h <= agora]
        if passados:
            return max(passados)
    return None


def proximas_execucoes(cfg: dict, quantidade: int = 3, agora: Optional[datetime] = None) -> list[datetime]:
    if not cfg["habilitado"]:
        return []
    agora = agora or agora_local()
    resultado = []
    for adiante in range(15):
        dia = agora + timedelta(days=adiante)
        resultado += [h for h in _horarios_do_dia(cfg, dia) if h > agora]
        if len(resultado) >= quantidade:
            break
    return sorted(resultado)[:quantidade]


def ultima_execucao(db: Session) -> Optional[datetime]:
    """Última execução agendada (horário local). Sem registro — logo depois
    da troca do timer fixo por este agendador —, vale o backup mais recente,
    para não gerar um backup extra na primeira verificação."""
    valor = _ler(db, CHAVE_ULTIMA_EXECUCAO)
    if valor:
        return datetime.fromisoformat(valor)
    pasta = backup.DESTINO
    backups = sorted(pasta.glob("arq-rsia-*.dump"), key=lambda p: p.stat().st_mtime) if pasta.exists() else []
    if not backups:
        return None
    return datetime.utcfromtimestamp(backups[-1].stat().st_mtime) - timedelta(hours=3)


def execucao_registrada(db: Session) -> Optional[datetime]:
    """Só a última execução feita pelo agendador (sem o backup de referência)."""
    valor = _ler(db, CHAVE_ULTIMA_EXECUCAO)
    return datetime.fromisoformat(valor) if valor else None


def deve_executar(db: Session, agora: Optional[datetime] = None) -> Optional[datetime]:
    """O horário agendado ainda não atendido, ou None se não for hora."""
    previsto = ultimo_horario_previsto(obter(db), agora)
    if previsto is None:
        return None
    anterior = ultima_execucao(db)
    return previsto if anterior is None or anterior < previsto else None


def registrar_execucao(db: Session, momento: Optional[datetime] = None) -> None:
    _gravar(db, CHAVE_ULTIMA_EXECUCAO, (momento or agora_local()).isoformat(timespec="seconds"), AUTOR)


def situacao_do_timer() -> dict:
    """Estado do timer do systemd que dispara as verificações. Sem systemd
    (desenvolvimento, testes) devolve instalado=False."""
    try:
        saida = subprocess.run(
            ["systemctl", "show", TIMER_SYSTEMD, "-p", "ActiveState", "-p", "UnitFileState", "-p", "TimersCalendar"],
            capture_output=True, text=True, timeout=5,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return {"instalado": False, "ativo": False, "calendario": None}
    campos = dict(linha.split("=", 1) for linha in saida.splitlines() if "=" in linha)
    calendario = re.search(r"OnCalendar=([^;]+)", campos.get("TimersCalendar", ""))
    return {
        "instalado": campos.get("UnitFileState") not in (None, "", "not-found"),
        "ativo": campos.get("ActiveState") == "active",
        "calendario": calendario.group(1).strip() if calendario else None,
    }
