from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, String, UniqueConstraint

from .database import Base

# Workflow de status da vaga — ver especificacao_formulario_abertura_vaga.md.
STATUS_VAGA_VALIDOS = [
    "rascunho",
    "aguardando_aprovacao",
    "aprovada",
    "publicada",
    "pausada",
    "encerrada",
    "cancelada",
]


class Vaga(Base):
    __tablename__ = "vagas"

    id = Column(Integer, primary_key=True, index=True)
    codigo = Column(String, nullable=True, unique=True, index=True)  # gerado pelo backend, ex.: VAG-2026-000125
    titulo = Column(String, nullable=False)
    area = Column(String, nullable=False, index=True)
    quantidade = Column(Integer, nullable=False, default=1)
    motivo_contratacao = Column(String, nullable=False, default="Aumento de quadro")
    justificativa = Column(String, nullable=True)

    tipo_contrato = Column(String, nullable=False, default="CLT · Efetivo")
    regime_trabalho = Column(String, nullable=False, default="CLT")
    ambiente_trabalho = Column(String, nullable=False, default="Presencial")
    localizacao = Column(String, nullable=False, default="Boituva - SP")
    horario_trabalho = Column(String, nullable=False, default="A combinar")

    salario_minimo = Column(Float, nullable=True)
    salario_maximo = Column(Float, nullable=True)
    exibir_salario = Column(Boolean, nullable=False, default=True)

    descricao = Column(String, nullable=False)
    requisitos_indispensaveis = Column(String, nullable=False, default="")
    requisitos_desejaveis = Column(String, nullable=True)
    # Lista separada por vírgula (ver serialização em routers/vagas.py) — o
    # documento sugere cadastro relacional próprio, mas para o volume atual
    # de opções fixas isso seria complexidade desnecessária.
    beneficios = Column(String, nullable=True)

    status = Column(String, nullable=False, default="rascunho", index=True)
    criado_em = Column(DateTime, default=datetime.utcnow)


def gerar_codigo_vaga(vaga: Vaga) -> str:
    ano = (vaga.criado_em or datetime.utcnow()).year
    return f"VAG-{ano}-{vaga.id:06d}"


class Recrutador(Base):
    __tablename__ = "recrutadores"

    id = Column(Integer, primary_key=True, index=True)
    nome = Column(String, nullable=False)
    email = Column(String, nullable=False, unique=True, index=True)
    # Login curto do AD (sAMAccountName, ex.: "alisson.santos"). Nulo para
    # contas exclusivamente locais.
    login = Column(String, nullable=True, unique=True, index=True)
    # Nula para usuários exclusivamente AD (sem fallback de senha local).
    senha_hash = Column(String, nullable=True)
    perfil = Column(String, nullable=False, default="recrutador")  # "recrutador" | "admin"
    ativo = Column(Boolean, nullable=False, default=True)
    criado_em = Column(DateTime, default=datetime.utcnow)


class Candidato(Base):
    __tablename__ = "candidatos"

    id = Column(Integer, primary_key=True, index=True)
    nome = Column(String, nullable=False)
    email = Column(String, nullable=False, unique=True, index=True)
    cpf = Column(String, nullable=False, unique=True, index=True)
    senha_hash = Column(String, nullable=False)
    genero = Column(String, nullable=True)
    pais = Column(String, nullable=True)
    nascimento = Column(String, nullable=True)
    telefone = Column(String, nullable=True)
    cep = Column(String, nullable=True)
    estado = Column(String, nullable=True)
    cidade = Column(String, nullable=True)
    criado_em = Column(DateTime, default=datetime.utcnow)


class Candidatura(Base):
    __tablename__ = "candidaturas"
    __table_args__ = (UniqueConstraint("candidato_id", "vaga_id", name="uq_candidatura_candidato_vaga"),)

    id = Column(Integer, primary_key=True, index=True)
    candidato_id = Column(Integer, ForeignKey("candidatos.id"), nullable=False, index=True)
    vaga_id = Column(Integer, ForeignKey("vagas.id"), nullable=False, index=True)
    status = Column(String, nullable=False, default="ativa")  # ativa | aprovada | reprovada | cancelada
    criado_em = Column(DateTime, default=datetime.utcnow)
