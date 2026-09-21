# Pendências técnicas — próximos aprimoramentos

Este documento registra os itens identificados na revisão de fluxo após a
implantação da primeira camada de permissões por perfil.

## Concluído nesta etapa

- Perfis de acesso configuráveis por tela, com níveis **Ver** e **Editar**.
- Bloqueio de operações de edição no backend para Vagas, Perfis de Vaga,
  Pipeline e Banco de Talentos.
- Ocultação, no painel, das telas que o perfil não pode visualizar.

## Próximas correções, em ordem de prioridade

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
   IAAP, entrevista e ausência.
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

### Auditoria completa dos fluxos — 2026-09-20

Foram executados 82 testes automatizados: 76 passaram e 6 falharam. Pipeline,
entrevistas, permissões, sessões, posições, vagas e reaproveitamento passaram.
A base de produção não apresentou divergências de schema, contadores de vagas,
status de candidaturas, entrevistas agendadas ou trabalhos IAAP ativos. API,
site e backup diário estavam operacionais e sem erros recentes nos logs.

#### A. Arquivos internos publicados pelo servidor estático — média/alta

Embora `.env`, `.git`, `backend/`, backups e caminhos codificados estejam
bloqueados, a raiz pública ainda entrega `README.md`,
`PENDENCIAS_TECNICAS.md`, `servidor_site.py` e arquivos de `deploy/`. Esses
arquivos revelam detalhes de arquitetura e operação. Restringir o servidor a
uma lista explícita de páginas e recursos públicos.

#### B. Site público chama diretamente a porta 8001 — média

`vagas.html` usa `protocolo://host:8001/api`, enquanto o servidor do site já
oferece o proxy de mesma origem em `/api`. O fluxo funciona hoje porque a API
está exposta em `0.0.0.0:8001`, mas pode falhar com firewall ou HTTPS e mantém
uma superfície de rede desnecessária. Migrar as duas bases da API no site
público para `window.location.origin + '/api'` e, depois, vincular o Uvicorn a
`127.0.0.1`.

#### C. Seis testes automatizados desatualizados — média

Quatro testes de candidatura não enviam o consentimento LGPD obrigatório e
recebem corretamente `400`; o formulário real já envia o campo. Dois testes
da IAAP tentam concatenar diretamente como bytes os textos produzidos pelo
iterador do `StreamingResponse`, antes da codificação feita pela camada ASGI.
Atualizar as fixtures/asserções para recuperar uma suíte integralmente verde.

#### D. APIs de data obsoletas no backup — baixa

O backup conclui e valida o dump normalmente, mas usa `datetime.utcnow()` e
`datetime.utcfromtimestamp()`, que geram avisos de depreciação no Python 3.12.
Migrar para objetos UTC com fuso antes da remoção futura dessas APIs.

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

Suíte `pytest` em `backend/tests/` (82 testes coletados na revisão de
2026-09-20; 76 passando e 6 aguardando atualização conforme a auditoria
acima), com fixtures
em `conftest.py` que isolam cada teste num banco SQLite temporário (nunca o
Postgres de produção) e desligam/mockam AD e Ollama — nenhum teste depende de
rede. Ver "Testes automatizados" no README para como rodar. Cobre os 6 tópicos
listados: permissões de Ver/Editar e bloqueio de acesso direto à API
(`test_permissoes.py`), visibilidade pública versus administrativa de vagas
(`test_vagas_publicas.py`), fechamento/reabertura/disponibilidade de posições
(`test_posicoes_vaga.py`), transições do Pipeline e etapa IAAP
(`test_pipeline.py`), candidatura/currículo/Banco de Talentos
(`test_candidatura_banco_talentos.py`) e expiração/invalidação de sessão
(`test_sessao.py`).
