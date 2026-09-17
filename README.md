# arq-rsia — Sistema de Recrutamento e Seleção (Arqplast)

Sistema interno de vagas/contratação da Arqplast (Boituva-SP), substituindo o
produto externo "RH Gestor". Composto por uma API real (FastAPI + PostgreSQL),
um painel de recrutador, um site público de carreiras e uma integração de IA
local (Ollama) para apoiar o recrutador — sem build step, tudo HTML/CSS/JS
puro no front-end.

## Estrutura do projeto

```
arq-rsia/
  index.html                 # Painel do recrutador (SPA de arquivo único)
  vagas.html                 # Site público de vagas (candidatos)
  servidor_site.py           # Servidor estático do site público/painel — bloqueia
                              # qualquer acesso a backend/ e a arquivos ocultos (.env
                              # etc.), ao contrário de um `python3 -m http.server` puro
  logo-completa.png / logo-branca.png / logo-icone.png
  arqplast-hero-v2.mp4       # Vídeo de fundo do hero do site público
  backend/
    requirements.txt
    .env.example             # Template de variáveis de ambiente
    storage/curriculos/       # Currículos anexados na candidatura (nunca versionado)
    backups/                   # Backups pontuais do banco, feitos antes de operações
                                 # destrutivas (nunca versionado)
    app/
      main.py                # App FastAPI, CORS, seed inicial
      config.py               # Leitura do .env (DB, JWT, AD, Ollama)
      database.py             # Engine/Session SQLAlchemy
      models.py                # Vaga, PerfilVaga, Recrutador, Candidato, Candidatura, CandidaturaHistorico
      schemas.py                # Schemas Pydantic (request/response)
      security.py                # JWT, hash de senha, dependências de auth
      auth_service.py             # Login local + AD, troca de senha
      ad_auth.py                   # Bind LDAP/Active Directory
      ia_utils.py                   # Chamada de streaming ao Ollama (IAAP) + extração de
                                      # texto de currículo (PDF/DOCX) — compartilhado
      seed.py                        # Seed de vagas de exemplo e recrutador inicial
      routers/
        vagas.py                # CRUD de vagas, áreas, estatísticas, clonar, visualizações
        perfis_vaga.py            # Perfis de vaga (templates reaproveitáveis) + geração
                                    # de descrição de cargo com IA ("IAAP")
        auth.py                     # Login/me/trocar-senha do recrutador
        recrutadores.py               # CRUD de contas de recrutador (admin)
        candidatos.py                  # Cadastro (sem senha) do candidato, Banco de Talentos
        candidaturas.py                 # Candidatura (candidato ↔ vaga), Pipeline, análise
                                          # de aderência de currículo com IA
```

## Como rodar localmente

Backend (API):

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # preencha DATABASE_URL, JWT_SECRET, config de AD e Ollama
uvicorn app.main:app --reload --port 8001
```

`Base.metadata.create_all()` só cria tabelas que ainda não existem — nunca
altera colunas de tabelas já criadas. Qualquer mudança de schema em produção
exige `ALTER TABLE` manual no Postgres.

Por padrão, `SEED_DADOS_INICIAIS=true` cria vagas e perfis de exemplo em um
banco vazio. Em um ambiente de teste que deve permanecer vazio após uma
limpeza, configure `SEED_DADOS_INICIAIS=false` no `backend/.env`.

### Testes automatizados

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate   # se ainda não existir
pip install -r requirements-dev.txt
pytest
```

Cada teste roda contra um banco SQLite isolado (arquivo temporário, descartado
ao final) — nunca contra o Postgres real — e sem depender de rede (AD/Ollama
são desligados/mockados via `backend/tests/conftest.py`). Cobre: permissões de
Ver/Editar e bloqueio de acesso direto à API, visibilidade pública versus
administrativa de vagas, fechamento/reabertura/disponibilidade de posições,
transições do Pipeline e a etapa "Analisados IAAP", candidatura/currículo/Banco
de Talentos, e expiração/invalidação de sessão.

Front-end (arquivos estáticos, sem build) — **use `servidor_site.py`, não
`python3 -m http.server` puro**, já que este último serviria também
`backend/.env` e outros arquivos sensíveis:

```bash
python3 servidor_site.py 8090
```

Acesse `http://localhost:8090/` (login do painel) e
`http://localhost:8090/vagas.html` (site público de vagas).

## Em produção (servidor interno)

Dois serviços systemd, rodando como usuário `administrator`:

- `arq-rsia-api.service` — `uvicorn app.main:app --host 0.0.0.0 --port 8001`,
  com `After=/Wants=postgresql.service`.
- `arq-rsia-site.service` — `python3 servidor_site.py 8090`, servindo a raiz
  do projeto (bloqueando `backend/` e arquivos ocultos).

```bash
sudo systemctl status arq-rsia-api arq-rsia-site
sudo systemctl restart arq-rsia-api   # após alterar código do backend
```

Banco: PostgreSQL 16 local, banco `arq_rsia`, role `arq_rsia_app`, via TCP
`127.0.0.1:5432`.

IA: servidor Ollama próprio na rede interna (`OLLAMA_URL` no `.env`), modelo
`qwen3:4b-instruct` (ver seção "Integração de IA" abaixo — a variante
`qwen3:4b` sem "-instruct" não é usada de propósito).

## Autenticação

Dois públicos completamente separados, cada um com seu próprio JWT (claim
`"tipo"`: `"recrutador"` ou `"candidato"`, para não haver confusão entre as
duas tabelas — ambas usam IDs autoincrementais a partir de 1):

- **Recrutador** (`/api/auth/*`) — login local (e-mail/senha) **ou** login
  corporativo via Active Directory (bind direto contra `192.168.2.250` /
  `ARQHV01`, domínio `arqplast.local`). Perfis: `recrutador` e `admin` (admin
  acessa a tela "Gerenciar usuários" no painel).
- **Candidato** (`/api/candidatos/*`) — cadastro **sem senha** no site
  público: identificado por e-mail/CPF; uma segunda candidatura com os mesmos
  dados atualiza o cadastro existente em vez de duplicar.

### Perfis de acesso

Em **Gerenciar usuários**, o admin pode criar perfis de acesso e atribuí-los
aos usuários. Cada perfil tem toggles de **Ver** e **Editar** para Dashboard,
Vagas, Perfis de Vaga, Pipeline e Banco de Talentos; marcar Editar também
habilita automaticamente a visualização. O perfil Admin é criado pelo sistema
com acesso total e não pode ser alterado.

## Principais endpoints da API

| Recurso | Rotas |
|---|---|
| Vagas | `GET/POST /api/vagas`, `GET/PUT/DELETE /api/vagas/{id}`, `POST /api/vagas/{id}/clonar`, `POST /api/vagas/{id}/visualizar` (público, sem auth), `GET /api/areas`, `GET /api/stats` |
| Perfis de vaga | `GET/POST /api/perfis-vaga`, `PUT/DELETE /api/perfis-vaga/{id}`, `POST /api/perfis-vaga/gerar-descricao` (IA, streaming) |
| Auth recrutador | `POST /api/auth/login`, `GET /api/auth/me`, `POST /api/auth/trocar-senha` |
| Recrutadores (admin) | `GET/POST /api/recrutadores`, `PUT/DELETE /api/recrutadores/{id}` |
| Candidatos | `POST /api/candidatos/cadastro` (multipart, com currículo), `GET /api/candidatos` (Banco de Talentos), `GET /api/candidatos/{id}`, `GET /api/candidatos/{id}/curriculo` |
| Candidaturas / Pipeline | `POST /api/candidaturas`, `GET /api/candidaturas?vaga_id=`, `PUT /api/candidaturas/{id}` (mudança de etapa), `GET /api/candidaturas/vagas-resumo`, `GET /api/candidaturas/stats`, `POST /api/candidaturas/{id}/analisar-aderencia` (IA, streaming, com cache) |

## Painel do recrutador (`index.html`)

SPA de arquivo único (uma `<script>` grande, sem framework). Telas: Dashboard,
Cadastro de Vagas (formulário completo com validação, preview de anúncio,
Turno em seletor suspenso, botão "Divulgar" com WhatsApp/e-mail/copiar link),
Perfis de Vaga (templates reaproveitáveis + botão "Sugerir com IAAP" para
gerar a descrição do cargo com IA), Vagas Cadastradas (lista filtrável por
status, com visualizações e contagem de candidatos), Pipeline de Contratações
(Kanban por vaga) e Banco de Talentos (todos os candidatos já cadastrados,
com filtros e download de currículo). Admin também vê "Gerenciar usuários".

Fluxo de status da vaga (`Vaga.status`):

```
rascunho → aguardando_aprovacao → aprovada → publicada → pausada/encerrada/cancelada
```

Somente vagas com status `publicada` aparecem no site público.

Fluxo de etapas do Pipeline (`Candidatura.status`) — sequencial, sem pular
etapas (validado tanto no backend quanto no front-end), exceto "Reprovado",
que é terminal e alcançável a partir de qualquer etapa ativa:

```
Inscritos → Analisados IAAP → Analisados → Entrevista → Proposta → Aprovado → Em admissão → Integração
                                                                                              (Reprovado, a qualquer momento)
```

"Analisados IAAP" é preenchida automaticamente ao rodar a análise de
aderência de currículo com IA a partir de "Inscritos" (ver abaixo) — também
pode ser alcançada manualmente por arraste no Kanban, como qualquer outra
etapa.

Ao mover um candidato para "Aprovado", o sistema consome uma posição da
quantidade disponível na vaga. Ao consumir a última posição, a vaga muda
automaticamente para `encerrada`, deixa de aceitar novas candidaturas e não é
mais exibida no site público nem no seletor do Pipeline. Os candidatos e seus
currículos permanecem no Banco de Talentos para futuras oportunidades. O
seletor do Pipeline mostra tanto a quantidade de candidatos quanto as vagas
ainda disponíveis.

## Site público de vagas (`vagas.html`)

Hero com vídeo de fundo, listagem de vagas (populada dinamicamente via
`GET /api/vagas`, com deep-link `?vaga=<id>` que destaca o card), efeito de
scroll-reveal (`IntersectionObserver`) e fluxo real de candidatura: modal
**sem login/senha** vinculado à vaga clicada (com máscaras de CPF/data/
telefone/CEP e upload de currículo em PDF/DOC/DOCX), gravando a candidatura
via `POST /api/candidatos/cadastro`. Cada clique em "Candidatar-se" também
registra uma visualização da vaga (`POST /api/vagas/{id}/visualizar`).

## Integração de IA (Ollama)

Servidor Ollama próprio na rede interna, sem GPU (inferência só em CPU —
relevante para os tempos de resposta abaixo). Duas features, ambas via
streaming (o texto aparece se formando na tela em vez de esperar tudo pronto)
e reaproveitando a mesma lógica compartilhada em `ia_utils.py`:

- **"Sugerir com IAAP"** (Perfis de Vaga) — gera uma descrição de cargo de
  mercado (não específica da Arqplast) a partir só do título, em 3 seções
  fixas (O que é a vaga / Principais atividades / Perfil da vaga). ~1-2 min.
- **"Analisar aderência com IAAP"** (Pipeline / Banco de Talentos, por
  processo seletivo) — lê o currículo anexado (PDF/DOCX; `.doc` legado não é
  suportado) e compara com os requisitos da vaga, retornando Veredito /
  Pontos fortes / Pontos de atenção / Resumo prático. ~2-3 min na primeira
  vez; instantâneo depois, porque o resultado fica salvo na candidatura
  (`Candidatura.analise_aderencia_*`) — reabrir mostra o texto salvo sem
  rodar a IA de novo, com um botão "Analisar novamente" para forçar um novo
  cálculo. O veredito (aderente/parcial/não aderente) também vira um badge
  colorido no card do Pipeline e move o candidato para "Analisados IAAP".

Importante: o modelo configurado é sempre a variante **`-instruct`**
(`qwen3:4b-instruct`), nunca a variante "thinking" simples (`qwen3:4b`) — essa
última ignora `think:false` e gera um raciocínio interno enorme antes de
responder, tornando cada chamada impraticavelmente lenta nesse hardware.

## Segredos

`backend/.env` (credenciais reais de banco, `JWT_SECRET`, config de AD e
Ollama) e `backend/SENHA_INICIAL_RECRUTADOR.txt` **nunca** são versionados —
veja `.gitignore` (que também exclui `backend/storage/curriculos/` e
`backend/backups/`, por conterem dados pessoais de candidatos). Use
`backend/.env.example` como referência para criar o `.env` de cada ambiente.
