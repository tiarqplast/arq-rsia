#!/usr/bin/env python3
"""Backup lógico do PostgreSQL com retenção local e validação de arquivo."""
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import DATABASE_URL

DESTINO = Path(os.getenv("BACKUP_DIR", str(Path(__file__).resolve().parents[1] / "backups")))
RETENCAO_DIAS = int(os.getenv("BACKUP_RETENCAO_DIAS", "30"))

def url_libpq(url: str) -> str:
    partes = urlsplit(url)
    return urlunsplit((partes.scheme.replace("+psycopg2", ""), partes.netloc, partes.path, partes.query, ""))

def main() -> int:
    if not DATABASE_URL.startswith("postgresql"):
        print("Backup exige PostgreSQL; nenhuma cópia gerada.", file=sys.stderr)
        return 2
    DESTINO.mkdir(mode=0o700, parents=True, exist_ok=True)
    arquivo = DESTINO / f"arq-rsia-{datetime.utcnow():%Y%m%d-%H%M%S}.dump"
    subprocess.run(["pg_dump", "--format=custom", "--no-owner", "--file", str(arquivo), url_libpq(DATABASE_URL)], check=True)
    subprocess.run(["pg_restore", "--list", str(arquivo)], stdout=subprocess.DEVNULL, check=True)
    limite = datetime.utcnow() - timedelta(days=RETENCAO_DIAS)
    for antigo in DESTINO.glob("arq-rsia-*.dump"):
        if datetime.utcfromtimestamp(antigo.stat().st_mtime) < limite:
            antigo.unlink()
    print(arquivo)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
