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

#### 1. Retomada de trabalhos IAAP após reinício da API — alta prioridade

~~Um trabalho com status `processando` no momento de um reinício não voltava
para `pendente`.~~ No startup, a API agora reenfileira esses trabalhos antes
de iniciar o trabalhador IAAP.

**Concluído em 2026-09-20:** trabalhos interrompidos retornam a `pendente` e
são processados novamente, sem permanecer em `processando`.

#### 2. Indicador IAAP ao recarregar o Pipeline — alta prioridade

O selo “IAAP analisando…” existe apenas na memória do navegador. A análise
continua na fila, mas outra aba ou uma recarga não exibe o trabalho ativo.

**Concluído quando:** a API retorna o status ativo da análise na listagem de
candidaturas e o Pipeline mostra o indicador em qualquer sessão.

#### 3. Validação de `perfil_vaga_id` na edição — média prioridade

`POST /api/vagas` valida o perfil, mas `PUT /api/vagas/{id}` ainda não. Um
ID inexistente pode resultar em erro de banco, em vez de resposta clara.

**Concluído quando:** criar ou editar com perfil inexistente retorna `400`
com “Perfil de vaga não encontrado”.

#### 4. Caminhos codificados no servidor estático — crítica

O servidor estático precisa decodificar/normalizar a URL antes de bloquear
`backend/` e arquivos ocultos; caso contrário, caminhos codificados podem
expor arquivos internos no site público.

**Concluído quando:** variações codificadas de `backend/.env` e `.git/HEAD`
respondem 404/403 sem entregar conteúdo.

#### 5. Documentação da retomada IAAP — baixa prioridade

Até o item 1 ser concluído, a documentação não deve afirmar que a fila retoma
automaticamente trabalhos interrompidos por reinício da API.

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

Suíte `pytest` em `backend/tests/` (74 testes, todos passando), com fixtures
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
