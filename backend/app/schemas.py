from datetime import datetime
from typing import Optional

from pydantic import BaseModel


class VagaBase(BaseModel):
    titulo: str
    area: str
    quantidade: int = 1
    motivo_contratacao: str = "Aumento de quadro"
    justificativa: Optional[str] = None

    tipo_contrato: str = "CLT · Efetivo"
    regime_trabalho: str = "CLT"
    ambiente_trabalho: str = "Presencial"
    localizacao: str = "Boituva - SP"
    horario_trabalho: str = "A combinar"

    salario_minimo: Optional[float] = None
    salario_maximo: Optional[float] = None
    exibir_salario: bool = True

    descricao: str
    requisitos_indispensaveis: str = ""
    requisitos_desejaveis: Optional[str] = None
    # Lista de benefícios como string separada por vírgula (ex.: "Vale transporte,Vale alimentação").
    beneficios: Optional[str] = None

    status: str = "rascunho"


class VagaCreate(VagaBase):
    pass


class VagaUpdate(BaseModel):
    titulo: Optional[str] = None
    area: Optional[str] = None
    quantidade: Optional[int] = None
    motivo_contratacao: Optional[str] = None
    justificativa: Optional[str] = None
    tipo_contrato: Optional[str] = None
    regime_trabalho: Optional[str] = None
    ambiente_trabalho: Optional[str] = None
    localizacao: Optional[str] = None
    horario_trabalho: Optional[str] = None
    salario_minimo: Optional[float] = None
    salario_maximo: Optional[float] = None
    exibir_salario: Optional[bool] = None
    descricao: Optional[str] = None
    requisitos_indispensaveis: Optional[str] = None
    requisitos_desejaveis: Optional[str] = None
    beneficios: Optional[str] = None
    status: Optional[str] = None


class VagaOut(VagaBase):
    id: int
    codigo: Optional[str] = None
    criado_em: datetime

    class Config:
        from_attributes = True


class LoginRequest(BaseModel):
    # Aceita e-mail (login local) ou o login curto do AD (ex.: "alisson.santos").
    email: str
    senha: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    nome: str
    email: str
    perfil: str


class RecrutadorOut(BaseModel):
    id: int
    nome: str
    email: str
    login: Optional[str] = None
    perfil: str
    ativo: bool
    criado_em: datetime

    class Config:
        from_attributes = True


class RecrutadorCreate(BaseModel):
    nome: str
    email: str
    login: Optional[str] = None
    senha: Optional[str] = None
    perfil: str = "recrutador"


class RecrutadorUpdate(BaseModel):
    nome: Optional[str] = None
    email: Optional[str] = None
    login: Optional[str] = None
    perfil: Optional[str] = None
    ativo: Optional[bool] = None
    senha: Optional[str] = None


class CandidatoCadastro(BaseModel):
    nome: str
    email: str
    cpf: str
    senha: str
    genero: Optional[str] = None
    pais: Optional[str] = None
    nascimento: Optional[str] = None
    telefone: Optional[str] = None
    cep: Optional[str] = None
    estado: Optional[str] = None
    cidade: Optional[str] = None
    # Se veio de um botão "Candidatar-se" numa vaga específica, a candidatura
    # já é registrada no mesmo request do cadastro.
    vaga_id: Optional[int] = None


class CandidatoLogin(BaseModel):
    # Aceita e-mail ou CPF.
    identificador: str
    senha: str
    vaga_id: Optional[int] = None


class CandidatoOut(BaseModel):
    id: int
    nome: str
    email: str
    cpf: str
    criado_em: datetime

    class Config:
        from_attributes = True


class CandidatoAuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    nome: str
    candidatura_registrada: bool = False
    ja_candidatado: bool = False


class CandidaturaCreate(BaseModel):
    vaga_id: int


class CandidaturaOut(BaseModel):
    id: int
    vaga_id: int
    status: str
    criado_em: datetime

    class Config:
        from_attributes = True
