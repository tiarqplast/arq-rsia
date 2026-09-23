"""Backup lógico do PostgreSQL com retenção local e validação de arquivo —
compartilhado entre o script de linha de comando (scripts/backup_postgres.py,
agendado via cron/systemd timer) e a tela Configurações do painel."""
import os
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from .config import DATABASE_URL

DESTINO = Path(os.getenv("BACKUP_DIR", str(Path(__file__).resolve().parents[1] / "backups")))
RETENCAO_DIAS = int(os.getenv("BACKUP_RETENCAO_DIAS", "30"))


def url_libpq(url: str) -> str:
    partes = urlsplit(url)
    return urlunsplit((partes.scheme.replace("+psycopg2", ""), partes.netloc, partes.path, partes.query, ""))


def criar_backup() -> Path:
    """Gera um novo dump, valida e aplica a retenção."""
    if not DATABASE_URL.startswith("postgresql"):
        raise RuntimeError("Backup exige PostgreSQL; nenhuma cópia gerada.")
    DESTINO.mkdir(mode=0o700, parents=True, exist_ok=True)
    arquivo = DESTINO / f"arq-rsia-{datetime.utcnow():%Y%m%d-%H%M%S}.dump"
    subprocess.run(["pg_dump", "--format=custom", "--no-owner", "--file", str(arquivo), url_libpq(DATABASE_URL)], check=True)
    subprocess.run(["pg_restore", "--list", str(arquivo)], stdout=subprocess.DEVNULL, check=True)
    limite = datetime.utcnow() - timedelta(days=RETENCAO_DIAS)
    for antigo in DESTINO.glob("arq-rsia-*.dump"):
        if antigo != arquivo and datetime.utcfromtimestamp(antigo.stat().st_mtime) < limite:
            antigo.unlink()
    return arquivo
