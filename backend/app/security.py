import json
from datetime import datetime, timedelta, timezone
from typing import Optional

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .config import JWT_ALGORITHM, JWT_EXP_MINUTES, JWT_SECRET
from .database import SessionLocal, get_db
from .models import PerfilAcesso, Recrutador

bearer_scheme = HTTPBearer(auto_error=False)
# talent_iaap: "visualizar" consulta o histórico (sem custo); "editar" faz
# buscas pagas no treg e importa perfis. Nenhum perfil recebe por padrão.
TELAS_ACESSO = ("dashboard", "headcount", "vagas", "perfis_vaga", "pipeline", "banco_talentos", "agenda_entrevistas", "talent_iaap")


def hash_senha(senha: str) -> str:
    return bcrypt.hashpw(senha.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verificar_senha(senha: str, senha_hash: Optional[str]) -> bool:
    if not senha_hash:
        return False
    return bcrypt.checkpw(senha.encode("utf-8"), senha_hash.encode("utf-8"))


def criar_token(recrutador: Recrutador) -> str:
    expira = datetime.now(timezone.utc) + timedelta(minutes=JWT_EXP_MINUTES)
    payload = {"sub": str(recrutador.id), "email": recrutador.email, "tipo": "recrutador", "exp": expira}
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def _decodificar(credentials: Optional[HTTPAuthorizationCredentials]) -> dict:
    erro_auth = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Não autenticado",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if not credentials:
        raise erro_auth
    try:
        return jwt.decode(credentials.credentials, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except jwt.PyJWTError:
        raise erro_auth


def get_recrutador_atual(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> Recrutador:
    payload = _decodificar(credentials)
    if payload.get("tipo") != "recrutador":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Não autenticado")
    recrutador = db.get(Recrutador, int(payload["sub"]))
    if not recrutador or not recrutador.ativo:
        # Conta desativada depois que o token foi emitido — corta o acesso na
        # hora, em vez de esperar o JWT vencer naturalmente.
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Não autenticado")
    return recrutador


def get_recrutador_opcional(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> Optional[Recrutador]:
    """Versão de get_recrutador_atual que não exige autenticação — para rotas
    com comportamento público, mas que liberam mais dados quando há um
    recrutador autenticado (ex.: listagem de vagas)."""
    if not credentials:
        return None
    try:
        payload = _decodificar(credentials)
    except HTTPException:
        return None
    if payload.get("tipo") != "recrutador":
        return None
    recrutador = db.get(Recrutador, int(payload["sub"]))
    return recrutador if recrutador and recrutador.ativo else None


def get_admin_atual(recrutador: Recrutador = Depends(get_recrutador_atual)) -> Recrutador:
    if recrutador.perfil != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Acesso restrito a administradores")
    return recrutador


def get_admin_sessao_curta(credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme)) -> Recrutador:
    """Como get_admin_atual, mas abre e fecha a própria sessão na hora, sem
    depender do ciclo de vida do Depends(get_db) (que só fecha a conexão
    depois que a rota termina). Usado só pelo endpoint de restauração de
    backup: rodar pg_restore --clean com uma conexão do próprio pedido ainda
    aberta trava (DROP TABLE espera a transação idle liberar o lock)."""
    payload = _decodificar(credentials)
    if payload.get("tipo") != "recrutador":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Não autenticado")
    db = SessionLocal()
    try:
        recrutador = db.get(Recrutador, int(payload["sub"]))
        if not recrutador or not recrutador.ativo:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Não autenticado")
        if recrutador.perfil != "admin":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Acesso restrito a administradores")
        db.expunge(recrutador)
        return recrutador
    finally:
        db.close()


def permissoes_recrutador(db: Session, recrutador: Recrutador) -> dict:
    """Admin sempre tem acesso total; demais perfis usam os toggles salvos."""
    if recrutador.perfil == "admin":
        return {tela: "editar" for tela in TELAS_ACESSO}
    perfil = db.query(PerfilAcesso).filter(PerfilAcesso.codigo == recrutador.perfil).first()
    if perfil:
        try:
            salvo = json.loads(perfil.permissoes)
        except (TypeError, json.JSONDecodeError):
            salvo = {}
    else:
        salvo = {}
    resultado = {tela: salvo.get(tela, "nenhum") for tela in TELAS_ACESSO}
    # O perfil institucional de recrutador sempre pode consultar a agenda;
    # alterações continuam exigindo explicitamente o nível "editar".
    if recrutador.perfil == "recrutador" and resultado["agenda_entrevistas"] == "nenhum":
        resultado["agenda_entrevistas"] = "visualizar"
    if recrutador.perfil == "recrutador" and resultado["headcount"] == "nenhum":
        resultado["headcount"] = "editar"
    return resultado


def exigir_permissao(tela: str, editar: bool = False, ou: tuple[str, ...] = ()):
    """`ou`: outras telas que também liberam o acesso (ex.: a lista de perfis
    de vaga serve ao cadastro de vagas, mesmo sem acesso à tela de perfis)."""
    def verificar(
        recrutador: Recrutador = Depends(get_recrutador_atual),
        db: Session = Depends(get_db),
    ) -> Recrutador:
        permissoes = permissoes_recrutador(db, recrutador)
        niveis = [permissoes.get(t, "nenhum") for t in (tela, *ou)]
        permitido = any(n == "editar" if editar else n in {"visualizar", "editar"} for n in niveis)
        if not permitido:
            acao = "editar" if editar else "visualizar"
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Seu perfil não tem permissão para {acao} esta tela.")
        return recrutador
    return verificar
