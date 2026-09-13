# arq-rsia — Sistema de Recrutamento e Seleção (Arqplast)

Sistema interno de vagas/contratação da Arqplast (Boituva-SP), substituindo o
produto externo "RH Gestor". Composto por uma API real (FastAPI + PostgreSQL),
um painel de recrutador e um site público de carreiras — sem build step, tudo
HTML/CSS/JS puro no front-end.

## Estrutura do projeto

```
arq-rsia/
  index.html                 # Painel do recrutador (SPA de arquivo único)
  vagas.html                 # Site público de vagas (candidatos)
  logo-completa.png / logo-branca.png / logo-icone.png
  arqplast-hero-v2.mp4       # Vídeo de fundo do hero do site público
  backend/
    requirements.txt
    .env.example             # Template de variáveis de ambiente
    app/
      main.py                # App FastAPI, CORS, seed inicial
      config.py               # Leitura do .env
      database.py             # Engine/Session SQLAlchemy
      models.py                # Vaga, Recrutador, Candidato, Candidatura
      schemas.py               # Schemas Pydantic (request/response)
      security.py              # JWT, hash de senha, dependências de auth
      auth_service.py          # Login local + AD, troca de senha
      ad_auth.py                # Bind LDAP/Active Directory
      seed.py                   # Seed de vagas de exemplo e recrutador inicial
      routers/
        vagas.py                # CRUD de vagas + áreas + estatísticas
        auth.py                  # Login/me/trocar-senha do recrutador
        recrutadores.py           # CRUD de contas de recrutador (admin)
        candidatos.py              # Cadastro/login do candidato
        candidaturas.py             # Candidatura (candidato ↔ vaga)
```

## Como rodar localmente

Backend (API):

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # preencha DATABASE_URL, JWT_SECRET, config de AD
uvicorn app.main:app --reload --port 8001
```

`Base.metadata.create_all()` só cria tabelas que ainda não existem — nunca
altera colunas de tabelas já criadas. Qualquer mudança de schema em produção
exige `ALTER TABLE` manual no Postgres.

Front-end (arquivos estáticos, sem build):

```bash
python3 -m http.server 8090
```

Acesse `http://localhost:8090/` (redireciona para o login do painel) e
`http://localhost:8090/vagas.html` (site público de vagas).

## Em produção (servidor interno)

Dois serviços systemd, rodando como usuário `administrator`:

- `arq-rsia-api.service` — `uvicorn app.main:app --host 0.0.0.0 --port 8001`,
  com `After=/Wants=postgresql.service`.
- `arq-rsia-site.service` — `python3 -m http.server 8090` servindo a raiz do
  projeto.

```bash
sudo systemctl status arq-rsia-api arq-rsia-site
sudo systemctl restart arq-rsia-api   # após alterar código do backend
```

Banco: PostgreSQL 16 local, banco `arq_rsia`, role `arq_rsia_app`, via TCP
`127.0.0.1:5432`.

## Autenticação

Dois públicos completamente separados, cada um com seu próprio JWT (claim
`"tipo"`: `"recrutador"` ou `"candidato"`, para não haver confusão entre as
duas tabelas — ambas usam IDs autoincrementais a partir de 1):

- **Recrutador** (`/api/auth/*`) — login local (e-mail/senha) **ou** login
  corporativo via Active Directory (bind direto contra `192.168.2.250` /
  `ARQHV01`, domínio `arqplast.local`). Perfis: `recrutador` e `admin` (admin
  acessa a tela "Gerenciar usuários" no painel).
- **Candidato** (`/api/candidatos/*`) — cadastro e login local próprios,
  usados no site público para se candidatar a vagas.

## Principais endpoints da API

| Recurso | Rotas |
|---|---|
| Vagas | `GET/POST /api/vagas`, `GET/PUT/DELETE /api/vagas/{id}`, `GET /api/areas`, `GET /api/stats` |
| Auth recrutador | `POST /api/auth/login`, `GET /api/auth/me`, `POST /api/auth/trocar-senha` |
| Recrutadores (admin) | `GET/POST /api/recrutadores`, `PUT/DELETE /api/recrutadores/{id}` |
| Candidatos | `POST /api/candidatos/cadastro`, `POST /api/candidatos/login`, `GET /api/candidatos/me` |
| Candidaturas | `POST /api/candidaturas`, `GET /api/candidaturas/minhas`, `GET /api/candidaturas`, `GET /api/candidaturas/stats` |

## Painel do recrutador (`index.html`)

SPA de arquivo único (uma `<script>` grande, sem framework). Telas:
Dashboard, Cadastro de Vagas (formulário completo com validação, preview de
anúncio, salvar rascunho), Vagas Cadastradas (lista filtrável por status) e
Gerenciar usuários (admin). Fluxo de status da vaga (`Vaga.status`):

```
rascunho → aguardando_aprovacao → aprovada → publicada → pausada/encerrada/cancelada
```

Somente vagas com status `publicada` aparecem no site público.

## Site público de vagas (`vagas.html`)

Hero com vídeo de fundo, listagem de vagas (populada dinamicamente via
`GET /api/vagas`), efeito de scroll-reveal (`IntersectionObserver`) e fluxo
real de candidatura: modal de login/cadastro do candidato vinculado à vaga
clicada, gravando a candidatura via `POST /api/candidaturas`.

## Segredos

`backend/.env` (credenciais reais de banco, `JWT_SECRET`, config de AD) e
`backend/SENHA_INICIAL_RECRUTADOR.txt` **nunca** são versionados — veja
`.gitignore`. Use `backend/.env.example` como referência para criar o `.env`
de cada ambiente.
