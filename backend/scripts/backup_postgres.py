#!/usr/bin/env python3
"""Backup lógico do PostgreSQL — linha de comando (agendado via cron/systemd
timer). A lógica em si mora em app/backup.py, compartilhada com a tela
Configurações do painel."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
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


def main() -> int:
    try:
        arquivo = criar_backup()
    except RuntimeError as erro:
        print(str(erro), file=sys.stderr)
        _registrar_alerta(str(erro))
        return 2
    _registrar_alerta(None)
    print(arquivo)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
