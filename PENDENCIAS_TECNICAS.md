# Pendências técnicas — próximos aprimoramentos

Este documento registra os itens identificados na revisão de fluxo após a
implantação da primeira camada de permissões por perfil.

## Concluído nesta etapa

- Perfis de acesso configuráveis por tela, com níveis **Ver** e **Editar**.
- Bloqueio de operações de edição no backend para Vagas, Perfis de Vaga,
  Pipeline e Banco de Talentos.
- Ocultação, no painel, das telas que o perfil não pode visualizar.
- Gateway IAAP com Ollama local, Gemini 2.5 Flash secundário, seleção manual,
  fallback automático, validação por contrato e rastreabilidade das execuções.
- Defesas contra JSON malformado na IAAP (2026-10-04): saída JSON nativa
  (`format: json` no Ollama, `response_format` no secundário) nas tarefas com
  contrato de objeto, e nova tentativa com temperatura 0 no mesmo provedor
  antes do fallback. O efeito ainda precisa ser medido comparando as falhas
  de `execucoes_llm` antes e depois dessa data.
- OCR local para currículo digitalizado e leitura de `.doc` (2026-10-04):
  Tesseract em português para PDF sem texto, LibreOffice headless para `.doc`.
  Foto (JPG/PNG) anexada por e-mail continua ignorada (MELHORIAS, item 68).
- Versão e hash do prompt da IAAP em `execucoes_llm` (2026-10-04): versão
  central em `TAREFAS_IAAP`, coluna `prompt_hash` e teste que falha quando o
  prompt muda sem subir a versão. A tela de Configurações ainda não separa o
  desempenho por versão (MELHORIAS, item 67).
- Talent IAAP no desenvolvimento (2026-10-09, commits no `develop`): busca
  externa via treg.to, histórico, importação como Prospectado, modal de
  filtros e permissão `talent_iaap` (MELHORIAS, item 71). 480 testes passando.

## Próximas correções, em ordem de prioridade

### Talent IAAP — publicação pendente (registrada em 09/10/2026)

Aguarda a validação no dev e a aprovação do usuário. Passos, nesta ordem:

1. Levar os commits da Talent IAAP para a `main` por cherry-pick (fluxo de
   "Ambientes" no README; o Headcount continua só na `develop`) e push.
2. Backup (`pg_dump`) e `psql "$DATABASE_URL" -f scripts/migrar_talent_iaap.sql`
   no banco de produção — cria `talent_buscas`, `candidatos.linkedin_url` e
   torna `candidatos.email` opcional. Depois,
   `sudo deploy/deploy.sh --migracoes-aplicadas` (sem a flag ele bloqueia,
   porque `models.py` mudou).
3. `TREG_TOKEN` no `backend/.env` da produção e reinício da API. Gerar uma
   chave `trg_live_...` no painel do treg e revogar o token de identidade
   usado no desenvolvimento (ele passou pelo chat e exige `TREG_ORG`).
4. Conceder a permissão Talent IAAP aos perfis que vão usá-la (nenhum recebe
   por padrão, porque cada busca é cobrada).

### Plano de melhorias de fluxo

1. **Segurança pública — adiada por decisão de produto**: caminhos codificados
   no servidor estático já foram bloqueados; ainda faltam rate limit/CAPTCHA
   no cadastro e limitação de tentativas no login para mitigar força bruta.
2. ~~**Fila IAAP**~~: análises usam a tabela `analises_iaap_jobs` e status
   consultado pelo painel.
3. ~~**Vaga ↔ Perfil**~~: `vagas.perfil_vaga_id` é o vínculo permanente;
   perfis armazenam também a Área.
4. ~~**Reaproveitamento assistido**~~: o painel revisa candidatos elegíveis
   antes de criar novas candidaturas; a confirmação preserva o histórico
   anterior e cria a nova inscrição em `Inscritos`.
5. **Notificações operacionais — adiada por decisão de produto**: candidatura,
   IAAP, entrevista e ausência. Em parte atendida em 30/09/2026: o
   agendamento, o reagendamento e o cancelamento de entrevistas chegam à
   equipe interna como convites do Outlook (ver seção abaixo).
6. ~~**Indicadores do funil**~~: Dashboard com filtros por período, vaga,
   área e perfil; conversão, distribuição atual, tempo médio por etapa e
   reprovações por motivo.
7. ~~**Auditoria e backup**~~: ações de vaga, Pipeline e entrevistas aparecem
   na tela Auditoria; backup PostgreSQL diário às 02:15, com validação do dump e
   retenção de 30 dias, está ativo.
8. **Testes automatizados e experiência do candidato — adiada por decisão de
   produto**: a infraestrutura isolada e compatível foi criada; ainda falta
   executar a suíte completa periodicamente e priorizar melhorias adicionais
   a partir do uso real do formulário público.

> Registro de decisão — 20/09/2026: os itens 1, 5 e 8 permanecerão
> documentados, mas não serão desenvolvidos nesta etapa. Retomar somente com
> nova priorização explícita.

### Integração futura com WhatsApp Business — registrada em 29/09/2026

**Pendente por decisão de produto:** integrar o envio de currículos à API
oficial do WhatsApp Business já disponível na empresa, permitindo que o PDF
seja enviado automaticamente pelo número corporativo junto da mensagem com o
nome do candidato e o cargo da vaga.

Até essa integração ser priorizada, permanece o fluxo atual: em dispositivos
compatíveis, o compartilhamento nativo entrega o arquivo ao WhatsApp; no
desktop, o sistema baixa o currículo e abre o WhatsApp Web com o texto pronto,
cabendo ao recrutador anexar o arquivo manualmente.

Ao retomar esta pendência, definir e implementar:

1. credenciais e número corporativo por ambiente, mantidos fora do código;
2. campo para selecionar ou informar o destinatário;
3. upload protegido do documento e envio pela API oficial;
4. autorização por perfil e registro do envio na Auditoria;
5. tratamento de consentimento, privacidade/LGPD, falhas e reenvio;
6. testes completos em desenvolvimento antes de solicitar autorização para
   produção.

### Integração com o Outlook — registrada em 30/09/2026

Em produção desde 30/09/2026 (detalhes em "Integração com o Outlook" no
README). Ficaram pendentes, por decisão de implantação, dois ajustes de
segurança:

1. **Restringir o app às caixas de quem agenda — alta.** A permissão de
   aplicação `Calendars.ReadWrite` do app "arq-rsiaap" permite ler e escrever
   na agenda de **qualquer** caixa do tenant. Criar no Exchange Online um
   grupo de segurança habilitado para e-mail com os recrutadores e uma
   Application Access Policy (`New-ApplicationAccessPolicy … -AccessRight
   RestrictAccess`) ou o equivalente em RBAC for Applications. Validar com
   `Test-ApplicationAccessPolicy`: Granted para um recrutador, Denied para
   outra pessoa. Os participantes convidados não precisam estar no grupo.
2. **Trocar o segredo do app — alta.** O segredo em uso foi compartilhado em
   texto durante a implantação e é o mesmo no dev e em produção. Gerar um
   segredo por ambiente, atualizar `GRAPH_CLIENT_SECRET` em cada
   `backend/.env`, reiniciar as duas APIs e revogar o segredo antigo no
   Entra ID. Anotar a data de expiração: um segredo vencido faz as entrevistas
   mostrarem "Falha no envio".

Também é preciso cadastrar, em produção, a lista de participantes padrão
(diretoria) na tela Configurações.

### Branches divergentes e deploy por cherry-pick — registrado em 30/09/2026

A `main` não contém o Headcount e divergiu da `develop`: os commits já
publicados existem nas duas com hashes diferentes. Enquanto isso durar, toda
publicação é feita por cherry-pick (procedimento no README, "Fluxo de
trabalho"). Ao liberar o Headcount, alinhar as branches para voltar a um
fluxo por merge.

### Problemas identificados na revisão de 2026-09-20

#### ~~0. Pipeline não carrega candidatos — crítica~~ (concluído)

**Ocorrência confirmada em 20/09/2026:** ao selecionar uma vaga no Pipeline,
`GET /api/candidaturas?vaga_id=<id>` responde `500 Internal Server Error` e
o painel mostra “Não foi possível carregar os candidatos desta vaga”.

**Causa:** `listar_todas()` em `backend/app/routers/candidaturas.py` cria um
`CandidaturaOut` e atribui `item.analise_iaap_status`. Porém,
`CandidaturaOut` em `backend/app/schemas.py` não declara esse campo. O
Pydantic rejeita a atribuição com:

```
ValueError: "CandidaturaOut" object has no field "analise_iaap_status"
```

O problema impede a listagem de qualquer vaga que tenha candidaturas (inclui
a vaga 13, observada no log), antes de o Kanban ser renderizado.

**Concluído em 2026-09-20:** `analise_iaap_status` foi adicionado ao schema
`CandidaturaOut`; a rota voltou a responder `200` e ganhou teste de regressão
com candidatura e análise IAAP ativa. A suíte do Pipeline passou integralmente.

#### 1. Retomada de trabalhos IAAP após reinício da API — alta prioridade

~~Um trabalho com status `processando` no momento de um reinício não voltava
para `pendente`.~~ No startup, a API agora reenfileira esses trabalhos antes
de iniciar o trabalhador IAAP.

**Concluído em 2026-09-20:** trabalhos interrompidos retornam a `pendente` e
são processados novamente, sem permanecer em `processando`.

#### ~~2. Indicador IAAP ao recarregar o Pipeline — alta prioridade~~ (concluído)

O selo “IAAP analisando…” existe apenas na memória do navegador. A análise
continua na fila, mas outra aba ou uma recarga não exibe o trabalho ativo.

**Concluído em 2026-09-20:** a API retorna o status ativo na listagem de
candidaturas e o Pipeline restaura o indicador em qualquer sessão.

#### ~~3. Validação de `perfil_vaga_id` na edição — média prioridade~~ (concluído)

`POST /api/vagas` valida o perfil, mas `PUT /api/vagas/{id}` ainda não. Um
ID inexistente pode resultar em erro de banco, em vez de resposta clara.

**Concluído em 2026-09-20:** criar ou editar com perfil inexistente retorna
`400` com “Perfil de vaga não encontrado”.

#### ~~4. Caminhos codificados no servidor estático — crítica~~ (concluído)

O servidor estático precisa decodificar/normalizar a URL antes de bloquear
`backend/` e arquivos ocultos; caso contrário, caminhos codificados podem
expor arquivos internos no site público.

**Concluído em 2026-09-20:** variações simples e duplamente codificadas de
`backend/.env` e `.git/HEAD` respondem `404` sem entregar conteúdo.

#### ~~5. Documentação da retomada IAAP — baixa prioridade~~ (concluído)

O README agora corresponde ao comportamento implantado: a fila retoma
automaticamente trabalhos interrompidos por reinício da API.

### Auditoria completa dos fluxos — atualizada em 2026-09-22

Foram executados **99 testes automatizados e todos passaram**. A cobertura
inclui Pipeline, entrevistas, permissões, sessões, posições, vagas,
reaproveitamento, importação/edição do Banco de Talentos, sugestões de vagas e
o gateway de LLM (seleção, fallback, validação e limite de saída). A API e o
backup permanecem operacionais. Após backup validado, a base operacional de
testes foi reinicializada, preservando recrutador e perfis de acesso.

#### ~~A. Arquivos internos publicados pelo servidor estático — média/alta~~ (concluído)

Embora `.env`, `.git`, `backend/`, backups e caminhos codificados estivessem
bloqueados, a raiz pública ainda entregava `README.md`,
`PENDENCIAS_TECNICAS.md`, `servidor_site.py` e arquivos de `deploy/`, que
revelam detalhes de arquitetura e operação.

**Concluído em 30/09/2026:** passaram a responder 404 os documentos `.md`, o
código Python (`.py` e `.pyc`, inclusive o próprio `servidor_site.py`), a
pasta `deploy/` (script de publicação e unidades systemd) e qualquer
`__pycache__/`, também com o caminho codificado. Testes em
`backend/tests/test_servidor_site.py`. Melhoria futura opcional: trocar a
lista de bloqueios por uma lista explícita de arquivos públicos, para que um
arquivo novo na raiz nunca fique exposto por padrão.

#### B. Site público chama diretamente a porta 8001 — média (parcialmente concluído)

~~`vagas.html` usa `protocolo://host:8001/api`~~ — em 2026-09-24, ao criar o
ambiente de desenvolvimento, as duas bases da API do site público passaram a
usar `window.location.origin + '/api'` (proxy de mesma origem do
`servidor_site.py`); sem isso, o site de desenvolvimento chamaria a API de
produção. Falta apenas vincular o Uvicorn de produção a `127.0.0.1` (o de
desenvolvimento já nasce assim), depois de confirmar que nada mais na rede
acessa a porta 8001 diretamente.

#### ~~C. Seis testes automatizados desatualizados — média~~ (concluído)

As fixtures e asserções foram atualizadas; a suíte cresceu para 99 testes e
está integralmente verde em 22/09/2026.

#### D. APIs de data obsoletas no backup — baixa

O backup conclui e valida o dump normalmente, mas usa `datetime.utcnow()` e
`datetime.utcfromtimestamp()`, que geram avisos de depreciação no Python 3.12.
Migrar para objetos UTC com fuso antes da remoção futura dessas APIs.
O mesmo vale para o restante do backend, que usa `datetime.utcnow()` em
modelos e rotas (o aviso apareceu também no script de correção
`cancelar_entrevistas_orfas.py`, em 30/09/2026). Fazer a troca de uma vez,
em todo o código.

### ~~1. Separar a API pública da administrativa de vagas~~ (concluído)

`GET /api/vagas` e `GET /api/vagas/{id}` agora só retornam vagas com status
diferente de `publicada` para um recrutador autenticado com permissão de
visualização de Vagas; sem essa permissão (incluindo requisições anônimas),
`status=all` ou qualquer outro valor é ignorado e a resposta é sempre
restrita a `publicada` (e a rota por ID responde 404 para uma vaga não
pública). `GET /api/stats` (indicadores do Dashboard) passou a exigir
permissão de visualização da tela Dashboard.

### ~~2. Melhorar o controle de posições preenchidas~~ (concluído)

`Vaga.quantidade` voltou a representar a quantidade **total** originalmente
aberta (nunca mais decrementada) e passou a existir `Vaga.quantidade_preenchida`
(posições ocupadas por candidatos em aprovado/em admissão/integração);
`quantidade_disponivel` é calculada a partir das duas (propriedade Python, não
é coluna). Reprovar um candidato que já estava aprovado/em admissão/integração
libera a posição de volta automaticamente; se a vaga estava `encerrada` só por
falta de posições, ela volta para `publicada` (decisão de negócio confirmada
com o time: reabertura automática e direta para publicada). Editar a
quantidade total para um valor menor que o já preenchido agora é bloqueado.

Migração aplicada em produção em 2026-09-16 (backup em
`backend/backups/pre_quantidade_preenchida_20260916_201214.dump` antes da
alteração): coluna `quantidade_preenchida` adicionada e `quantidade` recalculada
a partir do histórico de aprovações. Nos dados existentes na ocasião (1 vaga,
nenhuma aprovação até então) o backfill não teve efeito prático — não havia
vaga historicamente encerrada por falta de posição para reabrir
retroativamente, então nenhuma vaga teve o status alterado pela migração em
si (a reabertura automática vale a partir de agora, para reprovações
futuras).

### ~~3. Banco de Talentos por área~~ (concluído)

A "área de interesse" do candidato é derivada automaticamente das áreas das
vagas às quais ele já se candidatou (sem novo campo de cadastro): cada
processo seletivo retornado pela API (`ProcessoSeletivoOut`) agora inclui
`vaga_area`. O Banco de Talentos ganhou um filtro por "Área de interesse", e o
formulário de Cadastro de Vagas mostra um atalho ("Ver N candidatos do Banco
de Talentos nesta área") assim que uma área é selecionada, levando direto para
a tela já filtrada — visível apenas para quem também tem permissão de
visualização do Banco de Talentos.

### ~~4. Invalidar tokens de contas inativas~~ (concluído)

`get_recrutador_atual` e `get_recrutador_opcional` agora recusam a sessão
(401 / tratam como anônimo, respectivamente) quando `Recrutador.ativo` for
falso — desativar uma conta corta o acesso imediatamente em qualquer rota
protegida, sem aguardar o vencimento natural do JWT.

### ~~5. Restringir CORS para produção~~ (concluído)

`allow_origins=["*"]` virou `CORS_ALLOWED_ORIGINS` (lista separada por vírgula,
configurável via `.env`, com fallback de desenvolvimento local). Em produção,
`backend/.env` está configurado com `http://192.168.0.163:8090` (endereço real
do painel/site de vagas) mais `localhost`/`127.0.0.1:8090` para testes feitos
direto no servidor.

### ~~6. Refinar experiência de perfil somente leitura~~ (concluído)

Para quem tem só a permissão **Ver** (não **Editar**) na tela: os botões
Clonar/Editar/Excluir somem da lista de Vagas Cadastradas, Editar/Excluir
somem da lista de Perfis de Vaga, "Sugerir com IAAP" some do formulário de
Perfil de Vaga, os cards do Pipeline deixam de ser arrastáveis, o botão
Analisar/Ver análise de aderência (IAAP) some do detalhe do candidato, e os
botões de salvar (vaga e perfil de vaga) ficam desabilitados com um tooltip
explicando o motivo. "Divulgar" (Vagas) continua disponível por não exigir
edição.

### ~~7. Criar testes automatizados de fluxo~~ (concluído)

Suíte `pytest` em `backend/tests/` (99 testes passando em 22/09/2026), com
fixtures em `conftest.py` que isolam cada teste num banco SQLite temporário (nunca o
Postgres de produção) e desligam/mockam AD e Ollama — nenhum teste depende de
rede. Ver "Testes automatizados" no README para como rodar. Cobre os 6 tópicos
listados: permissões de Ver/Editar e bloqueio de acesso direto à API
(`test_permissoes.py`), visibilidade pública versus administrativa de vagas
(`test_vagas_publicas.py`), fechamento/reabertura/disponibilidade de posições
(`test_posicoes_vaga.py`), transições do Pipeline e etapa IAAP
(`test_pipeline.py`), candidatura/currículo/Banco de Talentos
(`test_candidatura_banco_talentos.py`), expiração/invalidação de sessão
(`test_sessao.py`) e gateway/fallback de LLM (`test_llm_gateway.py`).
