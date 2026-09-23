#!/usr/bin/env python3
"""Backup lógico do PostgreSQL — linha de comando (agendado via cron/systemd
timer). A lógica em si mora em app/backup.py, compartilhada com a tela
Configurações do painel."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.backup import criar_backup


def main() -> int:
    try:
        arquivo = criar_backup()
    except RuntimeError as erro:
        print(str(erro), file=sys.stderr)
        return 2
    print(arquivo)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
