"""Envia os backups do banco e espelha a pasta de currículos no SharePoint
(ver app/sharepoint_backup.py). Rodado todo dia às 02:45 pelo timer
deploy/arq-rsia-sharepoint.timer, depois do backup das 02:15.

Uso, a partir de backend/:
    python scripts/enviar_sharepoint.py
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.sharepoint_backup import sincronizar  # noqa: E402


def main() -> int:
    resultado = sincronizar()
    print(json.dumps(resultado, ensure_ascii=False))
    return 1 if resultado.get("erro") else 0


if __name__ == "__main__":
    raise SystemExit(main())
