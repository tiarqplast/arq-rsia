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


def caminho_livre(pasta: Path) -> Path:
    """Próximo nome arq-rsia-AAAAMMDD-HHMMSS.dump ainda não usado na pasta.
    Nunca reaproveita um nome existente: dois backups no mesmo segundo (ex.:
    o de segurança feito logo antes de restaurar um backup recém-importado)
    fariam o pg_dump sobrescrever o arquivo que ia ser restaurado."""
    momento = datetime.utcnow()
    while (pasta / f"arq-rsia-{momento:%Y%m%d-%H%M%S}.dump").exists():
        momento += timedelta(seconds=1)
    return pasta / f"arq-rsia-{momento:%Y%m%d-%H%M%S}.dump"


def criar_backup(retencao_dias: int | None = None) -> Path:
    """Gera um novo dump, valida e aplica a retenção (a do agendamento salvo
    em Configurações, quando informada; senão BACKUP_RETENCAO_DIAS)."""
    if not DATABASE_URL.startswith("postgresql"):
        raise RuntimeError("Backup exige PostgreSQL; nenhuma cópia gerada.")
    DESTINO.mkdir(mode=0o700, parents=True, exist_ok=True)
    arquivo = caminho_livre(DESTINO)
    subprocess.run(["pg_dump", "--format=custom", "--no-owner", "--file", str(arquivo), url_libpq(DATABASE_URL)], check=True)
    subprocess.run(["pg_restore", "--list", str(arquivo)], stdout=subprocess.DEVNULL, check=True)
    limite = datetime.utcnow() - timedelta(days=retencao_dias or RETENCAO_DIAS)
    for antigo in DESTINO.glob("arq-rsia-*.dump"):
        if antigo != arquivo and datetime.utcfromtimestamp(antigo.stat().st_mtime) < limite:
            antigo.unlink()
    return arquivo
