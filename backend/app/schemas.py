from datetime import datetime
from typing import Dict, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from .cargos_aderentes import normalizar_cargos_aderentes


class VagaBase(BaseModel):
    titulo: str
    perfil_vaga_id: Optional[int] = None
    area: str
    quantidade: int = 1
    motivo_contratacao: str = "Aumento de quadro"
    justificativa: Optional[str] = None

    tipo_contrato: str = "CLT"
    regime_trabalho: str = "Efetivo"
    ambiente_trabalho: str = "Presencial"
    localizacao: str = "Boituva - SP"
    horario_trabalho: str = "A combinar"

    salario_minimo: Optional[float] = None
    salario_maximo: Optional[float] = None
    exibir_salario: bool = True

    descricao: str
    requisitos_indispensaveis: str = ""
    requisitos_desejaveis: Optional[str] = None
    peso_indispensaveis: float = 40
    peso_desejaveis: float = 20
    peso_formacao: float = 15
    peso_experiencia: float = 15
    peso_localizacao: float = 10
    nota_minima_iaap: int = 55
    pesos_iaap_personalizados: bool = False
    requisitos_eliminatorios: Optional[str] = None
    # Lista de benefícios como string separada por vírgula (ex.: "Vale transporte,Vale alimentação").
    beneficios: Optional[str] = None

    status: str = "rascunho"


class VagaCreate(VagaBase):
    # Metadado transitório: identifica a ação de clonagem, mas só vira
    # vaga_origem_id persistido quando a origem já está encerrada.
    vaga_clonada_de_id: Optional[int] = None


class VagaCloneOut(VagaBase):
    """Dados para preencher uma nova vaga sem persistir a clonagem."""

    vaga_clonada_de_id: int


class VagaUpdate(BaseModel):
    titulo: Optional[str] = None
    perfil_vaga_id: Optional[int] = None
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
    peso_indispensaveis: Optional[float] = None
    peso_desejaveis: Optional[float] = None
    peso_formacao: Optional[float] = None
    peso_experiencia: Optional[float] = None
    peso_localizacao: Optional[float] = None
    nota_minima_iaap: Optional[int] = None
    pesos_iaap_personalizados: Optional[bool] = None
    requisitos_eliminatorios: Optional[str] = None
    beneficios: Optional[str] = None
    status: Optional[str] = None


class VagaOut(VagaBase):
    id: int
    codigo: Optional[str] = None
    vaga_origem_id: Optional[int] = None
    criado_em: datetime
    publicado_em: Optional[datetime] = None
    atualizado_em: Optional[datetime] = None
    visualizacoes: int = 0
    total_candidatos: int = 0
    # Retornado somente após criar uma vaga. A seleção efetiva é uma ação
    # separada e explícita do recrutador.
    candidatos_reaproveitados: int = 0
    candidatos_reaproveitaveis: list[dict] = []
    # Preenchido ao publicar: combina reaproveitamento histórico com perfis
    # recuperados pelos cargos aderentes do Banco de Talentos.
    candidatos_sugeridos: list[dict] = []
    quantidade_preenchida: int = 0
    quantidade_disponivel: int = 0
    avaliacao_iaap_versao: int = 1

    class Config:
        from_attributes = True


class CandidatoReaproveitavelOut(BaseModel):
    candidatura_origem_id: int
    candidato_id: int
    nome: str
    email: Optional[str] = None
    status_origem: str
    vaga_origem_id: int
    vaga_origem_titulo: str
    vaga_origem_codigo: Optional[str] = None


class ReaproveitarCandidaturasInput(BaseModel):
    candidaturas_origem_ids: list[int] = Field(default_factory=list)
    candidato_ids: list[int] = Field(default_factory=list)


class ReaproveitamentoResultadoOut(BaseModel):
    candidatos_reaproveitados: int


class PerfilVagaBase(BaseModel):
    titulo: str
    area: str
    descricao: str
    requisitos_indispensaveis: Optional[str] = ""
    requisitos_desejaveis: Optional[str] = None
    peso_indispensaveis: float = 40
    peso_desejaveis: float = 20
    peso_formacao: float = 15
    peso_experiencia: float = 15
    peso_localizacao: float = 10
    nota_minima_iaap: int = 55
    requisitos_eliminatorios: Optional[str] = None


class PerfilVagaCreate(PerfilVagaBase):
    pass


class PerfilVagaUpdate(BaseModel):
    titulo: Optional[str] = None
    area: Optional[str] = None
    descricao: Optional[str] = None
    requisitos_indispensaveis: Optional[str] = None
    requisitos_desejaveis: Optional[str] = None
    peso_indispensaveis: Optional[float] = None
    peso_desejaveis: Optional[float] = None
    peso_formacao: Optional[float] = None
    peso_experiencia: Optional[float] = None
    peso_localizacao: Optional[float] = None
    nota_minima_iaap: Optional[int] = None
    requisitos_eliminatorios: Optional[str] = None


class PerfilVagaOut(PerfilVagaBase):
    id: int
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
    permissoes: Dict[str, str] = {}


class RecrutadorOut(BaseModel):
    id: int
    nome: str
    email: str
    login: Optional[str] = None
    perfil: str
    ativo: bool
    criado_em: datetime
    permissoes: Dict[str, str] = {}
    # Último login (Auditoria). A sessão expira em JWT_EXP_MINUTES (8 h), então
    # quem usa o sistema faz login ao menos uma vez por dia.
    ultimo_acesso: Optional[datetime] = None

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


class PerfilAcessoBase(BaseModel):
    nome: str
    permissoes: Dict[str, str] = {}


class PerfilAcessoCreate(PerfilAcessoBase):
    pass


class PerfilAcessoUpdate(BaseModel):
    nome: Optional[str] = None
    permissoes: Optional[Dict[str, str]] = None


class PerfilAcessoOut(PerfilAcessoBase):
    id: int
    codigo: str
    criado_em: datetime


class CandidatoOut(BaseModel):
    id: int
    nome: str
    email: Optional[str] = None
    cpf: Optional[str] = None
    estado_civil: Optional[str] = None
    formacao: Optional[str] = None
    ultimo_cargo: Optional[str] = None
    cargos_aderentes: list[str] = Field(default_factory=list)
    pcd: Optional[str] = None
    possui_filhos: Optional[str] = None
    pretensao_salarial: Optional[str] = None
    ultima_empresa: Optional[str] = None
    ultimo_salario: Optional[str] = None
    curriculo_nome_original: Optional[str] = None
    criado_em: datetime

    @field_validator("cargos_aderentes", mode="before")
    @classmethod
    def validar_cargos_aderentes(cls, valor):
        return normalizar_cargos_aderentes(valor)

    class Config:
        from_attributes = True


class CandidatoUpdate(BaseModel):
    nome: str
    email: Optional[str] = None
    cpf: Optional[str] = None
    genero: Optional[str] = None
    pais: Optional[str] = None
    nascimento: Optional[str] = None
    telefone: Optional[str] = None
    cep: Optional[str] = None
    estado: Optional[str] = None
    cidade: Optional[str] = None
    estado_civil: Optional[str] = None
    formacao: Optional[str] = None
    ultimo_cargo: Optional[str] = None
    pcd: Optional[str] = None
    possui_filhos: Optional[str] = None
    pretensao_salarial: Optional[str] = None
    ultima_empresa: Optional[str] = None
    ultimo_salario: Optional[str] = None


class InscricaoVagaInput(BaseModel):
    vaga_id: int


class SugestoesVagasAdicionarInput(BaseModel):
    vaga_ids: list[int]


class CandidaturaHistoricoOut(BaseModel):
    status: str
    alterado_em: datetime
    alterado_por: Optional[str] = None
    observacao: Optional[str] = None
    # Identifica de forma estruturada a movimentação que aplicou o marcador,
    # sem obrigar a interface a interpretar o texto livre da observação.
    black_flag_desistente: bool = False

    class Config:
        from_attributes = True


class CandidaturaObservacaoCreate(BaseModel):
    observacao: str = Field(min_length=1, max_length=2000)


class ProcessoSeletivoOut(BaseModel):
    candidatura_id: int
    vaga_id: int
    vaga_titulo: str
    vaga_area: str
    status_atual: str
    historico: list[CandidaturaHistoricoOut] = []
    analise_aderencia_veredito: Optional[str] = None
    analise_aderencia_pontuacao: Optional[int] = None
    analise_aderencia_desatualizada: bool = False
    # Estado persistido do trabalho IAAP ativo, quando existir.
    analise_iaap_status: Optional[str] = None
    motivo_reprovacao: Optional[str] = None
    tipo_reprovacao: Optional[str] = None
    observacao_analise: Optional[str] = None


class CandidatoBancoOut(BaseModel):
    id: int
    nome: str
    telefone: Optional[str] = None
    email: Optional[str] = None
    cpf: Optional[str] = None
    genero: Optional[str] = None
    pais: Optional[str] = None
    nascimento: Optional[str] = None
    cep: Optional[str] = None
    estado: Optional[str] = None
    cidade: Optional[str] = None
    estado_civil: Optional[str] = None
    formacao: Optional[str] = None
    ultimo_cargo: Optional[str] = None
    cargos_aderentes: list[str] = Field(default_factory=list)
    pcd: Optional[str] = None
    possui_filhos: Optional[str] = None
    pretensao_salarial: Optional[str] = None
    ultima_empresa: Optional[str] = None
    ultimo_salario: Optional[str] = None
    criado_em: datetime
    tem_curriculo: bool = False
    curriculo_nome_original: Optional[str] = None
    origem: Optional[str] = None  # site | importacao | email | lote | talent_iaap (NULL = cadastro antigo)
    revisao_pendente: bool = False
    linkedin_url: Optional[str] = None
    # Perfil externo da Talent IAAP sem o consentimento do cadastro pelo site.
    prospectado: bool = False
    melhor_aderencia_iaap_pontuacao: Optional[int] = None
    melhor_aderencia_iaap_veredito: Optional[str] = None
    melhor_aderencia_iaap_vaga_titulo: Optional[str] = None
    melhor_aderencia_iaap_em: Optional[datetime] = None
    processos: list[ProcessoSeletivoOut] = []

    @field_validator("cargos_aderentes", mode="before")
    @classmethod
    def validar_cargos_aderentes(cls, valor):
        return normalizar_cargos_aderentes(valor)


class FiltrosBuscaTalentos(BaseModel):
    """Critérios da busca inteligente (ver app/busca_talentos.py): valores do
    mesmo critério são alternativas; critérios diferentes se somam."""
    empresas: list[str] = Field(default_factory=list)
    cargos: list[str] = Field(default_factory=list)
    cidades: list[str] = Field(default_factory=list)
    estados: list[str] = Field(default_factory=list)
    formacao: list[str] = Field(default_factory=list)
    termos: list[str] = Field(default_factory=list)


class BuscaTalentosInput(BaseModel):
    # Texto livre interpretado pela IAAP, ou filtros já revisados no painel
    # (quando presentes, a IA não é chamada).
    consulta: Optional[str] = Field(default=None, max_length=3000)
    filtros: Optional[FiltrosBuscaTalentos] = None


class EvidenciaBuscaOut(BaseModel):
    criterio: str
    valor: str
    forca: str  # "forte" (dado estruturado) | "fraca" (menção no currículo)
    trecho: str


class ResultadoBuscaTalentosOut(BaseModel):
    candidato: CandidatoBancoOut
    pontuacao: int
    evidencias: list[EvidenciaBuscaOut]


class BuscaTalentosOut(BaseModel):
    filtros: FiltrosBuscaTalentos
    pontuacao_maxima: int
    resultados: list[ResultadoBuscaTalentosOut]
    # Candidatos com currículo cujas experiências ainda não foram extraídas —
    # para eles a busca por empresa se apoia só no texto do currículo.
    nao_indexados: int


class CandidatoAuthResponse(BaseModel):
    nome: str
    candidatura_registrada: bool = False
    ja_candidatado: bool = False
    # None = nenhum currículo foi enviado neste request; True/False = foi
    # enviado e se conseguimos salvá-lo de fato.
    curriculo_recebido: Optional[bool] = None


class CandidaturaUpdate(BaseModel):
    status: str
    # Obrigatória quando a movimentação retorna a candidatura para uma etapa
    # anterior do funil (o limite de retorno é "Analisados").
    justificativa_regressao: Optional[str] = None
    # Obrigatório quando status="reprovado" (ver routers/candidaturas.py).
    motivo_reprovacao: Optional[str] = None
    # Obrigatório quando status="reprovado" e validado contra o catálogo
    # global administrado na tela Configurações.
    tipo_reprovacao: Optional[str] = None
    # Opcional quando status="analisados" (ver routers/candidaturas.py).
    observacao_analise: Optional[str] = None
    # Opcional quando status="banco_talentos"; fica registrada no histórico
    # da candidatura para documentar o motivo da movimentação manual.
    observacao_banco_talentos: Optional[str] = None
    # Marcador persistente e opcional aplicado ao candidato quando ele é
    # enviado manualmente ao Banco de Talentos por desistência.
    black_flag_desistente: bool = False
    # Opcional na transição proposta → aprovado; fica vinculada à etapa
    # "Proposta" no histórico do candidato.
    observacao_proposta: Optional[str] = None
    # Obrigatórios quando status="entrevista" (criam a primeira Entrevista da
    # candidatura junto com a transição — ver routers/candidaturas.py).
    entrevista_data_hora: Optional[datetime] = None
    entrevista_entrevistador: Optional[str] = None
    entrevista_modalidade: Optional[str] = None
    entrevista_local_ou_link: Optional[str] = None
    # Integração com o Outlook (ver app/outlook_agenda.py). Sem a lista, vale
    # a lista padrão de participantes definida pelo admin em Configurações.
    entrevista_enviar_outlook: bool = True
    entrevista_participantes: Optional[list[str]] = None


class CandidaturaOut(BaseModel):
    id: int
    vaga_id: int
    status: str
    criado_em: datetime
    ultima_atualizacao_em: Optional[datetime] = None
    candidato_id: Optional[int] = None
    candidato_nome: Optional[str] = None
    candidato_email: Optional[str] = None
    candidato_telefone: Optional[str] = None
    tem_curriculo: bool = False
    curriculo_nome_original: Optional[str] = None
    # "sim" quando o candidato já trabalhou na Arqplast (ver passagem_empresa.py).
    candidato_passagem_empresa: Optional[str] = None
    candidato_passagem_empresa_trecho: Optional[str] = None
    candidato_black_flag_desistente: bool = False
    # Usado pelo Pipeline para oferecer uma nova entrevista somente depois
    # que ao menos uma entrevista anterior foi concluída sem avanço de etapa.
    tem_entrevista_realizada: bool = False
    analise_aderencia_veredito: Optional[str] = None
    analise_aderencia_pontuacao: Optional[int] = None
    analise_aderencia_desatualizada: bool = False
    # Estado do trabalho IAAP ainda em execução. A listagem do Pipeline
    # preenche este campo para que o indicador sobreviva a recargas da tela.
    analise_iaap_status: Optional[str] = None
    motivo_reprovacao: Optional[str] = None
    tipo_reprovacao: Optional[str] = None
    observacao_analise: Optional[str] = None

    class Config:
        from_attributes = True


class EntrevistaCreate(BaseModel):
    candidatura_id: int
    data_hora: datetime
    entrevistador: str
    modalidade: str
    local_ou_link: Optional[str] = None
    # Integração com o Outlook (ver app/outlook_agenda.py). Sem a lista, vale
    # a lista padrão de participantes definida pelo admin em Configurações.
    enviar_outlook: bool = True
    participantes: Optional[list[str]] = None


class EntrevistaUpdate(BaseModel):
    data_hora: Optional[datetime] = None
    entrevistador: Optional[str] = None
    modalidade: Optional[str] = None
    local_ou_link: Optional[str] = None
    # Quando informada, substitui a lista de convidados do evento no Outlook.
    participantes: Optional[list[str]] = None


class EntrevistaStatusUpdate(BaseModel):
    status: str
    # Só considerado quando status="realizada" — pede confirmação explícita
    # antes de avançar a candidatura para "proposta" (ver routers/entrevistas.py).
    avancar_pipeline: bool = False
    # Só considerado quando status="realizada" — reprova o candidato direto a
    # partir do resultado da entrevista, pulando a etapa "Proposta".
    reprovar: bool = False
    # Obrigatório quando reprovar=True (ver routers/entrevistas.py).
    motivo_reprovacao: Optional[str] = None
    tipo_reprovacao: Optional[str] = None
    # Observações do recrutador sobre a entrevista (opcional).
    anotacoes: Optional[str] = None


class ParecerEntrevistaCreate(BaseModel):
    anotacoes: str


class EntrevistaOut(BaseModel):
    id: int
    candidatura_id: int
    data_hora: datetime
    entrevistador: str
    modalidade: str
    local_ou_link: Optional[str] = None
    status: str
    anotacoes: Optional[str] = None
    criado_em: datetime
    # Dados do candidato/vaga juntados na consulta — evita o front ter que
    # cruzar com outras telas só para saber quem/qual vaga é a entrevista.
    candidato_id: Optional[int] = None
    candidato_nome: Optional[str] = None
    vaga_id: Optional[int] = None
    vaga_titulo: Optional[str] = None
    outlook_status: str = "nao_enviado"
    outlook_organizador: Optional[str] = None
    outlook_participantes: list[str] = []
    outlook_link_teams: Optional[str] = None
    outlook_erro: Optional[str] = None
    outlook_sincronizado_em: Optional[datetime] = None
    roteiro_status: str = "nao_gerado"
    parecer_status: str = "nao_gerado"

    class Config:
        from_attributes = True


class HeadcountOrganogramaBase(BaseModel):
    nome: str
    unidade: str = "TODAS"
    descricao: Optional[str] = None


class HeadcountOrganogramaCreate(HeadcountOrganogramaBase):
    pass


class HeadcountOrganogramaUpdate(BaseModel):
    nome: Optional[str] = None
    unidade: Optional[str] = None
    descricao: Optional[str] = None


class HeadcountOrganogramaOut(HeadcountOrganogramaBase):
    id: int
    criado_em: datetime
    atualizado_em: Optional[datetime] = None
    total_nos: int = 0
    total_colaboradores: int = 0

    class Config:
        from_attributes = True


class HeadcountNoCreate(BaseModel):
    tipo: str
    nome: str
    parent_id: Optional[int] = None
    email: Optional[str] = None
    matricula: Optional[str] = None
    observacoes: Optional[str] = None
    cor: str = "branco"
    posicao_x: float = 40
    posicao_y: float = 40


class HeadcountNoUpdate(BaseModel):
    nome: Optional[str] = None
    parent_id: Optional[int] = None
    email: Optional[str] = None
    matricula: Optional[str] = None
    observacoes: Optional[str] = None
    cor: Optional[str] = None
    posicao_x: Optional[float] = None
    posicao_y: Optional[float] = None


class HeadcountColaboradorComCargoCreate(BaseModel):
    nome: str
    email: Optional[str] = None
    matricula: Optional[str] = None
    observacoes: Optional[str] = None
    cargo_id: Optional[int] = None
    novo_cargo_nome: Optional[str] = None
    novo_cargo_parent_id: Optional[int] = None
    cargo_posicao_x: float = 40
    cargo_posicao_y: float = 40


class HeadcountNoOut(HeadcountNoCreate):
    id: int
    organograma_id: int
    criado_em: datetime
    atualizado_em: Optional[datetime] = None

    class Config:
        from_attributes = True


class HeadcountBuscaOut(HeadcountNoOut):
    organograma_nome: str
    unidade: str
    caminho: list[str] = Field(default_factory=list)


class TipoReprovacaoCreate(BaseModel):
    nome: str = Field(min_length=1, max_length=120)


class AgendaOutlookConfigOut(BaseModel):
    habilitada: bool
    disponivel: bool
    participantes_padrao: list[str]
    dominios_permitidos: list[str]
    duracao_padrao_min: int
    convites_redirecionados_para: Optional[str] = None


class AgendaOutlookHabilitadaUpdate(BaseModel):
    habilitada: bool


class EmailCurriculosConfigIn(BaseModel):
    habilitado: bool = False
    caixa: str = Field(default="", max_length=200)
    pasta: str = Field(default="", max_length=200)
    intervalo_min: int = 15


class EmailCurriculosConfigOut(BaseModel):
    habilitado: bool
    caixa: str
    pasta: str
    intervalo_min: int
    intervalos_permitidos: list[int]
    credenciais_configuradas: bool
    ultima_execucao: Optional[datetime] = None
    ultimo_resultado: Optional[dict] = None


class EmailCurriculosTesteIn(BaseModel):
    caixa: str = Field(max_length=200)
    pasta: str = Field(max_length=200)


class EmailImportacaoOut(BaseModel):
    id: int
    recebido_em: Optional[datetime] = None
    remetente: Optional[str] = None
    assunto: Optional[str] = None
    anexo_nome: str
    status: str
    candidato_id: Optional[int] = None
    candidato_nome: Optional[str] = None
    erro: Optional[str] = None
    tentativas: int
    processado_em: datetime


class ParticipantesPadraoUpdate(BaseModel):
    participantes: list[str] = Field(default_factory=list, max_length=50)


class BackupOut(BaseModel):
    nome: str
    tamanho_bytes: int
    criado_em: datetime


class RestaurarBackupInput(BaseModel):
    nome_arquivo: str
    # Frase de confirmação digitada pelo admin — checada de novo aqui (não só
    # no front) porque essa ação substitui TODOS os dados do sistema.
    confirmacao: str


# ---- Talent IAAP (app/talent_iaap.py) ----

class FiltrosTalentIAAP(BaseModel):
    """Critérios da busca externa: valores do mesmo critério são
    alternativas. `descricao_busca` é a frase enviada à Exa."""
    cargos: list[str] = Field(default_factory=list)
    cidades: list[str] = Field(default_factory=list)
    estados: list[str] = Field(default_factory=list)
    setores: list[str] = Field(default_factory=list)
    empresas: list[str] = Field(default_factory=list)
    formacao: list[str] = Field(default_factory=list)
    competencias: list[str] = Field(default_factory=list)
    anos_experiencia_min: Optional[int] = None
    descricao_busca: str = ""


class BuscaTalentIAAPInput(BaseModel):
    # Texto livre interpretado pela IAAP, ou critérios já revisados no
    # painel (quando presentes, a IA não é chamada).
    consulta: Optional[str] = Field(default=None, max_length=3000)
    filtros: Optional[FiltrosTalentIAAP] = None
    # "exa" (busca semântica, padrão) e/ou "icypeas" (cargos + cidades, para
    # "buscar mais").
    fontes: list[str] = Field(default_factory=lambda: ["exa"])
    quantidade: int = Field(default=10, ge=1, le=25)
    # "Buscar mais": continua uma busca do histórico — os perfis novos se
    # juntam aos anteriores, o custo se soma ao da mesma busca e a Icypeas
    # segue da página guardada no servidor (o token dela passa de 18 mil
    # caracteres, então não trafega pelo navegador).
    busca_id: Optional[int] = None


class ExperienciaExternaOut(BaseModel):
    cargo: Optional[str] = None
    empresa: Optional[str] = None
    local: Optional[str] = None
    inicio: Optional[str] = None
    fim: Optional[str] = None


class FormacaoExternaOut(BaseModel):
    curso: Optional[str] = None
    instituicao: Optional[str] = None
    inicio: Optional[str] = None
    fim: Optional[str] = None


class ContatoExternoOut(BaseModel):
    """Buscado sob demanda (cobrado) e guardado no perfil da busca; apagado
    junto com os perfis no prazo de retenção."""
    email: Optional[str] = None
    email_status: Optional[str] = None  # verificado | invalido | nao_verificado | nao_encontrado | acima_do_teto
    email_status_bruto: Optional[str] = None  # o que o verificador respondeu (valid, catch_all...)
    email_buscado_em: Optional[datetime] = None
    telefone: Optional[str] = None
    telefone_tipo: Optional[str] = None
    telefone_status: Optional[str] = None  # encontrado | nao_encontrado | acima_do_teto
    telefone_buscado_em: Optional[datetime] = None


class PerfilExternoOut(BaseModel):
    fonte: str
    id_externo: Optional[str] = None
    nome: str
    cargo_atual: Optional[str] = None
    empresa_atual: Optional[str] = None
    localizacao: Optional[str] = None
    linkedin_url: Optional[str] = None
    foto_url: Optional[str] = None
    resumo: Optional[str] = None
    setor_empresa: Optional[str] = None
    experiencias: list[ExperienciaExternaOut] = Field(default_factory=list)
    formacao: list[FormacaoExternaOut] = Field(default_factory=list)
    contato: Optional[ContatoExternoOut] = None


class CriterioTalentOut(BaseModel):
    criterio: str
    status: str  # atende | parcial | sem_dado | nao_atende
    valor: str
    trecho: str


class CandidatoNoBancoOut(BaseModel):
    candidato_id: int
    nome: str
    # "confirmado" (mesmo LinkedIn) | "provavel" (nome + cidade/empresa) | "possivel" (só nome)
    confianca: str


class ResultadoTalentIAAPOut(BaseModel):
    perfil: PerfilExternoOut
    pontuacao: int
    classificacao: str  # alta | media | baixa
    criterios: list[CriterioTalentOut]
    no_banco: Optional[CandidatoNoBancoOut] = None


class BuscaTalentIAAPOut(BaseModel):
    busca_id: int
    filtros: FiltrosTalentIAAP
    descricao_usada: str
    fontes_usadas: list[str]
    resultados: list[ResultadoTalentIAAPOut]
    custo_usd: float  # desta chamada (0 ao reabrir do histórico)
    custo_total_usd: float  # da busca, somando os "buscar mais"
    avisos: list[str] = Field(default_factory=list)
    total_estimado_icypeas: Optional[int] = None
    mais_icypeas: bool = False  # há próxima página na busca ampliada
    expurgada: bool = False


class TalentBuscaResumoOut(BaseModel):
    id: int
    consulta: Optional[str] = None
    descricao_usada: str
    fontes: list[str]
    total_perfis: int
    custo_usd: float
    recrutador_nome: Optional[str] = None
    criado_em: datetime
    expurgada: bool


class StatusTalentIAAPOut(BaseModel):
    configurado: bool
    custo_maximo_usd: float
    gasto_mes_usd: float
    buscas_mes: int
    retencao_dias: int


class ImportarPerfilTalentInput(BaseModel):
    """Perfil escolhido de uma busca do histórico — os dados vêm do que o
    servidor guardou, nunca do navegador."""
    fonte: str
    id_externo: str = Field(max_length=2000)
    email: Optional[str] = Field(default=None, max_length=254)
    # Base legal (legítimo interesse): o recrutador confirma o uso para
    # oportunidade profissional e que informará a origem dos dados.
    confirmacao_lgpd: bool = False
    # Já existe alguém com o mesmo nome no Banco: o recrutador conferiu
    # que é outra pessoa.
    confirmar_homonimo: bool = False


class PerfilImportadoOut(BaseModel):
    candidato_id: int
    nome: str


class ContatoPerfilTalentInput(BaseModel):
    fonte: str
    id_externo: str = Field(max_length=2000)
    tipo: Literal["email", "telefone"]


class ContatoPerfilTalentOut(BaseModel):
    contato: ContatoExternoOut
    custo_usd: float  # desta chamada (0 quando já tinha sido buscado)
    custo_total_usd: float  # da busca
