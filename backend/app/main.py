import threading
import time
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import CORS_ALLOWED_ORIGINS, SEED_DADOS_INICIAIS, TESTING
from .database import Base, SessionLocal, engine
from .routers import alertas, auditoria, auth, candidaturas, candidatos, entrevistas, headcount, ia, perfis_vaga, recrutadores, sistema, talent_iaap, vagas
from .seed import garantir_permissoes_recrutador, seed_admin_ldap, seed_perfil_admin_if_empty, seed_perfis_vaga_if_empty, seed_recrutador_if_empty, seed_vagas_if_empty
from .tipos_reprovacao import garantir_tipos_reprovacao_padrao

Base.metadata.create_all(bind=engine)

app = FastAPI(title="API de Vagas — Arqplast")

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ALLOWED_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(vagas.router)
app.include_router(alertas.router)
app.include_router(auditoria.router)
app.include_router(perfis_vaga.router)
app.include_router(auth.router)
app.include_router(recrutadores.perfis_router)
app.include_router(recrutadores.router)
app.include_router(candidatos.router)
app.include_router(candidaturas.router)
app.include_router(entrevistas.router)
app.include_router(headcount.router)
app.include_router(ia.router)
app.include_router(sistema.router)
app.include_router(talent_iaap.router)

_fila_iaap_ativa = True
def _trabalhador_iaap():
    while _fila_iaap_ativa:
        try:
            processou = candidaturas.processar_proxima_analise_iaap()
            processou = entrevistas.processar_proximo_roteiro() or processou
            processou = entrevistas.processar_proximo_parecer() or processou
            if not processou: time.sleep(1)
        except Exception: time.sleep(2)


@app.on_event("startup")
def on_startup():
    # As fixtures criam apenas os registros necessários em cada teste. Pular
    # seeds e serviços de fundo evita I/O e hashes desnecessários no startup.
    if TESTING:
        return
    db = SessionLocal()
    try:
        seed_perfil_admin_if_empty(db)
        garantir_permissoes_recrutador(db)
        if SEED_DADOS_INICIAIS:
            seed_vagas_if_empty(db)
            seed_perfis_vaga_if_empty(db)
        garantir_tipos_reprovacao_padrao(db)
        seed_recrutador_if_empty(db)
        seed_admin_ldap(db)
    finally:
        db.close()
    # A fila é um processo de produção. Em testes ela não deve tocar o banco
    # global nem competir com as sessões isoladas do TestClient.
    candidaturas.recuperar_analises_iaap_interrompidas()
    entrevistas.recuperar_roteiros_interrompidos()
    entrevistas.recuperar_pareceres_interrompidos()
    threading.Thread(target=_trabalhador_iaap, name="fila-iaap", daemon=True).start()
