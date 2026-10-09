"""Fixtures compartilhadas pela suíte de testes.

IMPORTANTE: nada aqui pode tocar o Postgres real de produção nem a pasta
`backend/storage/curriculos/` (currículos reais de candidatos). Por isso:
- as variáveis de ambiente sensíveis (DATABASE_URL, AD_*, JWT_SECRET) são
  fixadas para valores de teste ANTES de qualquer `import app...` — e como
  `config.py` usa `load_dotenv()` sem `override=True`, um valor já presente
  em `os.environ` sempre vence sobre o `backend/.env` real;
- cada teste roda com seu próprio banco SQLite em arquivo temporário
  (isolado por teste, via override de `get_db`) — nunca o Postgres real;
- `CURRICULOS_DIR` é trocado por um diretório temporário nos módulos que o
  usam, então nenhum arquivo de teste é gravado na pasta real.
"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Definido antes de qualquer import de app.* — ver docstring acima. Só usado
# pelo Base.metadata.create_all()/seed do startup event (app/main.py), que
# rodam sobre o engine global da app — os testes em si usam o db_session
# isolado por teste (override de get_db), nunca este banco. Arquivo (não
# ":memory:") de propósito: um SQLite ":memory:" é isolado por conexão, e o
# TestClient pode abrir a conexão do startup event numa conexão diferente da
# usada por create_all(), enxergando um banco "vazio" (sem tabelas).
_ARQUIVO_DB_IMPORTACAO = os.path.join(tempfile.gettempdir(), "arq_rsia_teste_import.db")
if os.path.exists(_ARQUIVO_DB_IMPORTACAO):
    os.remove(_ARQUIVO_DB_IMPORTACAO)
os.environ["DATABASE_URL"] = f"sqlite:///{_ARQUIVO_DB_IMPORTACAO}"
os.environ["JWT_SECRET"] = "segredo-de-teste-nao-usar-em-producao"
os.environ["JWT_EXP_MINUTES"] = "480"
os.environ["SEED_DADOS_INICIAIS"] = "false"
os.environ["TESTING"] = "true"
os.environ["CORS_ALLOWED_ORIGINS"] = "http://testserver"
# AD desligado nos testes: com esses três vazios, `_ad_configurado()` (em
# ad_auth.py) retorna False e nenhuma tentativa de bind LDAP real acontece
# quando o login local falha (ver auth_service.autenticar).
os.environ["AD_SERVERS"] = ""
# treg desligado: nenhum teste pode gastar saldo real da Talent IAAP.
os.environ["TREG_TOKEN"] = ""
os.environ["TREG_ORG"] = ""
os.environ["AD_DOMAIN"] = ""
os.environ["AD_BASE_DN"] = ""
os.environ["OLLAMA_URL"] = "http://ollama-nao-usado-nos-testes.invalid"
os.environ["LLM_DEFAULT_MODE"] = "automatico"
os.environ["LLM_SECONDARY_URL"] = ""
os.environ["LLM_SECONDARY_API_KEY"] = ""
os.environ["LLM_SECONDARY_MODEL"] = ""
os.environ["LLM_SECONDARY_MIN_OUTPUT_TOKENS"] = "0"

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import app
from app.models import Candidato, Candidatura, PerfilAcesso, Recrutador, Vaga
from app.security import TELAS_ACESSO, criar_token, hash_senha



@pytest.fixture()
def db_session(tmp_path):
    db_path = tmp_path / "teste.db"
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})

    # O SQLite ignora chaves estrangeiras por padrão; sem isto, exclusões que
    # o PostgreSQL recusa (vaga com candidaturas) passavam nos testes.
    @event.listens_for(engine, "connect")
    def _ativar_chaves_estrangeiras(conexao, _registro):
        conexao.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture()
def client(db_session, monkeypatch, tmp_path):
    # Uma sessão nova por requisição (como get_db() faz em produção), em vez
    # de reaproveitar `db_session` — senão o mapa de identidade do SQLAlchemy
    # devolveria objetos "presos" no estado de quando a fixture os criou,
    # mascarando escritas feitas por outra sessão (ex.: o callback da análise
    # de aderência, que abre a sua própria — ver mock_ollama/SessionLocal
    # abaixo) mesmo já commitadas no arquivo SQLite compartilhado.
    sessionmaker_teste = sessionmaker(bind=db_session.bind, autoflush=False, autocommit=False)

    def _override_get_db():
        sessao = sessionmaker_teste()
        try:
            yield sessao
        finally:
            sessao.close()

    app.dependency_overrides[get_db] = _override_get_db

    # Isola upload/leitura de currículo num diretório temporário, tanto no
    # módulo de candidatos (upload) quanto no perfil_profissional (índice e
    # análises IAAP leem o arquivo do currículo) — nunca a pasta real de produção.
    curriculos_dir = tmp_path / "curriculos"
    curriculos_dir.mkdir()
    import app.routers.candidatos as candidatos_router
    import app.routers.candidaturas as candidaturas_router

    monkeypatch.setattr(candidatos_router, "CURRICULOS_DIR", str(curriculos_dir))
    monkeypatch.setattr(candidatos_router, "SessionLocal", sessionmaker_teste)

    # analisar_aderencia() salva o resultado abrindo sua própria sessão via
    # SessionLocal() (ver comentário em ia_utils.gerar_stream_ollama sobre a
    # sessão da requisição já poder ter sido fechada) — sem isso, ela cairia
    # no engine global de produção em vez do banco de teste isolado.
    monkeypatch.setattr(candidaturas_router, "SessionLocal", sessionmaker_teste)
    # O roteiro de entrevista usa a mesma fila, com sessão própria.
    import app.routers.entrevistas as entrevistas_router

    monkeypatch.setattr(entrevistas_router, "SessionLocal", sessionmaker_teste)

    # A verificação de passagem pela empresa roda em segundo plano após salvar
    # currículo/última empresa, com sessão própria e podendo chamar a IAAP —
    # aqui ela usa o banco de teste e nunca a IA real (testes que precisam da
    # resposta da IA substituem gerar_texto_llm explicitamente).
    import app.passagem_empresa as passagem_empresa

    def _sem_ia(*args, **kwargs):
        raise RuntimeError("IA indisponível nos testes")

    monkeypatch.setattr(passagem_empresa, "CURRICULOS_DIR", str(curriculos_dir))
    monkeypatch.setattr(passagem_empresa, "SessionLocal", sessionmaker_teste)
    monkeypatch.setattr(passagem_empresa, "gerar_texto_llm", _sem_ia)

    # Idem para a indexação das experiências (busca inteligente do Banco de
    # Talentos), também disparada em segundo plano após salvar o currículo.
    import app.perfil_profissional as perfil_profissional

    monkeypatch.setattr(perfil_profissional, "CURRICULOS_DIR", str(curriculos_dir))
    monkeypatch.setattr(perfil_profissional, "SessionLocal", sessionmaker_teste)
    monkeypatch.setattr(perfil_profissional, "gerar_texto_llm", _sem_ia)

    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _auth_header(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def criar_perfil_acesso(db_session):
    """Cria (ou atualiza) um PerfilAcesso com os níveis passados por tela.
    Ex.: criar_perfil_acesso("vagas_view", vagas="visualizar", pipeline="editar")."""

    def _criar(codigo: str, nome: str = None, **niveis) -> PerfilAcesso:
        permissoes = {tela: niveis.get(tela, "nenhum") for tela in TELAS_ACESSO}
        import json

        perfil = PerfilAcesso(codigo=codigo, nome=nome or codigo, permissoes=json.dumps(permissoes))
        db_session.add(perfil)
        db_session.commit()
        db_session.refresh(perfil)
        return perfil

    return _criar


@pytest.fixture()
def criar_recrutador(db_session):
    def _criar(email="recrutador@teste.com", senha="senha123", perfil="admin", ativo=True, nome="Recrutador Teste") -> Recrutador:
        recrutador = Recrutador(
            nome=nome, email=email, senha_hash=hash_senha(senha), perfil=perfil, ativo=ativo,
        )
        db_session.add(recrutador)
        db_session.commit()
        db_session.refresh(recrutador)
        return recrutador

    return _criar


@pytest.fixture()
def token_recrutador():
    def _token(recrutador: Recrutador) -> dict:
        return _auth_header(criar_token(recrutador))

    return _token


@pytest.fixture()
def criar_vaga(db_session):
    def _criar(**overrides) -> Vaga:
        dados = dict(
            titulo="Analista de Testes",
            area="Tecnologia da Informação",
            quantidade=2,
            descricao="Descrição da vaga de teste.",
            requisitos_indispensaveis="Nenhum",
            status="publicada",
        )
        dados.update(overrides)
        vaga = Vaga(**dados)
        db_session.add(vaga)
        db_session.commit()
        db_session.refresh(vaga)
        return vaga

    return _criar


@pytest.fixture()
def criar_candidato(db_session):
    contador = {"n": 0}

    def _criar(**overrides) -> Candidato:
        contador["n"] += 1
        dados = dict(
            nome=f"Candidato Teste {contador['n']}",
            email=f"candidato{contador['n']}@teste.com",
            cpf=f"000000000{contador['n']:02d}",
        )
        dados.update(overrides)
        candidato = Candidato(**dados)
        db_session.add(candidato)
        db_session.commit()
        db_session.refresh(candidato)
        return candidato

    return _criar


@pytest.fixture()
def criar_candidatura(db_session):
    def _criar(candidato: Candidato, vaga: Vaga, status="inscritos") -> Candidatura:
        candidatura = Candidatura(candidato_id=candidato.id, vaga_id=vaga.id, status=status)
        db_session.add(candidatura)
        db_session.commit()
        db_session.refresh(candidatura)
        return candidatura

    return _criar


@pytest.fixture()
def mock_ollama(monkeypatch):
    """Substitui a chamada real ao Ollama (análise de aderência do currículo,
    em candidaturas.py) por uma resposta fixa e síncrona — os testes de IAAP
    validam o efeito colateral (status/veredito salvos), não a IA em si, e
    não há servidor Ollama disponível no ambiente de teste."""
    import app.routers.candidaturas as candidaturas_router

    texto_resposta = {"valor": json.dumps({
        "criterios": {
            "indispensaveis": 90, "desejaveis": 80, "formacao": 85,
            "experiencia": 90, "localizacao": 80,
        },
        "eliminatorios_atendidos": True,
        "motivos_eliminacao": [],
        "pontos_fortes": ["Currículo compatível com a vaga."],
        "pontos_atencao": [],
        "resumo_pratico": "Currículo compatível com a vaga.",
    })}

    def _fake_gerar_texto_llm(*args, **kwargs):
        from app.llm_gateway import ResultadoLLM

        return ResultadoLLM(
            texto=texto_resposta["valor"],
            modo_solicitado=kwargs.get("modo") or "automatico",
            provedor_usado="local",
            modelo_usado="modelo-teste",
            fallback_utilizado=False,
            duracao_ms=1,
        )

    monkeypatch.setattr(candidaturas_router, "gerar_texto_llm", _fake_gerar_texto_llm)
    monkeypatch.setattr(candidaturas_router, "curriculo_para_analise", lambda sessao, candidato: "Texto de currículo fictício para teste.")
    return texto_resposta


@pytest.fixture()
def data_futura_iso():
    """Data/hora sempre no futuro relativo ao momento do teste — evita testes
    de agendamento de entrevista quebrarem com o tempo (ver bloqueio de
    agendar no passado em routers/candidaturas.py e routers/entrevistas.py)."""

    def _gerar(dias: int = 7) -> str:
        # As datas vindas do navegador representam o horário local de
        # Boituva (UTC-3), não UTC. Usar UTC aqui tornava o teste de "ontem"
        # instável entre 21h e meia-noite no servidor.
        return (datetime.utcnow() - timedelta(hours=3) + timedelta(days=dias)).strftime("%Y-%m-%dT%H:%M:%S")

    return _gerar


@pytest.fixture(autouse=True)
def _isolar_verificacoes_de_alertas(monkeypatch, tmp_path):
    """O sino confere o backup atrasado na pasta real de backups e só a cada
    2 minutos; nos testes, a pasta é vazia e a verificação começa do zero."""
    from app import alertas, backup

    monkeypatch.setattr(backup, "DESTINO", tmp_path / "backups-isolados")
    monkeypatch.setitem(alertas._ultima_verificacao, "em", 0.0)
