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
  politica-privacidade.html  # Política de Privacidade do cadastro público
  MELHORIAS.md               # Melhorias planejadas e priorizadas
  servidor_site.py           # Servidor estático do site público/painel — bloqueia
                              # qualquer acesso a backend/, deploy/, arquivos ocultos
                              # (.env etc.), documentos .md e código Python, ao
                              # contrário de um `python3 -m http.server` puro
  logo-completa.png / logo-branca.png / logo-icone.png
  arqplast-hero-v2.mp4       # Vídeo de fundo do hero do site público
  backend/
    requirements.txt
    requirements-dev.txt      # requirements.txt + pytest (só para rodar os testes)
    pytest.ini
    .env.example              # Template de variáveis de ambiente
    storage/curriculos/       # Currículos anexados na candidatura (nunca versionado)
    backups/                   # Backups pontuais do banco, feitos antes de operações
                                 # destrutivas (nunca versionado)
    tests/                      # Suíte pytest (ver "Testes automatizados" abaixo)
    scripts/
      testar.sh                # Executa testes em ambiente virtual isolado
      backup_postgres.py       # Backup PostgreSQL com validação e retenção
    app/
      main.py                # App FastAPI, CORS, seed inicial
      config.py               # Leitura do .env (DB, JWT, AD, Ollama, CORS)
      database.py             # Engine/Session SQLAlchemy
      models.py                # Vaga, PerfilVaga, Recrutador, Candidato, Candidatura,
                                 # SugestaoVagaIAAP, CandidaturaHistorico, Entrevista,
                                 # organogramas e nós de Headcount
      schemas.py                # Schemas Pydantic (request/response)
      security.py                # JWT, hash de senha, dependências de auth, permissões
      auth_service.py             # Login local + AD, troca de senha
      ad_auth.py                   # Bind LDAP/Active Directory
      ia_utils.py                   # Chamada de streaming ao Ollama (IAAP) + extração de
                                      # texto de currículo (PDF/DOC/DOCX, OCR em scan) — compartilhado
      seed.py                        # Seed de vagas de exemplo e recrutador inicial
      outlook_agenda.py              # Entrevistas → agenda Outlook (Microsoft Graph)
      graph.py                       # Cliente do Microsoft Graph (token de aplicação)
      email_curriculos.py            # Importação automática de currículos por e-mail
      treg_client.py                 # Cliente do treg.to (Talent IAAP): teto de gasto, idempotência
      talent_fontes.py               # Exa e Icypeas → perfil externo único
      talent_iaap.py                 # Talent IAAP: critérios, nota 0-100, histórico, importação
      routers/
        vagas.py                # CRUD de vagas, áreas, estatísticas, clonar, visualizações
        perfis_vaga.py            # Perfis de vaga (templates reaproveitáveis) + geração
                                    # de descrição de cargo com IA ("IAAP")
        auth.py                     # Login/me/trocar-senha do recrutador
        recrutadores.py               # CRUD de contas de recrutador (admin) + perfis de acesso
        candidatos.py                  # Cadastro (sem senha) do candidato, Banco de Talentos
        candidaturas.py                 # Candidatura (candidato ↔ vaga), Pipeline, análise
                                          # de aderência de currículo com IA
        entrevistas.py                   # Agenda de Entrevistas (agendar, reagendar,
                                           # marcar realizada/cancelada/não compareceu)
        headcount.py                     # Organogramas ARQ1/ARQ2, hierarquia e busca global
        auditoria.py                      # Consulta da trilha de auditoria
        talent_iaap.py                    # Talent IAAP: buscar, histórico, importar perfil
```

## Como rodar localmente

Backend (API):

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # preencha DATABASE_URL, JWT_SECRET, config de AD, Ollama e CORS
uvicorn app.main:app --reload --port 8001
```

Pacotes do sistema para ler currículo digitalizado (OCR local, nada sai da
rede) e `.doc` legado:

```bash
sudo apt-get install -y poppler-utils tesseract-ocr tesseract-ocr-por
sudo apt-get install -y --no-install-recommends libreoffice-writer
```

PDF com menos de 50 caracteres de texto é tratado como scan: `pdftoppm`
rasteriza as 6 primeiras páginas a 300 dpi e o Tesseract lê em português
(~5 s por página; o resultado fica em cache na memória do processo). `.doc` é
convertido para texto pelo LibreOffice headless. Sem esses pacotes, o scan
continua devolvendo 422 e o `.doc`, 415.

`Base.metadata.create_all()` só cria tabelas que ainda não existem — nunca
altera colunas de tabelas já criadas. Qualquer mudança de schema em produção
exige `ALTER TABLE`/`CREATE TABLE` manual no Postgres (com backup — `pg_dump`
— antes de cada alteração).

Para habilitar a régua IAAP por vaga (pesos, nota mínima, eliminatórios e
versionamento), aplique uma única vez:

```bash
psql "$DATABASE_URL" -f scripts/migrar_avaliacao_iaap_por_vaga.sql
```

Para habilitar o **Headcount** em uma base já existente, aplique uma única vez:

```bash
psql "$DATABASE_URL" -f scripts/migrar_headcount.sql
```

Para armazenar as sugestões de cargos aderentes extraídas do currículo, aplique:

```bash
psql "$DATABASE_URL" -f scripts/migrar_cargos_aderentes.sql
```

As sugestões são exibidas como badges na revisão da importação e nos detalhes
do candidato. No Banco de Talentos, a busca considera nome e cargo aderente e
há também um filtro específico por cargo. Uma nova análise de compatibilidade
atualiza os cargos sugeridos com base no currículo completo.

No filtro de cargos aderentes, cada opção mostra a quantidade de candidatos
distintos daquela função e abre a respectiva lista filtrada. Ao publicar uma
vaga, o título é comparado com esses cargos e os talentos disponíveis são
apresentados para confirmação do recrutador. Ninguém é incluído automaticamente
no Pipeline; perfis já inscritos ou marcados com black flag não entram nas
sugestões.

A tela fica logo abaixo do Dashboard e permite manter vários organogramas, como
o SESMT. As unidades ARQ1 e ARQ2 podem ficar no nível principal ou vinculadas
a um Departamento ou Cargo; cargos também podem ser vinculados diretamente a
uma Unidade. A lateral permite adicionar Unidade, Departamento, Setor e
Colaborador. No cadastro de Colaborador é possível selecionar um cargo existente
ou criar e posicionar um novo cargo no mesmo modal, em uma única transação; por
isso, Cargo não possui um botão de inclusão separado.

Os cartões são posicionados por arraste contínuo e vinculados por hierarquia.
Guias inteligentes oferecem encaixe suave no centro, em alinhamentos e em
espaçamentos uniformes. Cartões irmãos exibem uma régua quando atingem a mesma
distribuição lateral; `Ctrl`/`Cmd` ignora o encaixe temporariamente. A escala
visual anterior de 90% é apresentada como o novo padrão de 100%, e cartões
centralizados permanecem no centro ao mudar a escala. O menu do botão direito
concentra edição, vínculo, exclusão e cor do cartão. A lousa mantém um histórico
temporário de até 50 movimentações, vínculos e mudanças de cor, com ações para
desfazer e refazer.

A busca global localiza colaboradores por nome, e-mail ou matrícula em qualquer
organograma e identifica sua unidade pela hierarquia. Nos seletores de vínculo,
opções de Cargo também mostram os colaboradores associados. O cabeçalho da
lousa resume cargos distintos (sem repetir o mesmo nome), colaboradores,
departamentos e unidades. O acesso
`headcount` aceita `nenhum`, `visualizar` ou `editar`; o perfil institucional
`recrutador` recebe edição por padrão.

Para o reaproveitamento assistido de candidatos, aplique uma única vez na base
existente:

```sql
ALTER TABLE vagas ADD COLUMN IF NOT EXISTS vaga_origem_id INTEGER REFERENCES vagas(id);
CREATE INDEX IF NOT EXISTS ix_vagas_vaga_origem_id ON vagas (vaga_origem_id);
```

Para registrar o provedor usado nas análises de aderência, aplique uma única
vez na base existente (a tabela nova `execucoes_llm` é criada automaticamente
no próximo início da API):

```sql
ALTER TABLE analises_iaap_jobs ADD COLUMN IF NOT EXISTS modo_llm VARCHAR NOT NULL DEFAULT 'automatico';
ALTER TABLE analises_iaap_jobs ADD COLUMN IF NOT EXISTS provedor_usado VARCHAR;
ALTER TABLE analises_iaap_jobs ADD COLUMN IF NOT EXISTS modelo_usado VARCHAR;
ALTER TABLE analises_iaap_jobs ADD COLUMN IF NOT EXISTS fallback_utilizado BOOLEAN NOT NULL DEFAULT FALSE;
```

Para os campos opcionais de perfil do candidato (PCD, filhos, pretensão
salarial, última empresa, último salário), aplique uma única vez na base
existente:

```sql
ALTER TABLE candidatos ADD COLUMN IF NOT EXISTS pcd VARCHAR;
ALTER TABLE candidatos ADD COLUMN IF NOT EXISTS possui_filhos VARCHAR;
ALTER TABLE candidatos ADD COLUMN IF NOT EXISTS pretensao_salarial VARCHAR;
ALTER TABLE candidatos ADD COLUMN IF NOT EXISTS ultima_empresa VARCHAR;
ALTER TABLE candidatos ADD COLUMN IF NOT EXISTS ultimo_salario VARCHAR;
```

Para a pontuação de compatibilidade (0-100) exibida e usada para ordenar os
candidatos no card do Pipeline, aplique uma única vez na base existente:

```sql
ALTER TABLE candidaturas ADD COLUMN IF NOT EXISTS analise_aderencia_pontuacao INTEGER;
```

Para o alerta de ex-colaborador no card do Pipeline, aplique uma única vez na
base existente e depois rode `backend/scripts/verificar_passagem_empresa.py`
para verificar os candidatos já cadastrados:

```sql
ALTER TABLE candidatos ADD COLUMN IF NOT EXISTS passagem_empresa VARCHAR;
ALTER TABLE candidatos ADD COLUMN IF NOT EXISTS passagem_empresa_trecho VARCHAR;
ALTER TABLE candidatos ADD COLUMN IF NOT EXISTS black_flag_desistente BOOLEAN NOT NULL DEFAULT FALSE;
```

Para tornar o CPF opcional na importação de currículo e na edição pelo
recrutador (continua obrigatório no cadastro público), aplique uma única vez
na base existente:

```sql
ALTER TABLE candidatos ALTER COLUMN cpf DROP NOT NULL;
```

Para a integração da Agenda de Entrevistas com o Outlook (ver seção
"Integração com o Outlook"), aplique uma única vez:

```bash
psql "$DATABASE_URL" -f scripts/migrar_outlook_agenda.sql
```

Para guardar separadamente a classificação escolhida ao reprovar um candidato,
aplique uma única vez:

```bash
psql "$DATABASE_URL" -f scripts/migrar_tipos_reprovacao.sql
```

Para habilitar a **busca inteligente IAAP** do Banco de Talentos (experiências
extraídas de cada currículo), aplique uma única vez e depois indexe os
currículos já existentes (uma chamada à IAAP por currículo; os novos são
indexados automaticamente após o upload/importação):

```bash
psql "$DATABASE_URL" -f scripts/migrar_busca_inteligente.sql
.venv/bin/python scripts/indexar_perfis.py
```

Para registrar o hash do prompt em cada execução da IAAP (`execucoes_llm.prompt_hash`),
aplique uma única vez (execuções anteriores ficam com `NULL`):

```bash
psql "$DATABASE_URL" -f scripts/migrar_prompt_hash.sql
```

Para o **roteiro de entrevista gerado pela IAAP** (colunas `roteiro_*` em
`entrevistas`), aplique uma única vez:

```bash
psql "$DATABASE_URL" -f scripts/migrar_roteiro_entrevista.sql
```

Para o **parecer padronizado da entrevista** (colunas `parecer_*` em
`entrevistas`), aplique uma única vez:

```bash
psql "$DATABASE_URL" -f scripts/migrar_parecer_entrevista.sql
```

Para a **Talent IAAP** (histórico `talent_buscas` e `candidatos.linkedin_url`),
aplique uma única vez:

```bash
psql "$DATABASE_URL" -f scripts/migrar_talent_iaap.sql
```

Se a IAAP falhar logo após o upload, o currículo fica sem índice (na busca,
a empresa só aparece como evidência fraca). A rotina diária
`deploy/arq-rsia-indexacao.timer` (03:00, depois do backup) roda
`scripts/indexar_perfis.py` em produção e tenta de novo só os pendentes.
Para instalá-la uma única vez:

```bash
sudo cp deploy/arq-rsia-indexacao.service deploy/arq-rsia-indexacao.timer /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now arq-rsia-indexacao.timer
journalctl -u arq-rsia-indexacao.service   # resultado de cada execução
```

Ao criar uma vaga vinculada a um perfil, ou salvar a cópia de uma vaga, o
painel lista os candidatos ainda pendentes e exige seleção e confirmação
explícitas. Somente então cria as novas candidaturas em `Inscritos`; a
candidatura e o histórico da vaga anterior são preservados. Quando a vaga
clonada já está encerrada, o reaproveitamento usa diretamente essa origem;
quando ela ainda está aberta, procura vagas encerradas do mesmo perfil.

O botão **Clonar** não persiste uma nova vaga: ele apenas carrega no formulário
uma cópia em `rascunho`, incluindo a configuração de compatibilidade vigente.
ID, código e evento de auditoria só são gerados depois que o recrutador salva.
Cancelar, limpar, aplicar outro perfil ou preencher o formulário de exemplo
descarta o vínculo transitório da clonagem. O front-end também bloqueia
requisições concorrentes para impedir duplicidade por clique duplo ou `Ctrl+S`.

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
de Talentos, importação assistida de currículo pela IAAP (incluindo revisão,
duplicidade, permissões, sugestões de vagas e inclusão confirmada no Pipeline),
expiração/invalidação de sessão, Headcount (hierarquia, ciclos, busca global e
permissões), e a Agenda de Entrevistas
(agendamento, reagendamento, avanço/reversão de etapa, bloqueio de dias
anteriores e registro retroativo no mesmo dia), além da integração com o
Outlook (Graph substituído por um fake).

Também cobre o gateway de LLM: seleção forçada do modelo local, fallback por
indisponibilidade, fallback por quebra do formato esperado, nova tentativa com
temperatura 0 quando o JSON vem malformado, envio do JSON estruturado nativo
aos dois provedores e bloqueio do modo secundário quando ele não está
configurado, além do piso de tokens necessário para modelos com raciocínio
interno.

Use `backend/scripts/testar.sh` para criar (uma única vez) um ambiente de
testes separado e executar a suíte. Ele fixa versões compatíveis de
FastAPI/Starlette/httpx em `requirements-dev.txt`, sem alterar as bibliotecas
do serviço de produção.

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
```

Banco: PostgreSQL 16 local, banco `arq_rsia`, role `arq_rsia_app`, via TCP
`127.0.0.1:5432`.

### Ambientes: desenvolvimento e produção

A pasta de produção **não é editada à mão**: todo desenvolvimento acontece no
ambiente de desenvolvimento e chega à produção só pelo `deploy/deploy.sh`.

| | Desenvolvimento | Produção |
|---|---|---|
| Pasta | `/home/administrator/arq-rsia-dev` | `/home/administrator/arq-rsia` |
| Branch | `develop` | `main` |
| Painel/site | `http://<servidor>:8091` | `http://<servidor>:8090` |
| API | `127.0.0.1:8002` (só via proxy do site) | `0.0.0.0:8001` |
| Serviços | `arq-rsia-dev-api`, `arq-rsia-dev-site` | `arq-rsia-api`, `arq-rsia-site` |
| Banco | `arq_rsia_dev` (role `arq_rsia_dev_app`) | `arq_rsia` (role `arq_rsia_app`) |
| Python | `backend/.venv` próprio | Python do sistema (`/usr/bin/python3`) |
| Backup agendado | não | conforme Configurações › Backup (padrão: diário às 02:15) |
| Reprocessamento do índice da busca | não | diário às 03:00 |
| Leitura da caixa de currículos | não | a cada 5 min (intervalo efetivo em Configurações) |
| Cópia no SharePoint (backups + currículos) | não | diária às 02:45 |

Os dois ambientes compartilham apenas o Ollama, o AD (login) e o modelo
secundário. O role de desenvolvimento não tem permissão de conexão no banco de
produção, e o `JWT_SECRET` é diferente — uma sessão de um ambiente não vale no
outro. O `servidor_site.py` encaminha `/api` para a porta definida em
`ARQ_RSIA_API_PORTA` (padrão `8001`); o serviço de desenvolvimento define `8002`.

**Dados do desenvolvimento.** O banco de desenvolvimento é uma cópia
**anonimizada** de um backup de produção, gerada por
`backend/scripts/criar_base_dev.py`: nome, e-mail, CPF, telefone, nascimento,
CEP e última empresa dos candidatos são substituídos por dados fictícios; os
textos da IAAP que citam o currículo real, observações livres e descrições da
auditoria ligadas a candidatos são trocados por textos genéricos (veredito e
pontuação são preservados). Os currículos reais não são copiados — cada
candidato recebe um de oito currículos fictícios (DOCX), para as análises IAAP
continuarem testáveis. Para atualizar a base de desenvolvimento com o backup
de produção mais recente (apaga tudo o que houver no banco de dev):

```bash
cd /home/administrator/arq-rsia-dev/backend
.venv/bin/python scripts/criar_base_dev.py            # ou --backup caminho/do.dump
```

O script recusa rodar se o banco do `.env` não terminar em `_dev`.

**Fluxo de trabalho.**

1. Desenvolver em `arq-rsia-dev` (branch `develop`). Arquivos estáticos
   (`index.html`, `vagas.html`) valem ao recarregar a página; mudanças no
   backend exigem `sudo systemctl restart arq-rsia-dev-api`.
2. Testar: `backend/.venv/bin/python -m pytest -q` e uso real em `:8091`.
3. Commitar e dar push em `develop`.
4. Levar para a `main` **por cherry-pick** (ver abaixo), só os commits que
   devem ir para produção.
5. Publicar: `sudo /home/administrator/arq-rsia/deploy/deploy.sh`
   (com `--migracoes-aplicadas` quando `models.py` mudou).

**Por que cherry-pick, e não merge.** A `develop` tem funcionalidades que
ainda não vão para produção. Hoje é o caso do **Headcount**
(`routers/headcount.py`, modelos `HeadcountOrganograma`/`HeadcountNo`,
`scripts/migrar_headcount.sql` e a tela no `index.html`). Por isso a `main`
divergiu da `develop`: os commits já publicados existem nas duas com o mesmo
título e hashes diferentes, e um `git merge --ff-only develop` falha. Juntar a
`develop` inteira levaria junto o que não deve ir.

**Levar commits para a `main`.** Use um *worktree* temporário: trocar de branch
dentro de `arq-rsia-dev` mudaria na hora os arquivos servidos pelo site de dev.

```bash
cd /home/administrator/arq-rsia-dev
git fetch origin

# Commits da develop cujo título ainda não existe na main (o cherry-pick
# mantém o título). A lista também traz o que é só da develop (ex.: Headcount):
# escolha apenas o que vai.
awk -F'\t' 'NR==FNR{publicado[$0]=1;next} !($2 in publicado)' \
  <(git log --format=%s origin/main) \
  <(git log --reverse --no-merges --format='%h%x09%s' origin/main..develop)

git worktree add /tmp/arq-rsia-main origin/main
cd /tmp/arq-rsia-main
git cherry-pick -x <hash1> <hash2>      # do mais antigo para o mais novo

# Em conflito: mantenha apenas o que pertence aos commits levados (nada do
# Headcount), depois `git add <arquivo>` e `git cherry-pick --continue`.

(cd backend && /home/administrator/arq-rsia-dev/backend/.venv/bin/python -m pytest -q)
git push origin HEAD:main

cd /home/administrator/arq-rsia-dev
git worktree remove /tmp/arq-rsia-main
git branch -f main origin/main          # atualiza a referência local da main
```

- **Compare por título, não por `git cherry`.** Um commit ajustado para
  resolver conflito continua aparecendo como pendente no `git cherry`, que
  compara conteúdo. Por isso não altere o título ao fazer o cherry-pick.
- **Use `-x`.** Ele grava "(cherry picked from commit …)" na mensagem e liga
  cada commit da `main` ao original da `develop`:
  `git log origin/main --grep="cherry picked from commit <hash>"`.
- **Confira o que entrou** antes do push: `git diff --stat origin/main HEAD`
  não deve listar arquivos do que ficou de fora (ex.: `headcount.py`).
- **O `deploy.sh` não muda.** Ele publica o que estiver em `origin/main`.
- **Quando o Headcount for liberado** para produção (aplicando
  `migrar_headcount.sql`), leve os commits dele do mesmo jeito. Os hashes
  continuarão diferentes; para voltar a um fluxo por merge, primeiro alinhe as
  branches com um merge comum de `main` em `develop`.

O `deploy.sh` confere que a pasta de produção está limpa, lista os commits que
vão entrar, **bloqueia** se `backend/requirements.txt` mudou (instalar as
dependências no Python da produção antes) ou se `backend/app/models.py` mudou
(aplicar os `ALTER TABLE` documentados em "Como rodar localmente" e rodar de novo com
`--migracoes-aplicadas`), roda a suíte de testes numa cópia temporária da
nova versão, faz backup do banco de produção e só então atualiza o código,
reinicia os serviços e confere se voltaram. Se os testes falharem, nada é
publicado.

IA: servidor Ollama próprio na rede interna (`OLLAMA_URL` no `.env`), modelo
`qwen3:4b-instruct`. O painel oferece os modos **Automático** (IAAP local,
depois o secundário), **IAAP local**, **Modelo secundário** e **Secundário,
depois local**. Para habilitar o secundário, configure uma API
OpenAI-compatible com `LLM_SECONDARY_URL`, `LLM_SECONDARY_MODEL` e, quando o
servidor exigir, `LLM_SECONDARY_API_KEY`. Em Automático, dados só deixam a
rede local se o Ollama falhar ou devolver uma resposta inválida e houver um
secundário configurado. **Só o admin escolhe o modo**, pelo seletor "IAAP"
no topo do painel (os demais perfis não veem o seletor), e a escolha vale
para as próximas análises de **todos os usuários**: fica salva no servidor
(tabela `configuracoes_sistema`, chave `ia.modo_llm`, criada automaticamente
na inicialização da API) e cada troca é registrada na Auditoria. Sem escolha
salva, vale `LLM_DEFAULT_MODE` do `.env`. As rotas ignoram qualquer modo
enviado pelo navegador (o antigo cabeçalho `X-LLM-Mode`); trabalhos já na
fila mantêm o modo com que foram pedidos. Se o secundário deixar de estar
configurado depois de escolhido, o sistema volta ao Automático.
Em **Configurações › Modelos da IAAP** o admin pode dar a cada tarefa
(aderência, sugestão de vagas, importação, índice da busca etc.) um modo ou
uma sequência própria; as demais seguem o modo geral. A tela mostra o tempo
médio de cada provedor nos últimos 30 dias (`execucoes_llm`). A escolha fica
em `configuracoes_sistema` (chave `ia.modo_tarefa.<tarefa>`, sem migração) e
cada troca vai para a Auditoria. O catálogo de tarefas é `TAREFAS_IAAP` em
`app/llm_gateway.py`; uma tarefa nova precisa entrar nele e usar
`modo_da_tarefa`/`modo_llm_tarefa`. Se uma tarefa depender de um secundário
que deixou de estar configurado, ela volta ao modo geral.
Modelos que contabilizam raciocínio interno no limite de saída podem usar
`LLM_SECONDARY_MIN_OUTPUT_TOKENS` (`4096` para o Gemini 2.5), evitando respostas
truncadas sem obrigar o modelo a consumir todo esse teto. O raciocínio interno
é controlado por `LLM_SECONDARY_REASONING_EFFORT` (`none`, `low`, `medium`,
`high`; vazio = padrão do provedor), e o padrão é `none`. No padrão dinâmico,
o Gemini 2.5 Flash chegou a gastar ~3.900 dos 4.096 tokens raciocinando e
cortava o JSON no meio, o que aparecia como "Expecting ',' delimiter". Uma
resposta cortada (`finish_reason: length`) agora gera um erro explícito.

CORS: `CORS_ALLOWED_ORIGINS` no `.env` — lista (separada por vírgula) das
origens (protocolo+host+porta) autorizadas a chamar a API pelo navegador; sem
isso, cai no padrão de desenvolvimento local (`localhost`/`127.0.0.1:8090`).
Em produção está configurado com a origem real do painel/site de vagas.

### Backup e restauração

`backend/scripts/backup_postgres.py` (lógica em `backend/app/backup.py`) gera
dump PostgreSQL em formato custom, valida-o com `pg_restore --list` e aplica a
retenção em `backend/backups/` (diretório ignorado pelo Git).

**Agendamento.** Dias da semana, horários e retenção (padrão: todo dia às
02:15, 30 dias) são definidos em Configurações › Backup › Agendamento e
guardados no banco (`backend/app/backup_agendamento.py`). O timer
`deploy/arq-rsia-backup.timer` só verifica a cada 5 minutos, rodando
`backup_postgres.py --agendado`, que gera o backup quando chega um horário
ainda não atendido (inclusive um perdido com o servidor desligado). Sem
`--agendado`, o script gera o backup na hora.

**Cópia no SharePoint.** Às 02:45, depois do backup local, o timer
`deploy/arq-rsia-sharepoint.timer` roda `scripts/enviar_sharepoint.py`
(`backend/app/sharepoint_backup.py`), que envia para a pasta configurada:

- `banco/`: os backups diários `arq-rsia-*.dump` ainda não enviados; os mais
  antigos que `SHAREPOINT_RETENCAO_BANCO_DIAS` (padrão 90) são apagados lá;
- `curriculos/`: espelho de `backend/storage/curriculos` — envia os novos ou
  alterados e apaga os que saíram do sistema (currículo substituído), que vão
  para a lixeira do SharePoint.

O card de Backup em Configurações mostra o resultado da última cópia e tem
"Enviar ao SharePoint agora". Configuração no `.env`:

```bash
SHAREPOINT_SITE=arqplastcombr.sharepoint.com:/sites/SP_TI
SHAREPOINT_BIBLIOTECA=TI                       # trecho da URL da biblioteca
SHAREPOINT_PASTA=99 - BACKUPS/04 - SISTEMA RSIA
SHAREPOINT_RETENCAO_BANCO_DIAS=90
```

Pré-requisitos no Microsoft 365: permissão de aplicação **`Sites.Selected`**
no App Registration `GRAPH_*` e acesso de escrita do app **somente** ao site
de destino (`POST /sites/{site}/permissions` com `roles: ["write"]`, feito por
um administrador pelo Graph Explorer ou `Grant-PnPAzureADAppSitePermission`).
Instalação do timer:

```bash
sudo cp deploy/arq-rsia-sharepoint.service deploy/arq-rsia-sharepoint.timer /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now arq-rsia-sharepoint.timer
```

A tela **Configurações** do painel (só para `admin`) expõe backup e
restauração pela interface, além do agendamento automático:

- **Fazer backup agora** — gera uma cópia extra a qualquer momento
  (`POST /api/sistema/backups`), registrada na Auditoria.
- **Restaurar** — escolhe um backup já existente no servidor (não aceita
  upload de arquivo externo), exige digitar a frase exata "RESTAURAR BACKUP"
  e substitui **todos os dados atuais** pelo conteúdo do backup escolhido
  (`POST /api/sistema/restaurar`). Antes de restaurar, o sistema sempre gera
  automaticamente um backup de segurança do estado atual. Como o
  `pg_restore --clean` precisa de lock exclusivo para recriar cada tabela,
  o endpoint encerra à força qualquer outra conexão ativa no banco (inclusive
  de outros recrutadores logados) antes de rodar — por isso a restauração é
  uma ação de manutenção que **desconecta todo mundo**. Ao final, a própria
  API se reinicia sozinha (o systemd tem `Restart=on-failure`; o processo sai
  com código de erro de propósito, sem precisar de sudo/systemctl). O registro
  da restauração fica tanto em `backend/backups/restauracoes.log` (sobrevive
  mesmo que o restore falhe no meio) quanto na Auditoria (gravado só depois
  do restore terminar, já que um evento gravado antes seria apagado pelo
  próprio `--clean`).

A restauração por linha de comando continua funcionando igual, para quando a
API não está de pé: `pg_restore --clean --if-exists --no-owner -d
<URL_DA_BASE> backend/backups/arq-rsia-AAAAMMDD-HHMMSS.dump`.

## Autenticação

Dois públicos completamente separados, cada um com seu próprio JWT (claim
`"tipo"`: `"recrutador"` ou `"candidato"`, para não haver confusão entre as
duas tabelas — ambas usam IDs autoincrementais a partir de 1):

- **Recrutador** (`/api/auth/*`) — login local (e-mail/senha) **ou** login
  corporativo via Active Directory (bind direto contra `192.168.2.250` /
  `ARQHV01`, domínio `arqplast.local`). Perfis: `recrutador` e `admin` (admin
  acessa a tela "Gerenciar usuários" no painel). Desativar uma conta
  (`Recrutador.ativo=false`) corta o acesso imediatamente, mesmo com um JWT
  ainda válido.
- **Candidato** (`/api/candidatos/*`) — cadastro **sem senha** no site
  público: identificado por e-mail/CPF; uma segunda candidatura com os mesmos
  dados atualiza o cadastro existente em vez de duplicar.

### Perfis de acesso

Em **Gerenciar usuários**, o admin pode criar perfis de acesso e atribuí-los
aos usuários. Cada perfil tem toggles de **Ver** e **Editar** para Dashboard,
Vagas, Perfis de Vaga, Pipeline, Banco de Talentos e Agenda de Entrevistas;
marcar Editar também habilita automaticamente a visualização. O perfil Admin
é criado pelo sistema com acesso total e não pode ser alterado. Quem só tem
Ver numa tela não vê os botões de criar/editar/excluir/arrastar/gerar IA
daquela tela no painel (o backend já bloqueava a ação; a UI evita nem
oferecer o botão).

O perfil institucional **Recrutador** recebe obrigatoriamente ao menos
`visualizar` em `agenda_entrevistas`, inclusive nas bases existentes durante a
inicialização da API. Nesse nível ele vê calendário, compromissos, tooltips e
detalhes, mas não pode criar, arrastar, reagendar, cancelar ou concluir uma
entrevista. Essas ações continuam exigindo `editar` no front-end e no backend.

**Talent IAAP** (`talent_iaap`) não é concedida a nenhum perfil por padrão,
porque cada busca é cobrada: `visualizar` abre a tela e reabre buscas do
histórico (sem custo); `editar` faz buscas novas e "buscar mais". Importar um
perfil exige `editar` na Talent IAAP **e** no Banco de Talentos, e inscrevê-lo
numa vaga exige também `editar` no Pipeline. O admin sempre tem acesso.

## Principais endpoints da API

| Recurso | Rotas |
|---|---|
| Vagas | `GET/POST /api/vagas`, `GET/PUT/DELETE /api/vagas/{id}`, `POST /api/vagas/{id}/clonar` (devolve somente o modelo da cópia; não persiste), `POST /api/vagas/{id}/visualizar` (público, sem auth), `GET /api/areas`, `GET /api/stats` |
| Perfis de vaga | `GET/POST /api/perfis-vaga`, `PUT/DELETE /api/perfis-vaga/{id}`, `POST /api/perfis-vaga/gerar-descricao` (IA, streaming) |
| Configuração de IA | `GET /api/ia/configuracao` (autenticado; inclui `modo_atual`), `PUT /api/ia/configuracao/modo` (admin; `{"modo": "automatico" | "local" | "secundario"}`, vale para todos), `GET /api/ia/execucoes` (admin; rastreabilidade técnica) |
| Auth recrutador | `POST /api/auth/login`, `GET /api/auth/me`, `POST /api/auth/trocar-senha` |
| Recrutadores (admin) | `GET/POST /api/recrutadores`, `PUT/DELETE /api/recrutadores/{id}` |
| Candidatos | `POST /api/candidatos/cadastro` (multipart, com currículo; única forma de o candidato se inscrever — não há login de candidato), `GET /api/candidatos` (Banco de Talentos), `GET /api/candidatos/{id}`, `GET /api/candidatos/{id}/curriculo`, `GET /api/candidatos/contagem-por-area`, `POST /api/candidatos/{id}/inscrever` (`vaga_id`; inscreve em vaga publicada direto em Inscritos — botão direito no Banco de Talentos; exige editar Banco de Talentos e Pipeline), `POST /api/candidatos/{id}/marcar-revisado`, `POST /api/candidatos/busca-inteligente` |
| Candidaturas / Pipeline | `GET /api/candidaturas?vaga_id=`, `PUT /api/candidaturas/{id}` (mudança de etapa — exige `tipo_reprovacao` e `motivo_reprovacao` ao reprovar, aceita `observacao_analise` ao mover para "Analisados", `observacao_banco_talentos` ao mover para "Banco de Talentos" e os dados da entrevista ao mover para "Entrevista"; bloqueia Entrevista→Proposta manual e saídas de "Integração" para Reprovado/Banco de Talentos), `POST /api/candidaturas/{id}/observacoes` (adiciona uma anotação à etapa atual sem movimentar o candidato), `GET /api/candidaturas/vagas-resumo`, `GET /api/candidaturas/stats`, `POST /api/candidaturas/{id}/analisar-aderencia` (IA, streaming, com cache) |
| Agenda de Entrevistas | `GET /api/entrevistas?inicio=&fim=`, `POST /api/entrevistas` (entrevista adicional numa candidatura já em "Entrevista"; aceita `enviar_outlook` e `participantes`), `PUT /api/entrevistas/{id}` (reagendar; `participantes` opcional), `PUT /api/entrevistas/{id}/status` (realizada com `avancar_pipeline` ou `reprovar`+`tipo_reprovacao`+`motivo_reprovacao`, `anotacoes` opcional, cancelada/não compareceu), `POST /api/entrevistas/{id}/outlook/sincronizar` (envia ou reenvia ao Outlook), `GET /api/entrevistas/{id}/roteiro`, `POST /api/entrevistas/{id}/roteiro?forcar=` (roteiro da IAAP, na fila), `GET /api/entrevistas/{id}/parecer`, `POST /api/entrevistas/{id}/parecer?forcar=` (`anotacoes`; parecer IAAP salvo no histórico) |
| Configurações | `GET /api/sistema/tipos-reprovacao` (recrutador autenticado), `POST /api/sistema/tipos-reprovacao` (somente admin), `GET /api/sistema/agenda-outlook` (recrutador autenticado), `PUT /api/sistema/agenda-outlook/participantes-padrao` (somente admin), `GET`/`PUT /api/sistema/email-curriculos`, `POST /api/sistema/email-curriculos/testar`, `POST /api/sistema/email-curriculos/processar`, `GET /api/sistema/email-curriculos/historico` (currículos por e-mail, somente admin), `GET /api/sistema/backups`, `POST /api/sistema/backups` (gera backup agora), `GET /api/sistema/backups/{arquivo}/download`, `POST /api/sistema/backups/importar` (multipart, só guarda o arquivo), `POST /api/sistema/restaurar` (`nome_arquivo` + `confirmacao`, substitui todos os dados e reinicia a API; operações de backup/restauração são somente admin) |
| Talent IAAP | `GET /api/talent-iaap/status` (configuração e gasto do mês), `POST /api/talent-iaap/buscar` (`consulta` ou `filtros`, `fontes` `exa`/`icypeas`, `quantidade`, `busca_id` para "buscar mais" — a página da Icypeas fica guardada no servidor; cobra saldo do treg), `GET /api/talent-iaap/buscas`, `GET /api/talent-iaap/buscas/{id}` (reabre sem custo), `POST /api/talent-iaap/buscas/{id}/importar` (`fonte`, `id_externo`, `email` opcional, `confirmacao_lgpd`, `confirmar_homonimo`) |
| Auditoria (admin) | `GET /api/auditoria?limite=&entidade=` (padrão 200, máximo 1000, do mais recente para o mais antigo) |

Vagas não publicadas só aparecem para quem tem permissão de Vagas — a rota
pública (sem token, ou `status` diferente do informado) sempre cai para
`status=publicada` (ver `GET /api/vagas` e `GET /api/vagas/{id}`).

## Painel do recrutador (`index.html`)

SPA de arquivo único (uma `<script>` grande, sem framework). Telas: Dashboard
(indicadores de conversão, tempo por etapa e reprovações — a trilha de
eventos completa fica na tela própria de Auditoria, exclusiva de
administradores: log em console escuro, uma linha por evento com data/hora
com segundos, ação colorida por tipo — verde criação, azul alteração,
vermelho exclusão/restauração, âmbar backup —, origem, responsável e
mensagem; busca com destaque do termo, filtros por origem, ação e
responsável, e os últimos 200/500/1000 eventos), Cadastro de Vagas
(formulário completo com validação, preview de anúncio, Turno em seletor
suspenso, botão "Divulgar" com WhatsApp/e-mail/copiar link, atalho "Ver
candidatos do Banco de Talentos nesta área" ao escolher a área), Perfis de
Vaga (templates reaproveitáveis + botão "Sugerir com IAAP" para gerar a
descrição do cargo com IA), Vagas Cadastradas (lista filtrável por status,
com visualizações e contagem de candidatos), Pipeline de Contratações
(Kanban por vaga), Agenda de Entrevistas (calendário — ver seção própria
abaixo) e Banco de Talentos (todos os candidatos já cadastrados, com filtros
e download de currículo). Admin também vê "Gerenciar usuários".

### Padrão visual para Ativo/Inativo

Toda função atual ou futura que permita selecionar diretamente um estado
binário **Ativo/Inativo** deve usar o componente de toggle
`.ad-status-toggle`, em vez de checkbox comum, select ou badge clicável. O
estado ativo usa o trilho verde (`#16a34a`) e o inativo usa o trilho cinza,
sempre acompanhado do texto visível **Ativo** ou **Inativo**.

O comportamento também faz parte do padrão:

- salvar a alteração imediatamente ao acionar o toggle;
- desabilitar o controle enquanto a requisição estiver em andamento;
- exibir uma confirmação após o salvamento;
- em caso de erro, restaurar o estado anterior e mostrar o motivo;
- preservar os demais campos já salvos quando o endpoint exigir o objeto
  completo;
- impedir que o clique no toggle dispare seleção, abertura ou outra ação da
  linha que o contém;
- oferecer uso por teclado, foco visível e descrição `aria-label` indicando
  o estado e a ação disponível;
- respeitar as permissões e validações do backend e registrar a alteração na
  Auditoria quando ela modificar uma configuração administrativa.

Badges de situação continuam sendo usados quando o estado é apenas
informativo ou não pode ser alterado naquele local. Nas situações editáveis,
o toggle é o padrão único. As implementações de referência estão nas telas
Gerenciar usuários, Alertas, Backup › Agendamento, Convites do Outlook e
Currículos por e-mail.

A vaga mantém vínculo permanente com o Perfil de Vaga por ID (o perfil
define a Área e preenche título, área, descrição e requisitos); tipo de
contrato e modalidade são campos separados (ex.: `PJ · Prazo determinado`).
Vagas com status `encerrada` não podem mais ser editadas.

Na lista, **Clonar** abre uma nova vaga preenchida no formulário e força o
status inicial `rascunho`. A cópia não aparece em Vagas Cadastradas antes do
salvamento. Ao salvar, a API preserva o retrato dos pesos e critérios da vaga
original, cria o código, registra a auditoria de clonagem e só então oferece o
reaproveitamento assistido de candidatos elegíveis.

Fluxo de status da vaga (`Vaga.status`):

```
rascunho → aguardando_aprovacao → aprovada → publicada → pausada/encerrada/cancelada
```

Somente vagas com status `publicada` aparecem no site público. `Vaga.quantidade`
é o total de posições originalmente aberto (editável); `quantidade_preenchida`
conta quantas estão ocupadas por candidatos em aprovado/em admissão/integração;
`quantidade_disponivel` (calculada) é a diferença entre as duas. Reduzir a
quantidade total para um valor abaixo do já preenchido é bloqueado.

Fluxo de etapas do Pipeline (`Candidatura.status`) — sequencial, sem pular
etapas (validado tanto no backend quanto no front-end), exceto "Reprovado" e
"Banco de Talentos", que são destinos especiais alcançáveis a partir de qualquer
etapa ativa (por arraste manual no Kanban ou, no caso de "Banco de
Talentos", também automaticamente — ver abaixo):

```
Inscritos → Analisados IAAP → Analisados → Entrevista → Proposta → Aprovado → Em admissão → Integração
                                                                                              (Reprovado ou Banco de Talentos, a qualquer momento)
```

O recrutador pode **regredir** uma candidatura de qualquer etapa posterior
para uma etapa anterior até o limite de **Analisados**, arrastando o card no
Kanban. A regressão exige uma justificativa, gravada como uma nova movimentação
no histórico e no log de auditoria. Ao sair de Aprovado, Em admissão ou
Integração para uma etapa que não ocupa posição, a vaga é liberada e reaberta
automaticamente quando aplicável. Retornar para Entrevista não cria um novo
agendamento; entrevistas adicionais são marcadas pela Agenda.
Candidatos em Reprovado ou Banco de Talentos podem ser reintegrados somente
em Analisados, seguindo a mesma exigência de justificativa.
Os cards exibem a data de inscrição e a data/hora da última atualização da
candidatura, calculada pela movimentação ou observação mais recente do
histórico.
Ao lado do seletor de vaga, o Pipeline possui uma busca instantânea por nome
do candidato. O filtro ignora acentos e diferenças entre letras maiúsculas e
minúsculas e atualiza as colunas e os indicadores sem alterar os dados.
No menu de botão direito de um card com currículo, usuários com permissão de
edição no Pipeline podem escolher **Enviar currículo pelo WhatsApp**. O modal
prepara o arquivo protegido e uma mensagem com nome do candidato e cargo da
vaga destacado em negrito no WhatsApp. Dispositivos compatíveis usam o compartilhamento nativo com o arquivo;
no desktop, o sistema baixa o currículo e abre o WhatsApp Web com o texto
pronto, pois links `wa.me` não permitem anexar arquivos automaticamente.
A automação do anexo pelo número corporativo via API oficial do WhatsApp
Business está registrada como melhoria futura em `PENDENCIAS_TECNICAS.md` e
não faz parte da implementação atual.

"Analisados IAAP" é preenchida automaticamente ao rodar a análise de
aderência de currículo com IA a partir de "Inscritos" (ver abaixo) — também
pode ser alcançada manualmente por arraste no Kanban, como qualquer outra
etapa. Mover um candidato para "Entrevista" exige preencher o agendamento
(data, horário, entrevistador, modalidade, local/link) num diálogo — isso
cria a entrevista na Agenda (ver seção própria abaixo). Avançar de
"Entrevista" para "Proposta" só é possível marcando a entrevista como
"Realizada" e aprovando na Agenda de Entrevistas (ver seção própria abaixo)
— um arraste manual do card no Kanban para "Proposta" é bloqueado, para
garantir que o avanço sempre reflita o resultado real da entrevista. Reprovar
um candidato exige selecionar um tipo e informar uma justificativa. Ambos
ficam salvos na candidatura e visíveis no histórico e no Banco de Talentos
caso o mesmo candidato apareça numa vaga futura. Os tipos iniciais são
**Reprovação pela Diretoria** e **Sem experiência na indústria de plástico**;
administradores podem cadastrar novas opções na tela Configurações. Um
candidato em "Integração" não pode ser movido para "Reprovado" nem para
"Banco de Talentos" — já passou por toda a aprovação e está se integrando na
empresa. Mover um candidato para "Analisados" aceita uma observação opcional
do recrutador (visível no histórico do candidato). Ao mover de "Proposta"
para "Aprovado", o painel também abre um diálogo para registrar uma observação
opcional, vinculada à etapa "Proposta" no histórico. Nesse mesmo diálogo, o
recrutador pode reprovar o candidato diretamente; nesse caso, o texto é
obrigatório e fica registrado como motivo da reprovação.
Ao mover manualmente para "Banco de Talentos", o painel abre um diálogo para
registrar uma observação opcional com o motivo da movimentação; o texto fica
vinculado a essa etapa no histórico. Movimentações automáticas continuam
registrando o motivo de encerramento das posições da vaga.
O mesmo diálogo permite aplicar o black flag **Desistente**. O marcador fica
persistido no candidato, aparece nos cards do Pipeline no mesmo padrão visual
do alerta “Já trabalhou na Arqplast” e também é registrado na observação do
histórico da movimentação. No modal de Histórico, o texto é preservado e um
badge **Desistente** aparece ao lado do badge **Banco de Talentos**. Quando
alguém em "Aprovado" ou "Em admissão" vai
para o Banco de Talentos, a posição ocupada é devolvida automaticamente à vaga.

Cada mudança de etapa é registrada no histórico do candidato (visível na
tela "Histórico", por candidatura) junto com quem alterou e, quando houver,
a observação feita naquele momento (motivo da reprovação, anotações da
entrevista, observação da análise, ou o motivo de um não comparecimento) —
lido como uma linha do tempo completa do processo seletivo.
Em qualquer etapa, inclusive Reprovado e Banco de Talentos, um perfil com
permissão para editar o Pipeline pode usar **Adicionar observação** no menu do
botão direito, junto de Histórico e Visualizar currículo. Quando o candidato
tem mais de um processo, o diálogo permite escolher a vaga. Cada anotação cria
uma entrada cronológica igual a uma mudança de status, com data, hora, etapa e
responsável, sem movimentar o candidato e sem substituir observações anteriores.

Ao mover um candidato para "Aprovado", o sistema consome uma posição
disponível da vaga (`quantidade_preenchida += 1`). Ao zerar a disponibilidade,
a vaga muda automaticamente para `encerrada` e deixa de aceitar novas
candidaturas — mas **continua aparecendo no seletor do Pipeline** (destacada
com fundo vermelho na lista suspensa), já que outros candidatos daquela vaga
podem ainda precisar de atenção. Nesse momento, todo candidato que ainda
estivesse numa etapa anterior à aprovação (Inscritos, Analisados, Entrevista,
Proposta) é movido automaticamente para "Banco de Talentos" — não há mais
posições para ele nesta vaga específica, mas ele continua disponível para
futuras oportunidades (tela Banco de Talentos). Se um candidato que já estava
aprovado/em admissão/integração for reprovado depois, a posição volta a ficar
disponível automaticamente — e se a vaga estava `encerrada` só por falta de
posição, ela é republicada (`publicada`) na hora. O seletor do Pipeline
mostra tanto a quantidade de candidatos quanto as vagas ainda disponíveis.

Não confundir a etapa "Banco de Talentos" do Kanban (por vaga, alcançada
automaticamente quando a vaga esgota ou manualmente por arraste) com a tela
**Banco de Talentos** (candidatos cadastrados, ver seção própria abaixo) —
são conceitos relacionados mas distintos.

### Agenda de Entrevistas

Calendário (visões Mês e Semana, sem biblioteca externa) com as entrevistas
agendadas de todos os processos seletivos — modelo `Entrevista`, uma
candidatura pode ter várias (ex.: 1ª fase RH, 2ª fase técnica).

O perfil padrão **Recrutador** sempre visualiza esta tela em modo somente
leitura. Para usar as ações descritas abaixo, o perfil precisa da permissão
`agenda_entrevistas=editar`; a API aplica a mesma separação entre consulta e
alteração, independentemente do que estiver visível no navegador.

- **Agendar**: a primeira entrevista de uma candidatura nasce ao arrastar o
  card para "Entrevista" no Pipeline (diálogo obrigatório); entrevistas
  adicionais para quem já está nessa etapa são criadas pelo botão
  "+ Nova entrevista" da própria Agenda, ou clicando num dia (Mês) ou horário
  vazio (Semana) do calendário. As modalidades aceitas são **Presencial**,
  **Online** e **Telefone**; o campo complementar guarda endereço, link ou
  número de telefone, conforme a modalidade escolhida.
- **Reagendar**: arrastando o card para outro dia/horário no calendário, ou
  editando a data/horário no diálogo de detalhe (clique no card).
  Agendar/reagendar em um dia anterior ao atual é bloqueado (front e backend),
  mas um horário já ocorrido no dia de hoje é aceito para permitir lançamentos
  e anotações retroativas do mesmo dia.
- **Realizada**: abre um campo de anotações (opcional) e três decisões —
  **Manter em Entrevista** (conclui essa entrevista sem mudar a etapa e libera
  um novo agendamento), **Enviar para Proposta** (verde, avança a candidatura)
  ou **Reprovar** (vermelho, exige motivo e pula "Proposta"). Cada entrevista
  realizada cria sua própria entrada no histórico com data, entrevistador e
  anotações, preservando separadamente a 1ª, 2ª e demais entrevistas.
  Quando o candidato é mantido em Entrevista, o menu de botão direito do card
  no Pipeline oferece **Agendar nova entrevista** e abre o mesmo diálogo da
  Agenda com o candidato já selecionado.
- **Cancelada / Não compareceu**: devolve a candidatura para "Analisados" se
  ela ainda estiver em "Entrevista", registrando no histórico do candidato a
  data da entrevista perdida. Se uma nova entrevista for agendada depois para
  o mesmo candidato, a entrevista antiga sai da Agenda — a informação já fica
  preservada no histórico, sem poluir o calendário.
- **Saída da etapa pelo Pipeline**: ao reprovar, mover para o Banco de
  Talentos (inclusive automaticamente, quando a vaga esgota) ou regredir a
  etapa, as entrevistas ainda agendadas do candidato são canceladas e saem da
  Agenda (e do Outlook). Registros antigos que ficaram para trás são
  corrigidos por `backend/scripts/cancelar_entrevistas_orfas.py` (sem
  argumentos só lista; `--aplicar` cancela).
- **Roteiro (IAAP)**: no diálogo de detalhe, "Gerar roteiro com IAAP" monta
  de 6 a 10 perguntas a partir dos pontos de atenção, pontos fortes e resumo
  da análise de aderência da candidatura e dos requisitos da vaga (o
  currículo inteiro não entra no prompt). Exige uma análise de aderência
  salva. Cada pergunta traz objetivo, referência e sinais de boa resposta e
  de alerta; "Copiar" leva o roteiro em texto. O roteiro fica salvo por
  entrevista e roda na mesma fila do trabalhador da aderência
  (`Entrevista.roteiro_status`). Se a análise for refeita depois, o roteiro
  aparece como desatualizado. Tarefa `entrevistas.roteiro` em Configurações ›
  Modelos da IAAP.
- Cor por status (agendada/realizada/cancelada/não compareceu — mesma
  legenda do calendário), tooltip customizado ao passar o mouse (candidato,
  vaga, horário, entrevistador, modalidade/local, status).

### Integração com o Outlook

Ao agendar uma entrevista (no Pipeline, em "+ Nova entrevista" ou pelo
calendário), o compromisso é criado na **agenda Outlook de quem agendou**, e os
participantes escolhidos (ex.: diretoria) recebem o **convite** do próprio
Exchange. Quem aceita passa a ter a entrevista na própria agenda. O candidato
nunca é convidado. A lógica fica em `backend/app/outlook_agenda.py`:

- **Participantes**: o admin define uma lista padrão em **Configurações**
  (chave `agenda.participantes_padrao` em `configuracoes_sistema`). Ela vem
  pré-marcada em cada agendamento e pode ser ajustada ali, ou depois no
  detalhe da entrevista. Só são aceitos e-mails de `OUTLOOK_DOMINIOS_PERMITIDOS`.
- **Reagendar** atualiza o evento, e o Exchange avisa os convidados.
  **Cancelada** e **Não compareceu** cancelam o evento, assim como a saída do
  candidato da etapa Entrevista pelo Pipeline (reprovação, Banco de Talentos
  ou regressão). **Realizada** mantém o evento como registro.
- **Online** gera uma reunião do Teams. O link volta para o campo
  local/link da entrevista, a menos que o recrutador tenha informado outro.
- **Não bloqueia**: a entrevista é salva primeiro e o envio roda em segundo
  plano. O resultado aparece no detalhe da entrevista (`outlook_status`:
  enviado, falha com o motivo e o botão "Tentar novamente", ou cancelado) e na
  Auditoria. Se o evento for apagado à mão no Outlook, o próximo reagendamento
  o recria.

**Pré-requisitos (administrador do Microsoft 365).** A integração reaproveita o
App Registration já usado pelo pipeline-ai para enviar e-mails (credenciais
`GRAPH_TENANT_ID`/`GRAPH_CLIENT_ID`/`GRAPH_CLIENT_SECRET`, fluxo client
credentials), mas precisa de mais uma permissão:

1. No Azure (Entra ID) → App registrations → o app → API permissions,
   adicione **Microsoft Graph → Application → `Calendars.ReadWrite`** e clique
   em **Grant admin consent**. Sem isso, o envio falha com "Sem permissão".
2. Recomendado: como uma permissão de aplicação alcança a agenda de qualquer
   caixa do tenant, restrinja-a às caixas dos recrutadores com uma
   *Application Access Policy* do Exchange Online (ou RBAC for Applications),
   ligada a um grupo de segurança habilitado para e-mail (ex.: "RH-Recrutamento").
   Os participantes não precisam estar no grupo.

**Configuração** (`backend/.env`): `OUTLOOK_AGENDA_HABILITADA=true`, as três
variáveis `GRAPH_*`, e opcionalmente `OUTLOOK_DURACAO_PADRAO_MIN` (60),
`OUTLOOK_DOMINIOS_PERMITIDOS` (`arqplast.com.br`) e `PAINEL_URL` (link no
corpo do convite). No **desenvolvimento**, defina
`OUTLOOK_REDIRECIONAR_CONVITES_PARA=<seu e-mail>`: todos os convites vão para
esse endereço em vez da diretoria (a lista original aparece no corpo do
convite). O organizador continua sendo a caixa real de quem agendou. O
recrutador precisa ter o e-mail corporativo cadastrado; contas locais sem
caixa ficam com "Falha no envio".

### Currículos por e-mail

Uma pasta da caixa de seleção (ex.: `selecao@arqplast.com.br`, pasta
"Currículos") é lida periodicamente e cada anexo PDF/DOC/DOCX é importado (scan passa por OCR) para o
Banco de Talentos pelo **mesmo fluxo da importação manual**: a IAAP extrai o
cadastro (mesmo prompt), os dados pessoais passam pela mesma normalização, e o
candidato recebe a verificação de passagem pela empresa, o índice da busca
inteligente e as sugestões de vagas. A lógica fica em
`backend/app/email_curriculos.py`:

- **Sem revisão prévia**: o candidato entra com `origem="email"` e
  `revisao_pendente`. No Banco de Talentos aparece o selo "E-mail – revisar"
  (filtro "Origem → Revisão pendente"); salvar a edição ou "Marcar como
  revisado" no detalhe remove o selo.
- **Já cadastrado** (mesmo e-mail ou CPF): só o arquivo do currículo é trocado
  e o índice refeito; o cadastro revisado não muda. Fica na Auditoria.
- **E-mail do candidato**: o do currículo; se faltar, o remetente — exceto
  quando o remetente é interno (`OUTLOOK_DOMINIOS_PERMITIDOS`, currículo
  encaminhado pelo RH), caso em que o anexo vai para "Com erro".
- **Pastas**: a mensagem vai para a subpasta "Processados" ou "Com erro" da
  pasta de entrada (criadas automaticamente). Falha da IAAP é temporária: a
  mensagem fica e é tentada nas próximas leituras, até 3 vezes.
- **Histórico**: cada anexo vira um registro em `email_importacoes`, listado
  em Configurações; o Internet-Message-ID evita importar a mesma mensagem duas
  vezes.

**Configuração** (Configurações → "Currículos por e-mail", somente admin):
caixa, pasta (ex.: `Currículos` ou `Caixa de Entrada/Currículos`), intervalo
(5, 15, 30 ou 60 min) e habilitar. "Testar conexão" confere a caixa e a pasta;
"Processar agora" lê na hora. Habilitar declara a caixa como canal autorizado
de recebimento de currículos (equivale à confirmação da importação manual).

**Pré-requisitos (administrador do Microsoft 365).** Mesmo App Registration
`GRAPH_*` da Agenda, com mais uma permissão:

1. API permissions → **Microsoft Graph → Application → `Mail.ReadWrite`**
   (ler e mover as mensagens) → **Grant admin consent**.
2. **Obrigatório antes de habilitar em produção**: uma *Application Access
   Policy* (ou RBAC for Applications) do Exchange Online restringindo o app à
   caixa de seleção — sem ela, a permissão de aplicação alcança qualquer caixa
   do tenant.
3. Na caixa, criar a pasta de entrada e uma regra que mova para ela os
   e-mails com currículo.

**Migração e rotina** (uma única vez em cada ambiente):

```bash
psql "$DATABASE_URL" -f scripts/migrar_email_curriculos.sql
sudo cp deploy/arq-rsia-email-curriculos.service deploy/arq-rsia-email-curriculos.timer /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now arq-rsia-email-curriculos.timer
journalctl -u arq-rsia-email-curriculos.service   # resultado de cada leitura
```

O timer roda a cada 5 minutos e o script só lê a caixa quando o intervalo
configurado venceu; uma trava impede duas leituras ao mesmo tempo (timer e
"Processar agora"). Manual: `scripts/processar_email_curriculos.py --agora`.

### Importação em lote com o Claude como motor

Para importar uma pasta inteira de currículos sem usar a IAAP (como na
migração dos 157 currículos do RH Gestor em 23/09/2026), o próprio Claude
(Claude Code) faz a leitura e a avaliação, seguindo a skill
`.claude/skills/importacao-lote-curriculos`:

1. `scripts/preparar_lote_curriculos.py` extrai os textos, divide em lotes e
   gera as instruções a partir dos mesmos prompts da IAAP (cadastro,
   experiências, passagem pela Arqplast, compatibilidade com as vagas).
2. O Claude processa cada lote e grava `resultados/*.jsonl`.
3. `scripts/importar_lote_curriculos.py` valida tudo (simulação por padrão) e,
   com `--gravar`, grava pelo caminho do sistema: normalização, Auditoria
   ("Importação em lote (Claude)"), notas por critério com a rubrica de cada
   vaga, alerta de ex-colaborador, índice da busca e, com
   `--inscrever-elegiveis`, candidaturas em Inscritos. Candidatos já
   cadastrados são pulados; os novos ficam com `origem = "lote"`.

### Versionamento semântico

A versão do sistema segue `MAJOR.MINOR.PATCH` e tem como fonte única o campo
`version` do `package.json`. O painel a obtém pela rota autenticada
`GET /api/sistema/versao` e mostra `vX.Y.Z` no rodapé do menu lateral, acima
do e-mail e do perfil do usuário. O servidor estático bloqueia o acesso
direto a `package.json` e `package-lock.json`.

O incremento e o `CHANGELOG.md` são calculados pelos commits convencionais:

| Commit | Incremento |
|---|---|
| `fix: ...` | patch (`1.0.0` → `1.0.1`) |
| `feat: ...` | minor (`1.0.1` → `1.1.0`) |
| `feat!: ...` ou corpo com `BREAKING CHANGE:` | major (`1.1.0` → `2.0.0`) |
| `refactor:`, `docs:`, `chore:` | não incrementa automaticamente |

Instale as dependências locais uma vez com `npm ci`. Depois de concluir e
commitar uma entrega, execute na branch que será publicada:

```bash
npm run release          # escolhe major/minor/patch pelos commits
npm run release:dry-run  # apenas confere o resultado, sem alterar arquivos
git push --follow-tags   # envia o commit de release e a tag vX.Y.Z
```

Também existem `npm run release:patch`, `release:minor` e `release:major` para
forçar um incremento. O release atualiza `package.json` e `package-lock.json`,
gera o `CHANGELOG.md`, cria o commit `chore(release): X.Y.Z` e a tag `vX.Y.Z`.
Vale sempre a maior alteração desde a última tag.

Para iniciar o histórico sem reprocessar commits anteriores a esta adoção,
crie e envie uma vez a tag da versão inicial no commit que introduzir estes
arquivos:

```bash
git tag v1.0.0
git push origin v1.0.0
```

Como a publicação deste projeto seleciona commits numa `main` separada, rode
o release **no worktree da `main`, depois dos cherry-picks e dos testes**, e
só então use `git push --follow-tags`. Não é necessário build do frontend:
a API lê a versão instalada quando o usuário entra no painel; reiniciar os
serviços pelo deploy já publica o novo número.

### Notas de versão

Tela **Notas de versão** no menu lateral, aberta a todos os usuários logados
(sem permissão no perfil de acesso), no mesmo formato de console da tela
de Alertas: tipos à esquerda (novas funções, melhorias, correções), busca e
filtro por tela, lista das notas e, à direita, o que mudou, o passo a passo
de uso e quem pode usar. O menu mostra quantas notas o
usuário ainda não viu, e ao entrar no sistema aparece um aviso (uma vez por
sessão). O que cada um já viu fica no navegador (`localStorage`), por
usuário.

As notas ficam em `backend/app/notas_versao.json` e são servidas por
`GET /api/sistema/notas-versao`. **Toda entrega que muda algo visível ao
usuário acrescenta uma entrada no mesmo commit**, com os campos:

| Campo | Conteúdo |
|---|---|
| `id` | identificador único, ex.: `2026-10-04-roteiro-entrevista-iaap` |
| `data` | data da entrega, `AAAA-MM-DD` |
| `tipo` | `nova_funcao`, `melhoria` ou `correcao` |
| `titulo`, `tela`, `resumo` | o que mudou e onde |
| `como_usar` | lista de passos |
| `quem_pode` | opcional: permissão necessária |

`tests/test_notas_versao.py` valida a estrutura. A nota vai para a produção
junto com o código, por isso o usuário só a vê quando a função está
disponível no ambiente dele.

## Banco de Talentos

Lista todo candidato que já se cadastrou pelo site, com os processos
seletivos aos quais concorreu (histórico completo por processo, análise de
aderência quando houver, e o motivo de uma eventual reprovação). A "área de
interesse" do candidato é derivada das áreas das vagas às quais ele já se
candidatou (sem cadastro à parte) — filtrável na tela, e usada no atalho "Ver
candidatos desta área" do Cadastro de Vagas. Um selo destaca candidatos que já
participaram de mais de um processo seletivo. A tabela tem rolagem lateral
(colunas priorizadas com as informações mais relevantes primeiro); o
currículo não tem mais coluna própria — é visualizado e impresso, sempre com
autenticação, pelo menu de contexto (botão direito sobre o candidato) ou
pelo modal de detalhe. A primeira opção desse menu é **Detalhes**, que abre o
mesmo cadastro completo exibido pelo duplo clique no card ou na linha.

Cada coluna da tabela tem um filtro no modelo do AutoFiltro do Excel (botão
▾ no cabeçalho): classificar (texto de A a Z, números do menor para o maior,
datas da mais antiga para a mais nova — vazias sempre por último), limpar o
filtro da coluna, Filtros de Texto/Número/Data (contém, começa com, maior que,
entre, antes de…), pesquisa na lista de valores e caixas de seleção com
"(Selecionar Tudo)" e "(Vazias)" — ao pesquisar, "Selecionar Todos os
Resultados da Pesquisa" e "Adicionar seleção atual ao filtro". Como no Excel,
a lista de valores de uma coluna mostra só os valores das linhas que passam
pelos filtros das outras colunas, filtros de colunas diferentes se somam, e
marcar tudo equivale a não filtrar. O botão da coluna fica destacado (funil
e/ou seta) quando há filtro ou ordenação, e o cabeçalho mostra "Mostrando X
de Y candidatos". Os filtros da barra acima da tabela — busca por nome ou
cargo aderente, cargo aderente, processo seletivo, área, gênero, estado civil,
cidade e faixa etária — continuam valendo em conjunto. Sempre que qualquer
filtro, busca ou ordenação estiver ativo, o cabeçalho exibe **Limpar filtros**;
um clique remove todos eles e restaura a listagem completa. Tudo roda no
navegador, sobre a lista já carregada.

A coluna **Melhor aderência IAAP** usa as notas já persistidas em
`AnaliseCompatibilidadeHistorico`, sem executar a IA novamente. Para cada
vaga vale somente a análise mais recente (uma reanálise substitui a nota
anterior na listagem); entre as vagas, aparece a maior nota do candidato e o
título correspondente. O filtro rápido separa aderência alta (80–100), média
(65–79), baixa (0–64) e candidatos sem análise. O AutoFiltro da coluna também
permite ordenar numericamente e informar limites ou intervalos.

Além dos dados básicos, o cadastro aceita opcionalmente PCD, se possui
filhos (Não / 1 / Mais de 1 / Mais de 5), pretensão salarial, última empresa
e último salário — preenchidos pelo candidato no site público ou pelo
recrutador na revisão da importação de currículo (a IAAP tenta extrair
última empresa do currículo; os demais só são preenchidos se estiverem
explícitos no texto).

Um candidato existente pode ser editado pelo próprio detalhe no Banco de
Talentos — a ação exige permissão de edição, preserva currículo e processos,
impede e-mail/CPF duplicados e registra os campos alterados na Auditoria.

Gênero, estado civil, PCD, filhos e data de nascimento são normalizados no
backend (`backend/app/dados_candidato.py`) em todas as entradas: cadastro
público, importação de currículo e edição. Pontas como `|`, `•` e `:` são
removidas, variações comuns ("masculino", "Divorciado (a)", "sem filhos")
viram a opção do formulário, e a data fica em DD/MM/AAAA, com ano a partir
de 1900 e idade mínima de 14 anos. Um valor desconhecido é recusado com uma
mensagem que indica as opções válidas. Para registros antigos, use
`backend/scripts/normalizar_dados_candidatos.py` (sem argumentos só lista;
`--aplicar` corrige e registra na Auditoria; o que não tem correção
automática aparece em "Revisar manualmente").

CPF é obrigatório apenas no cadastro público (o próprio candidato se
identifica formalmente, com aceite de LGPD). Na importação de currículo e na
edição pelo recrutador, o CPF é opcional — o currículo pode não trazer esse
dado, e ele pode ser completado depois. A checagem de duplicidade por CPF só
é aplicada quando o valor é informado. O campo País de origem começa
preenchido com "Brasil" tanto na importação quanto na edição — currículos
raramente declaram nacionalidade, e a maioria dos candidatos é brasileira.

## Talent IAAP (busca de profissionais em bases externas)

Busca de pessoas fora do Banco de Talentos, no estilo do Juicebox/PeopleGPT,
pelos provedores do [treg.to](https://treg.to) — um único token, cobrança
por chamada, sem assinatura:

1. a IAAP (tarefa `talent.busca.interpretar`) converte a frase do recrutador
   em critérios (cargos e equivalentes em inglês, cidades — "região de X"
   inclui as vizinhas —, UF, setores, empresas, formação, competências,
   anos mínimos) e numa descrição de busca;
2. a descrição vai para a **Exa** (`exa.people.search`, busca semântica com
   histórico completo; US$ 0,007 por até 10 perfis). O "buscar mais" usa a
   **Icypeas** (`icypeas.people.search`, cargos + cidades, paginada;
   US$ 0,00038 por perfil). Perfis repetidos (mesmo LinkedIn) aparecem uma vez;
3. cada perfil recebe nota 0-100 determinística (`backend/app/talent_iaap.py`):
   cada critério vale atende / parcial / sem dado / não atende, com o trecho
   do perfil que justifica. Pesos: cargo 35, cidade 15, setor 15, empresa 10,
   anos 10, UF 5, formação 5, competências 5;
4. quem já está no Banco de Talentos é sinalizado: "confirmado" (mesmo
   `linkedin_url`), "provável" (nome + cidade ou empresa) ou "possível" (só nome).

Acesso pela permissão `talent_iaap` dos perfis de acesso (ver "Perfis de
acesso"). Configuração em `backend/.env`: `TREG_TOKEN` (chave `trg_live_...`, ou token
de identidade + `TREG_ORG`), `TREG_CUSTO_MAXIMO_USD` (teto por chamada,
padrão 0,10 — acima dele o treg recusa com 402 em vez de cobrar) e
`TALENT_RETENCAO_DIAS`. Sem token, a tela fica desligada. A `Idempotency-Key`
de cada chamada é derivada do endpoint + corpo: repetir exatamente a mesma
busca, ou uma nova tentativa após falha de rede, não é cobrada de novo.

**Na tela** (menu Talent IAAP, abaixo de Importar Currículo), sem cabeçalho de
página, como o Banco de Talentos: o card de busca traz na mesma linha o
rótulo "Quem você procura?", o **Gasto no mês** (soma de todas as buscas
pagas) e o botão **Histórico** (reabre buscas sem custo). Abaixo da frase,
um resumo dos critérios — um chip por tipo — e **Editar critérios**. À
esquerda ficam os cards dos perfis (foto ou iniciais, nota, selos por
critério ✓ / ~ / ? / ✕, selo "No Banco"), com filtro por aderência e opção
de ocultar quem já está no Banco; à direita, o painel do perfil com "Por que
esta nota", experiências, formação e as ações (Abrir LinkedIn, Importar para
o Banco, Ver no Banco de Talentos, Inscrever em vaga). "Buscar mais perfis"
continua a mesma busca na Icypeas; o token de paginação dela (mais de 18 mil
caracteres) fica guardado na busca, no servidor, e recomeça da primeira
página se os cargos ou as cidades mudarem.

**Contato** (no painel do perfil, antes de "Por que esta nota"): o LinkedIn e,
sob demanda, **e-mail** e **telefone**, cada um com o próprio botão e o custo
aproximado (`POST /api/talent-iaap/buscas/{id}/contato`, `tipo` `email` ou
`telefone`, exige editar a Talent IAAP). O treg tenta os provedores do mais
barato ao mais caro, dentro de `TREG_CUSTO_MAXIMO_USD`: e-mail por
`treg.people.email.find` (~US$ 0,005) seguido de `treg.people.email.verify` —
"Verificado", "Não verificado" (catch-all, desconhecido; o mesmo endereço já
saiu válido num verificador e inconclusivo em outro) ou "Não entregável" só
com recusa explícita —, telefone por `treg.people.phone.find` (a partir de
US$ 0,005; usa também o e-mail achado). Quando só restam provedores acima do
teto, o treg recusa com 402 `route_max_cost` e a tela mostra "Não encontrado
nos provedores até US$ 0,10", sem cobrança. O resultado, inclusive o "não
encontrado", fica no perfil guardado na busca: pedir de novo não cobra, e ele
é apagado com os perfis no prazo de retenção. A Auditoria registra quem
buscou, o resultado e o custo, **sem** o e-mail/telefone. Na importação, o
e-mail achado já vem preenchido e o telefone entra no cadastro.

**Editar critérios** abre o modal **"Editar seus filtros de busca"**, no
modelo do Juicebox: seções à esquerda (Geral, Locais, Emprego, Empresa,
Indústria, Habilidades ou palavras-chave, Educação) com um indicador nas que
têm filtro, busca de filtros e "Ocultar filtros inativos"; à direita, os
campos de etiquetas (Enter ou vírgula inclui, × remove, colar lista separa
por vírgula), a UF por lista, sugestões de setores do ramo plástico, a
experiência mínima e a frase enviada à busca. "Salvar e buscar" faz uma nova
busca sem IA (critérios revisados), e o modal só fecha se ela der certo. Como
a Exa lê apenas a frase, mudar os filtros sem mudar a frase traz os mesmos
perfis e só recalcula as notas — o modal avisa e oferece **Montar pelos
filtros** (frase vazia: o backend monta com cargos, até 6 setores, empresas,
anos e locais, com o nome da UF por extenso).

**Importar para o Banco de Talentos** (`POST /api/talent-iaap/buscas/{id}/importar`,
exige editar a Talent IAAP e o Banco de Talentos): o candidato nasce com origem `talent_iaap`,
nome, cargo e empresa atuais, cidade/UF, formação, `linkedin_url` e as
experiências do perfil (índice da busca inteligente já pronto). Os dados vêm
do perfil guardado na busca, nunca do navegador. O **e-mail é opcional**
(`candidatos.email` aceita vazio e continua único quando preenchido): o
perfil público não traz contato, e o recrutador completa depois pela edição
— uma vez informado, não pode voltar a ficar vazio. **LGPD:** a importação
exige a confirmação de uso para oportunidade profissional e de que a origem
dos dados será informada no primeiro contato (legítimo interesse, registrado
na Auditoria); no Banco o cadastro aparece com o selo **Prospectado** e há o
filtro de origem "Prospectados (Talent IAAP)". Mesmo LinkedIn já cadastrado
é recusado; mesmo nome exige confirmar que é outra pessoa. Na sequência, o
painel pode inscrever o candidato numa vaga aberta (rota de inscrição do
Banco de Talentos, que exige também editar o Pipeline). Sem currículo
anexado, a análise de aderência do Pipeline não roda para o prospectado e a
sugestão de vagas usa só os dados cadastrais.

Toda busca fica em `talent_buscas` (critérios, fontes, custo somado dos
"buscar mais", perfis com nota) e pode ser reaberta sem custo; a Auditoria
registra cada chamada paga com o valor. **LGPD:** os perfis externos são de
pessoas que não se candidataram — após `TALENT_RETENCAO_DIAS` (padrão 90)
sem atualização da busca, eles são apagados e só o registro da busca e o
custo permanecem. A base de desenvolvimento (`criar_base_dev.py`) já nasce
sem esses perfis e sem `linkedin_url`.

## Site público de vagas (`vagas.html`)

Hero com vídeo de fundo, listagem de vagas (populada dinamicamente via
`GET /api/vagas`, com deep-link `?vaga=<id>` que destaca o card), efeito de
scroll-reveal (`IntersectionObserver`) e fluxo real de candidatura: modal
**sem login/senha** vinculado à vaga clicada (com máscaras de CPF/data/
telefone/CEP e upload de currículo em PDF/DOC/DOCX), gravando a candidatura
via `POST /api/candidatos/cadastro`. Cada clique em "Candidatar-se" também
registra uma visualização da vaga (`POST /api/vagas/{id}/visualizar`).

O detalhe de cada vaga mostra ambiente, contrato, turno e remuneração (quando
autorizada pelo recrutador). O cadastro exige aceite versionado da Política
de Privacidade — data/hora e versão do consentimento ficam registradas no
candidato.

## Integração de IA (gateway IAAP)

O gateway em `llm_gateway.py` mantém prompts, validação de resposta e regras
de negócio iguais para todos os modelos. O Ollama próprio na rede interna é o
provedor principal; uma API OpenAI-compatible pode ser configurada como
secundária. As respostas são validadas antes de serem aceitas e cada execução
registra tarefa, modo solicitado, provedor/modelo efetivamente usado, duração,
sucesso e uso de fallback, sem gravar prompt, currículo ou resposta no log
técnico.

**Versão do prompt.** Cada tarefa em `TAREFAS_IAAP` declara `versao` e as
funções que montam o prompt (`prompt: ["modulo:funcao"]`). O nome gravado em
`execucoes_llm.tarefa` sai de `tarefa_versionada()` (ex.:
`candidaturas.aderencia.v2`) e `execucoes_llm.prompt_hash` guarda 12 hex do
SHA-256 do código dessas funções, sem docstrings nem comentários, mais as
constantes do próprio módulo que elas citam (ex.: `INSTRUCOES_SUGESTOES_VAGAS`).
`tests/test_versao_prompts.py` compara com `tests/hashes_prompts_iaap.json`:
se o prompt mudou sem subir a versão, o teste falha e diz a linha a
acrescentar. As versões antigas ficam no arquivo como histórico. Para comparar
antes e depois:

```sql
SELECT tarefa, prompt_hash, provedor_usado, count(*) AS execucoes,
       round(100.0 * avg(sucesso::int), 1) AS pct_sucesso, round(avg(duracao_ms)) AS ms_medio
FROM execucoes_llm WHERE tarefa LIKE 'candidaturas.aderencia%'
GROUP BY 1, 2, 3 ORDER BY 1, 2;
```

Defesas contra JSON malformado (ex.: `Expecting ',' delimiter`):

- **JSON estruturado nativo** — as tarefas cujo contrato é um objeto JSON
  (aderência, importação de currículo pelo painel e por e-mail, índice de
  experiências, passagem pela empresa e interpretação da busca) chamam o
  gateway com `json_estruturado=True`, que envia `format: "json"` ao Ollama e
  `response_format: {"type": "json_object"}` à API OpenAI-compatible. Isso
  garante a sintaxe, não os campos: a validação por contrato continua.
  Sugestão de vagas (lista na raiz) e descrição de cargo (texto) não usam,
  porque os dois provedores só aceitam objeto na raiz nesse modo.
- **Nova tentativa com temperatura 0** — resposta completa que não passa na
  validação é pedida de novo ao mesmo provedor com temperatura 0, antes do
  fallback. Não se repete quando a tarefa já roda em temperatura 0, nem em
  falha de conexão, tempo esgotado ou resposta cortada pelo limite de tokens.
  Cada nova tentativa aparece no log da API como
  `[<tarefa>] provedor <provedor> violou o contrato (...); nova tentativa com
  temperatura 0` (`journalctl -u arq-rsia-api | grep "nova tentativa"`).

O seletor do cabeçalho vale para todas as operações abaixo:

- **Automático** — tenta o Ollama local e, se houver falha ou quebra do
  contrato de saída, tenta o secundário.
- **IAAP local** — usa somente o Ollama, sem fallback externo.
- **Modelo secundário** — usa somente o provedor configurado; a opção fica
  desabilitada enquanto URL e modelo não estiverem definidos.

As funcionalidades atendidas são:

- **"Sugerir com IAAP"** (Perfis de Vaga) — gera uma descrição de cargo de
  mercado (não específica da Arqplast) a partir só do título, em 3 seções
  fixas (O que é a vaga / Principais atividades / Perfil da vaga). ~1-2 min.
- **"Analisar aderência com IAAP"** (Pipeline / Banco de Talentos, por
  processo seletivo) — lê o currículo anexado (PDF, DOC ou DOCX; PDF
  digitalizado passa por OCR local) e compara com os requisitos da vaga, retornando Veredito /
  Pontos fortes / Pontos de atenção / Resumo prático. ~2-3 min na primeira
  vez; instantâneo depois, porque o resultado fica salvo na candidatura
  (`Candidatura.analise_aderencia_*`) — reabrir mostra o texto salvo sem
  rodar a IA de novo, com um botão "Analisar novamente" para forçar um novo
  cálculo. O veredito (aderente/parcial/não aderente) também vira um badge
  colorido no card do Pipeline e move o candidato para "Analisados IAAP".
- **Alerta de ex-colaborador** (`app/passagem_empresa.py`) — o card do
  Pipeline mostra "Já trabalhou na Arqplast" (com o trecho do currículo no
  tooltip) quando o currículo ou a última empresa indicam passagem pela
  empresa. Procura "Arqplast" e variações (ARQPLAST, Arq Plast, Arq-Plast);
  se a menção está só no currículo, a IAAP lê apenas os trechos em volta e
  decide se é experiência de trabalho ou só carta de apresentação ("quero
  contribuir com a Arqplast" não conta). Sem menção, não há chamada à IA. A
  verificação roda em segundo plano após o cadastro público, a importação de
  currículo e a edição da última empresa; se a IA falhar, o candidato fica
  "não verificado" e `backend/scripts/verificar_passagem_empresa.py` tenta de
  novo (use `--todos` para refazer todos).
- **Importação e sugestões de vaga** (Banco de Talentos) — extrai o cadastro
  revisável do currículo e compara o perfil com as vagas abertas. Ao clicar
  em "Confirmar e cadastrar", um modal permite ajustar os pesos (%) que a
  IAAP usa para pontuar a compatibilidade: Requisitos indispensáveis,
  Requisitos desejáveis, Formação, Experiência/último cargo e Localização.
  As barras são deslizantes e se reequilibram automaticamente para a soma
  sempre fechar em 100%; o padrão (40/20/15/15/10) reflete o comportamento
  anterior, que já priorizava requisitos indispensáveis. Os pesos valem só
  para essa importação — não ficam salvos como padrão do sistema. Se nenhuma
  vaga aberta atingir o mínimo de compatibilidade, o assistente se encerra
  sozinho e o candidato fica só no Banco de Talentos — sem exigir o clique
  manual em "Manter somente no Banco de Talentos".

No Ollama local, o modelo configurado é a variante **`-instruct`**
(`qwen3:4b-instruct`), nunca a variante "thinking" simples (`qwen3:4b`) — essa
última ignora `think:false` e gera um raciocínio interno enorme antes de
responder, tornando cada chamada impraticavelmente lenta nesse hardware.

## Segredos

`backend/.env` (credenciais reais de banco, `JWT_SECRET`, config de AD e
Ollama) e `backend/SENHA_INICIAL_RECRUTADOR.txt` **nunca** são versionados —
veja `.gitignore` (que também exclui `backend/storage/curriculos/` e
`backend/backups/`, por conterem dados pessoais de candidatos). Use
`backend/.env.example` como referência para criar o `.env` de cada ambiente.
