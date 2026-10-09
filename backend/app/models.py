from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint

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
    perfil_vaga_id = Column(Integer, ForeignKey("perfis_vaga.id"), nullable=True, index=True)
    # Quando a vaga nasce de uma clonagem, registra a origem. Isso delimita
    # com precisão quais candidaturas encerradas podem ser reaproveitadas na
    # etapa assistida, inclusive para vagas antigas sem perfil vinculado.
    vaga_origem_id = Column(Integer, ForeignKey("vagas.id"), nullable=True, index=True)
    area = Column(String, nullable=False, index=True)
    # Quantidade TOTAL de posições originalmente abertas nesta vaga — editável
    # pelo recrutador, nunca decrementada automaticamente (ver
    # `quantidade_preenchida` e a propriedade `quantidade_disponivel` abaixo).
    quantidade = Column(Integer, nullable=False, default=1)
    # Posições já ocupadas por candidatos em "aprovado"/"em_admissao"/
    # "integracao" — incrementada ao aprovar, decrementada se um desses
    # candidatos for reprovado depois (a posição volta a ficar disponível).
    # Ver routers/candidaturas.py.
    quantidade_preenchida = Column(Integer, nullable=False, default=0)
    motivo_contratacao = Column(String, nullable=False, default="Aumento de quadro")
    justificativa = Column(String, nullable=True)

    tipo_contrato = Column(String, nullable=False, default="CLT")
    regime_trabalho = Column(String, nullable=False, default="Efetivo")
    ambiente_trabalho = Column(String, nullable=False, default="Presencial")
    localizacao = Column(String, nullable=False, default="Boituva - SP")
    horario_trabalho = Column(String, nullable=False, default="A combinar")

    salario_minimo = Column(Float, nullable=True)
    salario_maximo = Column(Float, nullable=True)
    exibir_salario = Column(Boolean, nullable=False, default=True)

    descricao = Column(String, nullable=False)
    requisitos_indispensaveis = Column(String, nullable=False, default="")
    requisitos_desejaveis = Column(String, nullable=True)
    # Régua de compatibilidade IAAP própria desta oportunidade. Quando a
    # vaga nasce de um perfil, estes valores são copiados (snapshot), para
    # que uma alteração futura no perfil não mude processos já abertos.
    peso_indispensaveis = Column(Float, nullable=False, default=40)
    peso_desejaveis = Column(Float, nullable=False, default=20)
    peso_formacao = Column(Float, nullable=False, default=15)
    peso_experiencia = Column(Float, nullable=False, default=15)
    peso_localizacao = Column(Float, nullable=False, default=10)
    nota_minima_iaap = Column(Integer, nullable=False, default=55)
    pesos_iaap_personalizados = Column(Boolean, nullable=False, default=False)
    requisitos_eliminatorios = Column(Text, nullable=True)
    avaliacao_iaap_versao = Column(Integer, nullable=False, default=1)
    # Lista separada por vírgula (ver serialização em routers/vagas.py) — o
    # documento sugere cadastro relacional próprio, mas para o volume atual
    # de opções fixas isso seria complexidade desnecessária.
    beneficios = Column(String, nullable=True)

    status = Column(String, nullable=False, default="rascunho", index=True)
    criado_em = Column(DateTime, default=datetime.utcnow)
    # Preenchido automaticamente na primeira vez que o status vira "publicada"
    # (ver routers/vagas.py) — não é reescrito em publicações seguintes.
    publicado_em = Column(DateTime, nullable=True)
    # Preenchido a cada PUT /api/vagas/{id} — nulo enquanto a vaga nunca foi
    # editada depois de criada.
    atualizado_em = Column(DateTime, nullable=True)
    # Incrementado a cada clique em "Candidatar-se" no site público (ver
    # POST /api/vagas/{id}/visualizar) — contador simples, sem deduplicação
    # por visitante/IP.
    visualizacoes = Column(Integer, nullable=False, default=0)

    @property
    def quantidade_disponivel(self) -> int:
        return max(self.quantidade - self.quantidade_preenchida, 0)


def gerar_codigo_vaga(vaga: Vaga) -> str:
    ano = (vaga.criado_em or datetime.utcnow()).year
    return f"VAG-{ano}-{vaga.id:06d}"


class PerfilVaga(Base):
    """Cadastro reaproveitável de cargo (título + descrição + requisitos
    padrão) para agilizar o preenchimento do formulário de abertura de vaga —
    ver seletor de perfil em `#vaga-titulo` no painel do recrutador."""

    __tablename__ = "perfis_vaga"

    id = Column(Integer, primary_key=True, index=True)
    titulo = Column(String, nullable=False, unique=True, index=True)
    area = Column(String, nullable=False, default="")
    descricao = Column(String, nullable=False)
    requisitos_indispensaveis = Column(String, nullable=True, default="")
    requisitos_desejaveis = Column(String, nullable=True)
    peso_indispensaveis = Column(Float, nullable=False, default=40)
    peso_desejaveis = Column(Float, nullable=False, default=20)
    peso_formacao = Column(Float, nullable=False, default=15)
    peso_experiencia = Column(Float, nullable=False, default=15)
    peso_localizacao = Column(Float, nullable=False, default=10)
    nota_minima_iaap = Column(Integer, nullable=False, default=55)
    requisitos_eliminatorios = Column(Text, nullable=True)
    criado_em = Column(DateTime, default=datetime.utcnow)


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


class PerfilAcesso(Base):
    """Perfil configurável atribuído por código a ``Recrutador.perfil``.
    Mantemos o código na tabela de recrutadores para não exigir migração na
    base existente; as permissões ficam serializadas em JSON neste cadastro.
    """

    __tablename__ = "perfis_acesso"

    id = Column(Integer, primary_key=True, index=True)
    codigo = Column(String, nullable=False, unique=True, index=True)
    nome = Column(String, nullable=False, unique=True)
    permissoes = Column(Text, nullable=False, default="{}")
    criado_em = Column(DateTime, default=datetime.utcnow)


class Candidato(Base):
    __tablename__ = "candidatos"

    id = Column(Integer, primary_key=True, index=True)
    nome = Column(String, nullable=False)
    # Vazio só em perfis externos importados pela Talent IAAP antes do
    # primeiro contato; único quando preenchido (Postgres e SQLite aceitam
    # vários NULL numa coluna única).
    email = Column(String, nullable=True, unique=True, index=True)
    # Obrigatório no cadastro público (o candidato se identifica formalmente);
    # opcional quando o candidato nasce de uma importação de currículo pelo
    # recrutador, que pode não trazer esse dado. Postgres permite múltiplos
    # NULL numa coluna única, então a unicidade continua garantida quando
    # preenchido.
    cpf = Column(String, nullable=True, unique=True, index=True)
    genero = Column(String, nullable=True)
    pais = Column(String, nullable=True)
    nascimento = Column(String, nullable=True)
    telefone = Column(String, nullable=True)
    cep = Column(String, nullable=True)
    estado = Column(String, nullable=True)
    cidade = Column(String, nullable=True)
    estado_civil = Column(String, nullable=True)
    formacao = Column(String, nullable=True)
    ultimo_cargo = Column(String, nullable=True)
    # Sugestões profissionais extraídas do currículo. JSON textual mantém a
    # solução compatível com o schema atual e permite até cinco badges.
    cargos_aderentes = Column(Text, nullable=True)
    # Campos opcionais preenchidos pelo formulário público ou pela revisão da
    # importação de currículo (nunca obrigatórios).
    pcd = Column(String, nullable=True)
    possui_filhos = Column(String, nullable=True)
    pretensao_salarial = Column(String, nullable=True)
    ultima_empresa = Column(String, nullable=True)
    ultimo_salario = Column(String, nullable=True)
    # Currículo anexado no formulário de candidatura (opcional). `curriculo_arquivo`
    # é o nome do arquivo salvo em disco (backend/storage/curriculos/), já
    # renomeado para evitar colisão; `curriculo_nome_original` é o nome exibido
    # ao recrutador.
    curriculo_arquivo = Column(String, nullable=True)
    curriculo_nome_original = Column(String, nullable=True)
    # Se o currículo/última empresa indicam que o candidato já trabalhou na
    # Arqplast (ver app/passagem_empresa.py): None = ainda não verificado,
    # "sim" ou "nao". O trecho é a evidência exibida no alerta do Pipeline.
    passagem_empresa = Column(String, nullable=True)
    passagem_empresa_trecho = Column(String, nullable=True)
    # Índice da busca inteligente do Banco de Talentos (ver
    # app/perfil_profissional.py): texto do currículo já normalizado (sem
    # acento, minúsculo) e quando as experiências foram extraídas pela IAAP.
    # NULL em perfil_indexado_em = ainda não indexado (ou a IA falhou).
    curriculo_texto = Column(Text, nullable=True)
    perfil_indexado_em = Column(DateTime, nullable=True)
    # De onde veio o cadastro: "site" (formulário público), "importacao"
    # (painel), "email" (caixa de seleção, ver app/email_curriculos.py) ou
    # "lote" (importação em lote com o Claude, scripts/importar_lote_curriculos.py)
    # ou "talent_iaap" (perfil externo importado pela Talent IAAP).
    # NULL nos cadastros anteriores a este campo.
    origem = Column(String, nullable=True)
    # Perfil do LinkedIn já normalizado (talent_fontes.normalizar_linkedin,
    # ex.: "linkedin.com/in/fulano"): reconhece na Talent IAAP quem já está
    # no Banco de Talentos com mais segurança que só o nome.
    linkedin_url = Column(String, nullable=True, index=True)
    # Importado automaticamente por e-mail e ainda não conferido por um
    # recrutador; editar o cadastro ou "Marcar como revisado" limpa.
    revisao_pendente = Column(Boolean, nullable=False, default=False)
    # Marcador administrativo persistente: assinalado manualmente quando o
    # candidato desiste do processo e é enviado ao Banco de Talentos.
    black_flag_desistente = Column(Boolean, nullable=False, default=False)
    # Base auditável do consentimento LGPD obtido no formulário público.
    consentimento_privacidade_em = Column(DateTime, nullable=True)
    consentimento_privacidade_versao = Column(String, nullable=True)
    criado_em = Column(DateTime, default=datetime.utcnow)


# Modalidade e status de uma entrevista agendada — ver classe Entrevista.
MODALIDADES_ENTREVISTA_VALIDAS = ["presencial", "online", "telefone"]
STATUS_ENTREVISTA_VALIDOS = ["agendada", "realizada", "cancelada", "nao_compareceu"]

# Etapas do pipeline de contratação (tela "Pipeline de Contratações", Kanban
# por vaga). Ordem representa o fluxo esperado; "reprovado" e "banco_talentos"
# são terminais e podem ser alcançados a partir de qualquer etapa ativa (por
# arraste manual no Kanban ou, no caso de "banco_talentos", também
# automaticamente quando a vaga esgota as posições disponíveis — ver
# routers/candidaturas.py).
STATUS_CANDIDATURA_VALIDOS = [
    "inscritos",
    "analisados_iaap",
    "analisados",
    "entrevista",
    "proposta",
    "aprovado",
    "em_admissao",
    "integracao",
    "reprovado",
    "banco_talentos",
]


class Candidatura(Base):
    __tablename__ = "candidaturas"
    __table_args__ = (UniqueConstraint("candidato_id", "vaga_id", name="uq_candidatura_candidato_vaga"),)

    id = Column(Integer, primary_key=True, index=True)
    candidato_id = Column(Integer, ForeignKey("candidatos.id"), nullable=False, index=True)
    vaga_id = Column(Integer, ForeignKey("vagas.id"), nullable=False, index=True)
    status = Column(String, nullable=False, default="inscritos")
    criado_em = Column(DateTime, default=datetime.utcnow)
    # Análise de aderência do currículo x vaga, gerada pelo botão "Analisar
    # aderência com IAAP" — guardada para poder ser consultada depois sem
    # precisar rodar a IA de novo (ver routers/candidaturas.py).
    analise_aderencia_texto = Column(String, nullable=True)
    # Classificação derivada pelo backend da nota ponderada e dos requisitos
    # eliminatórios: "aderente" | "parcial" | "nao_aderente".
    analise_aderencia_veredito = Column(String, nullable=True)
    # Pontuação de 0 a 100 calculada pelo backend a partir das notas por
    # critério devolvidas pela IA e dos pesos da vaga.
    analise_aderencia_pontuacao = Column(Integer, nullable=True)
    analise_aderencia_em = Column(DateTime, nullable=True)
    # Snapshot auditável da régua e da versão usadas na última análise.
    analise_aderencia_configuracao = Column(Text, nullable=True)
    analise_aderencia_versao = Column(Integer, nullable=True)
    # Motivo informado pelo recrutador ao reprovar o candidato — obrigatório
    # nesse momento (ver routers/candidaturas.py) para ficar disponível no
    # Banco de Talentos caso o mesmo candidato apareça numa futura vaga.
    motivo_reprovacao = Column(String, nullable=True)
    # Classificação escolhida no catálogo global no momento da reprovação.
    # O nome fica salvo como snapshot para preservar o histórico mesmo que o
    # catálogo administrável seja alterado no futuro.
    tipo_reprovacao = Column(String, nullable=True)
    # Observação opcional do recrutador ao mover o candidato para "Analisados"
    # (ver routers/candidaturas.py) — não é obrigatória, ao contrário do
    # motivo de reprovação.
    observacao_analise = Column(String, nullable=True)


class CandidatoExperiencia(Base):
    """Experiência profissional extraída do currículo pela IAAP, base da busca
    por empresa/cargo do Banco de Talentos (app/busca_talentos.py)."""

    __tablename__ = "candidato_experiencias"

    id = Column(Integer, primary_key=True, index=True)
    candidato_id = Column(Integer, ForeignKey("candidatos.id", ondelete="CASCADE"), nullable=False, index=True)
    empresa = Column(String, nullable=False)
    empresa_normalizada = Column(String, nullable=False, index=True)
    cargo = Column(String, nullable=True)
    cidade = Column(String, nullable=True)
    inicio = Column(String, nullable=True)
    fim = Column(String, nullable=True)
    ordem = Column(Integer, nullable=False, default=0)


class Alerta(Base):
    """Aviso exibido no sino do cabeçalho do painel (app/alertas.py). Cada
    tipo tem a lista de perfis que o recebem (Configurações › Alertas); fica
    pendente até alguém que o recebe marcar como resolvido, ou até o sistema
    resolver sozinho quando o problema deixa de existir."""

    __tablename__ = "alertas"

    id = Column(Integer, primary_key=True, index=True)
    tipo = Column(String, nullable=False, index=True)
    titulo = Column(String, nullable=False)
    mensagem = Column(Text, nullable=False)
    candidato_id = Column(Integer, ForeignKey("candidatos.id", ondelete="SET NULL"), nullable=True, index=True)
    # JSON com os detalhes exibidos no sino (contato, motivo, vaga…).
    dados = Column(Text, nullable=True)
    # Identifica a ocorrência (ex.: "entrevista:12", "backup") para não repetir
    # um alerta ainda pendente e para resolvê-lo sozinho quando o problema some.
    chave = Column(String, nullable=True, index=True)
    status = Column(String, nullable=False, default="pendente", index=True)  # pendente | resolvido
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    resolvido_em = Column(DateTime, nullable=True)
    resolvido_por = Column(String, nullable=True)


class EmailImportacao(Base):
    """Um anexo (ou uma mensagem sem anexo válido) processado da caixa de
    seleção — histórico exibido em Configurações e base da idempotência
    (ver app/email_curriculos.py)."""

    __tablename__ = "email_importacoes"
    __table_args__ = (UniqueConstraint("message_id", "anexo_nome", name="uq_email_importacao_mensagem_anexo"),)

    id = Column(Integer, primary_key=True, index=True)
    message_id = Column(String, nullable=False, index=True)
    recebido_em = Column(DateTime, nullable=True)
    remetente = Column(String, nullable=True)
    assunto = Column(String, nullable=True)
    # "" quando o registro é da mensagem inteira (ex.: sem anexo válido).
    anexo_nome = Column(String, nullable=False, default="")
    # importado | atualizado | erro | ignorado
    status = Column(String, nullable=False)
    candidato_id = Column(Integer, ForeignKey("candidatos.id", ondelete="SET NULL"), nullable=True, index=True)
    erro = Column(Text, nullable=True)
    tentativas = Column(Integer, nullable=False, default=1)
    processado_em = Column(DateTime, default=datetime.utcnow, nullable=False)


class SugestaoVagaIAAP(Base):
    """Compatibilidade sugerida antes de existir uma candidatura."""

    __tablename__ = "sugestoes_vagas_iaap"
    __table_args__ = (UniqueConstraint("candidato_id", "vaga_id", name="uq_sugestao_iaap_candidato_vaga"),)

    id = Column(Integer, primary_key=True, index=True)
    candidato_id = Column(Integer, ForeignKey("candidatos.id"), nullable=False, index=True)
    vaga_id = Column(Integer, ForeignKey("vagas.id"), nullable=False, index=True)
    pontuacao = Column(Integer, nullable=False)
    justificativa = Column(Text, nullable=False)
    pontos_fortes = Column(Text, nullable=True)
    pontos_atencao = Column(Text, nullable=True)
    criterios_pontuacoes = Column(Text, nullable=True)
    configuracao_pesos = Column(Text, nullable=True)
    avaliacao_versao = Column(Integer, nullable=True)
    elegivel = Column(Boolean, nullable=False, default=True)
    motivos_eliminacao = Column(Text, nullable=True)
    status = Column(String, nullable=False, default="pendente", index=True)
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False)
    atualizado_em = Column(DateTime, nullable=True)


class AnaliseCompatibilidadeHistorico(Base):
    """Registro imutável de cada cálculo, inclusive reanálises."""

    __tablename__ = "analises_compatibilidade_historico"

    id = Column(Integer, primary_key=True, index=True)
    candidato_id = Column(Integer, ForeignKey("candidatos.id"), nullable=False, index=True)
    vaga_id = Column(Integer, ForeignKey("vagas.id"), nullable=False, index=True)
    candidatura_id = Column(Integer, ForeignKey("candidaturas.id"), nullable=True, index=True)
    origem = Column(String, nullable=False, index=True)  # triagem | pipeline
    configuracao = Column(Text, nullable=False)
    criterios_pontuacoes = Column(Text, nullable=False)
    pontuacao = Column(Integer, nullable=False)
    elegivel = Column(Boolean, nullable=False)
    veredito = Column(String, nullable=True)
    detalhes = Column(Text, nullable=True)
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)


class CandidaturaHistorico(Base):
    """Um registro por mudança de etapa de uma candidatura (data/hora +
    quem alterou) — a primeira entrada é criada junto com a própria
    candidatura, com status inicial "inscritos"."""

    __tablename__ = "candidaturas_historico"

    id = Column(Integer, primary_key=True, index=True)
    candidatura_id = Column(Integer, ForeignKey("candidaturas.id"), nullable=False, index=True)
    status = Column(String, nullable=False)
    alterado_em = Column(DateTime, default=datetime.utcnow)
    # Nome do recrutador que moveu a etapa; nulo quando o próprio candidato
    # gerou o registro inicial (candidatura recém-criada).
    alterado_por = Column(String, nullable=True)
    # Observação do recrutador registrada nesse momento específico do funil
    # (motivo da reprovação, observação da análise, anotações da entrevista
    # etc.) — ver registrar_historico em routers/candidaturas.py.
    observacao = Column(String, nullable=True)


class AuditoriaEvento(Base):
    """Trilha imutável de ações administrativas relevantes."""
    __tablename__ = "auditoria_eventos"

    id = Column(Integer, primary_key=True, index=True)
    acao = Column(String, nullable=False, index=True)
    entidade = Column(String, nullable=False, index=True)
    entidade_id = Column(Integer, nullable=True, index=True)
    descricao = Column(Text, nullable=False)
    responsavel = Column(String, nullable=True, index=True)
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)


class ConfiguracaoSistema(Base):
    """Configurações globais alteradas pelo admin no painel (chave → valor).
    Ex.: "ia.modo_llm" — o modelo que a IAAP usa para todos os usuários."""

    __tablename__ = "configuracoes_sistema"

    chave = Column(String, primary_key=True)
    valor = Column(String, nullable=False)
    atualizado_em = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    atualizado_por = Column(String, nullable=True)


class ExecucaoLLM(Base):
    """Rastreabilidade técnica de cada geração feita pela camada IAAP."""

    __tablename__ = "execucoes_llm"
    id = Column(Integer, primary_key=True, index=True)
    tarefa = Column(String, nullable=False, index=True)
    modo_solicitado = Column(String, nullable=False)
    provedor_usado = Column(String, nullable=True, index=True)
    modelo_usado = Column(String, nullable=True)
    fallback_utilizado = Column(Boolean, nullable=False, default=False)
    sucesso = Column(Boolean, nullable=False, default=False, index=True)
    erro = Column(Text, nullable=True)
    duracao_ms = Column(Integer, nullable=True)
    # Hash do código que monta o prompt (llm_gateway.hash_prompt): separa
    # execuções de prompts diferentes mesmo se alguém esquecer de subir a versão.
    prompt_hash = Column(String(12), nullable=True, index=True)
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)


class AnaliseIAAPJob(Base):
    """Fila persistente de análises IAAP. O trabalho sobrevive ao navegador
    ser fechado e é retomado após reinício da API."""
    __tablename__ = "analises_iaap_jobs"
    id = Column(Integer, primary_key=True, index=True)
    candidatura_id = Column(Integer, ForeignKey("candidaturas.id"), nullable=False, index=True)
    status = Column(String, nullable=False, default="pendente", index=True)
    forcar = Column(Boolean, nullable=False, default=False)
    solicitado_por = Column(String, nullable=True)
    modo_llm = Column(String, nullable=False, default="automatico")
    provedor_usado = Column(String, nullable=True)
    modelo_usado = Column(String, nullable=True)
    fallback_utilizado = Column(Boolean, nullable=False, default=False)
    erro = Column(String, nullable=True)
    criado_em = Column(DateTime, default=datetime.utcnow)
    iniciado_em = Column(DateTime, nullable=True)
    concluido_em = Column(DateTime, nullable=True)


class Entrevista(Base):
    """Agendamento de entrevista para uma candidatura — uma candidatura pode
    ter várias (ex.: 1ª fase com RH, 2ª fase técnica). A primeira é criada
    junto com a transição da candidatura para "entrevista" (ver
    routers/candidaturas.py); entrevistas seguintes são adicionadas à parte
    pela tela Agenda de Entrevistas (ver routers/entrevistas.py)."""

    __tablename__ = "entrevistas"

    id = Column(Integer, primary_key=True, index=True)
    candidatura_id = Column(Integer, ForeignKey("candidaturas.id"), nullable=False, index=True)
    data_hora = Column(DateTime, nullable=False)
    entrevistador = Column(String, nullable=False)
    modalidade = Column(String, nullable=False)
    local_ou_link = Column(String, nullable=True)
    # "agendada" | "realizada" | "cancelada" | "nao_compareceu" — realizada
    # pode (a pedido do recrutador) avançar a candidatura para "proposta";
    # cancelada/nao_compareceu devolve a candidatura para "analisados" se ela
    # ainda estiver em "entrevista" (ver routers/entrevistas.py).
    status = Column(String, nullable=False, default="agendada")
    # Observações do recrutador sobre a entrevista, preenchidas ao marcar
    # como "realizada" (ver routers/entrevistas.py).
    anotacoes = Column(String, nullable=True)
    criado_em = Column(DateTime, default=datetime.utcnow)
    atualizado_em = Column(DateTime, nullable=True)
    # Integração com o Outlook (ver app/outlook_agenda.py). O evento vive na
    # agenda do organizador (recrutador que agendou), por isso ele é guardado
    # junto com o ID: reagendar/cancelar sempre age na mesma caixa.
    # outlook_status: "nao_enviado" | "pendente" | "sincronizado" | "erro" | "cancelado"
    outlook_status = Column(String, nullable=False, default="nao_enviado")
    outlook_event_id = Column(String, nullable=True)
    outlook_organizador = Column(String, nullable=True)
    # Lista JSON dos e-mails convidados (sem o organizador).
    outlook_participantes = Column(Text, nullable=True)
    outlook_link_teams = Column(String, nullable=True)
    outlook_erro = Column(Text, nullable=True)
    outlook_sincronizado_em = Column(DateTime, nullable=True)
    # Roteiro de perguntas gerado pela IAAP a partir da análise de aderência
    # (ver routers/entrevistas.py). O próprio roteiro_status serve de fila:
    # "nao_gerado" | "pendente" | "processando" | "concluido" | "erro".
    roteiro_iaap = Column(Text, nullable=True)
    roteiro_status = Column(String, nullable=False, default="nao_gerado", index=True)
    roteiro_erro = Column(Text, nullable=True)
    roteiro_solicitado_por = Column(String, nullable=True)
    roteiro_gerado_em = Column(DateTime, nullable=True)
    roteiro_modo_llm = Column(String, nullable=True)
    roteiro_provedor = Column(String, nullable=True)
    roteiro_modelo = Column(String, nullable=True)
    # analise_aderencia_em da candidatura usada no roteiro: se a análise for
    # refeita depois, o roteiro aparece como desatualizado.
    roteiro_analise_em = Column(DateTime, nullable=True)
    # Parecer padronizado gerado pela IAAP a partir das anotações brutas do
    # recrutador. ``parecer_anotacoes`` congela o texto usado na geração e
    # permite avisar quando o campo foi alterado depois.
    parecer_iaap = Column(Text, nullable=True)
    parecer_anotacoes = Column(Text, nullable=True)
    parecer_status = Column(String, nullable=False, default="nao_gerado", index=True)
    parecer_erro = Column(Text, nullable=True)
    parecer_solicitado_por = Column(String, nullable=True)
    parecer_gerado_em = Column(DateTime, nullable=True)
    parecer_modo_llm = Column(String, nullable=True)
    parecer_provedor = Column(String, nullable=True)
    parecer_modelo = Column(String, nullable=True)


class HeadcountOrganograma(Base):
    __tablename__ = "headcount_organogramas"

    id = Column(Integer, primary_key=True, index=True)
    nome = Column(String, nullable=False)
    # Mantido por compatibilidade com bases anteriores. As unidades ARQ1/ARQ2
    # agora são nós do organograma; novos registros usam "TODAS" aqui.
    unidade = Column(String, nullable=False, default="TODAS", index=True)
    descricao = Column(Text, nullable=True)
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False)
    atualizado_em = Column(DateTime, nullable=True)


class HeadcountNo(Base):
    __tablename__ = "headcount_nos"

    id = Column(Integer, primary_key=True, index=True)
    organograma_id = Column(Integer, ForeignKey("headcount_organogramas.id", ondelete="CASCADE"), nullable=False, index=True)
    parent_id = Column(Integer, ForeignKey("headcount_nos.id", ondelete="SET NULL"), nullable=True, index=True)
    tipo = Column(String, nullable=False, index=True)  # unidade | departamento | setor | cargo | colaborador
    nome = Column(String, nullable=False, index=True)
    email = Column(String, nullable=True, index=True)
    matricula = Column(String, nullable=True, index=True)
    observacoes = Column(Text, nullable=True)
    cor = Column(String, nullable=False, default="branco")  # branco | azul | azul_claro | verde
    posicao_x = Column(Float, nullable=False, default=40)
    posicao_y = Column(Float, nullable=False, default=40)
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False)
    atualizado_em = Column(DateTime, nullable=True)


class TalentBusca(Base):
    """Histórico da Talent IAAP: cada busca externa paga (e os "buscar mais"
    que a continuaram), para reabrir sem pagar de novo e acompanhar o gasto.
    `resultados` guarda os perfis externos — dados de pessoas que não se
    candidataram — e é apagado após TALENT_RETENCAO_DIAS (LGPD); o registro
    da busca e o custo permanecem."""

    __tablename__ = "talent_buscas"
    id = Column(Integer, primary_key=True, index=True)
    recrutador_id = Column(Integer, ForeignKey("recrutadores.id"), nullable=True, index=True)
    recrutador_nome = Column(String, nullable=True)
    consulta = Column(Text, nullable=True)
    filtros = Column(Text, nullable=False)  # JSON (talent_iaap.normalizar_filtros)
    descricao_usada = Column(Text, nullable=False)
    fontes = Column(String, nullable=False)  # "exa,icypeas" — todas as já usadas
    resultados = Column(Text, nullable=True)  # JSON [{perfil, pontuacao, classificacao, criterios}]
    total_perfis = Column(Integer, nullable=False, default=0)
    custo_micro = Column(Integer, nullable=False, default=0)  # soma de todas as chamadas
    chamadas = Column(Integer, nullable=False, default=0)
    pagina_icypeas = Column(Text, nullable=True)
    total_estimado_icypeas = Column(Integer, nullable=True)
    resultados_expurgados_em = Column(DateTime, nullable=True)
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    atualizado_em = Column(DateTime, default=datetime.utcnow, nullable=False)
