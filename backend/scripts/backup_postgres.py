#!/usr/bin/env python3
"""Backup lógico do PostgreSQL — linha de comando (agendado via cron/systemd
timer). A lógica em si mora em app/backup.py, compartilhada com a tela
Configurações do painel."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import backup_agendamento
from app.alertas import TIPO_BACKUP_FALHA, alertar_falha_backup, resolver_automaticamente
from app.backup import criar_backup
from app.database import SessionLocal


def _registrar_alerta(erro: str | None) -> None:
    """Falha vira alerta no sino dos admins; sucesso resolve o alerta."""
    sessao = SessionLocal()
    try:
        if erro:
            alertar_falha_backup(sessao, erro)
        else:
            resolver_automaticamente(sessao, TIPO_BACKUP_FALHA, "backup", "backup gerado")
        sessao.commit()
    except Exception as falha:  # o alerta nunca impede o backup
        print(f"Não foi possível registrar o alerta do backup: {falha}", file=sys.stderr)
    finally:
        sessao.close()


def _retencao_configurada() -> int | None:
    sessao = SessionLocal()
    try:
        return backup_agendamento.obter(sessao)["retencao_dias"]
    finally:
        sessao.close()


def main() -> int:
    # --agendado: chamado pelo timer a cada 5 min; só gera o backup quando
    # chega um horário do agendamento de Configurações › Backup.
    previsto = None
    if "--agendado" in sys.argv[1:]:
        sessao = SessionLocal()
        try:
            previsto = backup_agendamento.deve_executar(sessao)
        finally:
            sessao.close()
        if previsto is None:
            return 0
    try:
        arquivo = criar_backup(_retencao_configurada())
    except RuntimeError as erro:
        print(str(erro), file=sys.stderr)
        _registrar_alerta(str(erro))
        _registrar_execucao(previsto)
        return 2
    _registrar_alerta(None)
    _registrar_execucao(previsto)
    print(arquivo)
    return 0


def _registrar_execucao(previsto) -> None:
    """Marca o horário como atendido (também na falha: o alerta avisa e a
    tentativa não se repete a cada 5 minutos)."""
    if previsto is None:
        return
    sessao = SessionLocal()
    try:
        backup_agendamento.registrar_execucao(sessao)
        sessao.commit()
    finally:
        sessao.close()


if __name__ == "__main__":
    raise SystemExit(main())
