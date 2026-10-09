import os

from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./arq_rsia.db")

# Currículos anexados na candidatura — nunca servidos como arquivo estático
# (ver servidor_site.py, que bloqueia toda a pasta backend/); só acessíveis
# via GET /api/candidatos/{id}/curriculo, autenticado como recrutador.
CURRICULOS_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "storage", "curriculos")
os.makedirs(CURRICULOS_DIR, exist_ok=True)
CURRICULO_TAMANHO_MAXIMO = 5 * 1024 * 1024  # 5 MB
CURRICULO_EXTENSOES_PERMITIDAS = {".pdf", ".doc", ".docx"}
JWT_SECRET = os.getenv("JWT_SECRET")
JWT_ALGORITHM = "HS256"
JWT_EXP_MINUTES = int(os.getenv("JWT_EXP_MINUTES", "480"))
# Dados demonstrativos só devem ser criados explicitamente. Isso permite
# manter ambientes de teste vazios após uma limpeza de dados.
SEED_DADOS_INICIAIS = os.getenv("SEED_DADOS_INICIAIS", "true").lower() in {"1", "true", "yes", "sim"}
TESTING = os.getenv("TESTING", "false").lower() in {"1", "true", "yes", "sim"}

# Origens (protocolo+host+porta) autorizadas a chamar a API via CORS — o
# painel e o site de vagas (servidor_site.py) rodam numa porta diferente da
# API, então o navegador trata como origens distintas mesmo no mesmo host.
# Lista separada por vírgula; sem isso configurado, cai no padrão de
# desenvolvimento local (localhost/127.0.0.1:8090) — configure a origem real
# de cada ambiente em produção via backend/.env.
CORS_ALLOWED_ORIGINS = [
    origem.strip()
    for origem in os.getenv("CORS_ALLOWED_ORIGINS", "http://localhost:8090,http://127.0.0.1:8090").split(",")
    if origem.strip()
]

if not JWT_SECRET:
    raise RuntimeError("JWT_SECRET não definido — configure backend/.env (ver .env.example)")

# Active Directory (login corporativo) — mesmo domínio usado pelo projeto arq-finance.
AD_SERVERS = os.getenv("AD_SERVERS")
AD_DOMAIN = os.getenv("AD_DOMAIN")
AD_BASE_DN = os.getenv("AD_BASE_DN")
AD_USE_LDAPS = os.getenv("AD_USE_LDAPS") == "true"
AD_CONNECT_TIMEOUT_MS = int(os.getenv("AD_CONNECT_TIMEOUT_MS", "5000"))

# Ollama (IA local, servidor na rede interna) — usado para gerar descrições de
# cargo a partir do título, no cadastro de Perfis de Vaga.
# IMPORTANTE: usar a variante "-instruct" (qwen3:4b-instruct), não "qwen3:4b" —
# a variante simples é "thinking" e devolve um raciocínio interno enorme antes
# da resposta mesmo pedindo think:false, deixando cada chamada lenta demais
# (testado: >300s sem responder). A variante -instruct responde em ~10-20s
# com o modelo já carregado (keep_alive evita recarregar a cada chamada).
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3:4b-instruct")
OLLAMA_TIMEOUT_SECONDS = int(os.getenv("OLLAMA_TIMEOUT_SECONDS", "180"))

# Gateway de LLM. O provedor secundário segue o formato OpenAI-compatible
# (/chat/completions), permitindo usar serviços distintos sem acoplar as
# regras de recrutamento a um fornecedor específico. Sem URL/modelo ele
# permanece desativado e o modo automático conserva o Ollama local. A chave
# é opcional para também aceitar um servidor compatível dentro da rede.
LLM_DEFAULT_MODE = os.getenv("LLM_DEFAULT_MODE", "automatico").strip().lower()
if LLM_DEFAULT_MODE not in {"automatico", "local", "secundario"}:
    LLM_DEFAULT_MODE = "automatico"
LLM_SECONDARY_URL = os.getenv("LLM_SECONDARY_URL", "").strip().rstrip("/")
LLM_SECONDARY_API_KEY = os.getenv("LLM_SECONDARY_API_KEY", "").strip()
LLM_SECONDARY_MODEL = os.getenv("LLM_SECONDARY_MODEL", "").strip()
LLM_SECONDARY_NAME = os.getenv("LLM_SECONDARY_NAME", "Modelo secundário").strip() or "Modelo secundário"
LLM_SECONDARY_TIMEOUT_SECONDS = int(os.getenv("LLM_SECONDARY_TIMEOUT_SECONDS", "180"))
LLM_SECONDARY_MIN_OUTPUT_TOKENS = max(0, int(os.getenv("LLM_SECONDARY_MIN_OUTPUT_TOKENS", "0")))
# Raciocínio interno de modelos como o Gemini 2.5 ("none", "low", "medium",
# "high"; vazio = padrão do provedor). Ele consome o mesmo limite de saída da
# resposta: no padrão dinâmico do Gemini 2.5 Flash, chegou a gastar ~3.900 dos
# 4.096 tokens e cortar o JSON no meio. As tarefas da IAAP são extração e notas
# por rubrica com instruções explícitas, então o padrão é desligado.
LLM_SECONDARY_REASONING_EFFORT = os.getenv("LLM_SECONDARY_REASONING_EFFORT", "none").strip().lower()
if LLM_SECONDARY_REASONING_EFFORT not in {"", "none", "low", "medium", "high"}:
    LLM_SECONDARY_REASONING_EFFORT = "none"
LLM_SECONDARY_CONFIGURED = bool(LLM_SECONDARY_URL and LLM_SECONDARY_MODEL)

# Cópia externa no SharePoint (app/sharepoint_backup.py): backups do banco e
# a pasta de currículos vão para uma pasta de uma biblioteca do SharePoint,
# pelo mesmo App Registration GRAPH_*, com a permissão Sites.Selected e
# acesso de escrita concedido só ao site de destino. Vazio = desligado.
# Ex.: SHAREPOINT_SITE=arqplastcombr.sharepoint.com:/sites/SP_TI,
# SHAREPOINT_BIBLIOTECA=TI (trecho da URL da biblioteca),
# SHAREPOINT_PASTA=99 - BACKUPS/04 - SISTEMA RSIA.
SHAREPOINT_SITE = os.getenv("SHAREPOINT_SITE", "").strip().strip("/")
SHAREPOINT_BIBLIOTECA = os.getenv("SHAREPOINT_BIBLIOTECA", "").strip().strip("/")
SHAREPOINT_PASTA = os.getenv("SHAREPOINT_PASTA", "").strip().strip("/")
SHAREPOINT_RETENCAO_BANCO_DIAS = max(1, int(os.getenv("SHAREPOINT_RETENCAO_BANCO_DIAS", "90")))

# Agenda de Entrevistas → Outlook, via Microsoft Graph com credenciais de
# aplicação (client credentials). É o mesmo App Registration do tenant usado
# pelo pipeline-ai para envio de e-mail; além de Mail.Send, ele precisa da
# permissão de aplicação Calendars.ReadWrite com consentimento de admin. O
# evento nasce na agenda do recrutador que agendou e o Exchange envia os
# convites aos participantes. Desligado por padrão: sem a flag, nenhuma
# chamada ao Graph é feita e o agendamento funciona como antes.
GRAPH_TENANT_ID = os.getenv("GRAPH_TENANT_ID", "").strip()
GRAPH_CLIENT_ID = os.getenv("GRAPH_CLIENT_ID", "").strip()
GRAPH_CLIENT_SECRET = os.getenv("GRAPH_CLIENT_SECRET", "").strip()
OUTLOOK_AGENDA_HABILITADA = os.getenv("OUTLOOK_AGENDA_HABILITADA", "false").lower() in {"1", "true", "yes", "sim"}
OUTLOOK_DURACAO_PADRAO_MIN = max(15, int(os.getenv("OUTLOOK_DURACAO_PADRAO_MIN", "60")))
# Só convidados destes domínios são aceitos — o convite leva o nome do
# candidato e da vaga, então não deve sair da empresa por engano.
OUTLOOK_DOMINIOS_PERMITIDOS = [
    dominio.strip().lower().lstrip("@")
    for dominio in os.getenv("OUTLOOK_DOMINIOS_PERMITIDOS", "arqplast.com.br").split(",")
    if dominio.strip()
]
# Somente para o ambiente de desenvolvimento: quando preenchido, todos os
# convites vão para este e-mail em vez dos participantes escolhidos, para
# que um teste no dev nunca chegue à agenda da diretoria.
OUTLOOK_REDIRECIONAR_CONVITES_PARA = os.getenv("OUTLOOK_REDIRECIONAR_CONVITES_PARA", "").strip()
# Endereço do painel incluído no corpo do convite (opcional).
PAINEL_URL = os.getenv("PAINEL_URL", "").strip()

# Talent IAAP (busca de profissionais fora do Banco de Talentos) via treg.to
# (app/treg_client.py): um único token dá acesso aos provedores de busca de
# pessoas (Exa, Icypeas...) e cada chamada é cobrada do saldo da conta treg.
# Token de identidade (`treg login`) exige também TREG_ORG; uma chave
# `trg_live_...` dispensa. TREG_CUSTO_MAXIMO_USD é o teto por chamada — o
# treg recusa com 402 em vez de cobrar acima dele. Vazio = desligado.
TREG_BASE_URL = os.getenv("TREG_BASE_URL", "https://treg.to").strip().rstrip("/")
TREG_TOKEN = os.getenv("TREG_TOKEN", "").strip()
TREG_ORG = os.getenv("TREG_ORG", "").strip()
TREG_TIMEOUT_SECONDS = int(os.getenv("TREG_TIMEOUT_SECONDS", "60"))
TREG_CUSTO_MAXIMO_USD = max(0.0, float(os.getenv("TREG_CUSTO_MAXIMO_USD", "0.10")))
# Dias até os perfis externos de uma busca serem apagados do histórico
# (LGPD: são pessoas que não se candidataram). Critérios e custo ficam.
TALENT_RETENCAO_DIAS = max(1, int(os.getenv("TALENT_RETENCAO_DIAS", "90")))
