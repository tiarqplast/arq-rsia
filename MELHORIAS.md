# Melhorias planejadas

1. **LGPD e retenção de dados** — em implantação: consentimento obrigatório e versionado, política pública e, na próxima etapa, rotina controlada de anonimização após o prazo definido.
2. ~~**Busca inteligente no Banco de Talentos**~~ (concluído em 05/10/2026) — filtros por localização, formação, experiência, aderência IAAP e texto de currículo. O filtro por coluna no modelo do Excel cobre formação, último cargo, última empresa, idade etc.; a barra cobre cidade/área; a busca no texto e nas experiências do currículo foi entregue no item 38. A aderência IAAP agora usa a análise mais recente de cada vaga em `AnaliseCompatibilidadeHistorico`, mostra a melhor nota do candidato e permite filtrar por faixa ou ordenar numericamente, sem chamar a IA novamente.
3. **Templates de entrevista** — roteiros por perfil, avaliação padronizada e decisão registrada. O roteiro gerado pela IAAP a partir da análise de aderência já existe (item 60); faltam as perguntas-base por Perfil de Vaga e a avaliação padronizada.
4. **SLA de recrutamento** — alertas visuais para candidatos parados em cada etapa.
5. **Exportação gerencial** — relatórios por vaga em Excel/PDF com funil, entrevistas e resultados.

Os itens são tratados individualmente, mediante priorização explícita.

## Levantadas na revisão da pontuação de compatibilidade IAAP (2026-09-23)

6. ~~**Reanalisar aderência direto do card do Pipeline**~~ (concluído em
   2026-09-23) — atalho pelo menu de contexto (botão direito) do card, sem
   precisar abrir o detalhe do candidato. Reaproveita o mesmo fluxo/modal do
   botão "Analisar aderência com IAAP" do detalhe, sempre forçando uma nova
   análise.
7. ~~**Compatibilidade IAAP como JSON estruturado**~~ (concluído em
   2026-09-23) — a análise de aderência do Pipeline passou a exigir resposta
   em JSON (veredito, pontuação, pontos fortes, pontos de atenção, resumo
   prático), com a mesma defesa de parsing já usada na sugestão de vagas da
   importação (aceita JSON cercado de texto/markdown). Testado antes com 3
   currículos reais contra o Ollama local sem GPU: 100% de respostas em JSON
   válido, sem penalidade de tempo. O modal do Pipeline foi reescrito para
   renderizar os campos estruturados em vez de texto livre. O único registro
   histórico em formato antigo (candidatura do Sander) foi reanalisado após o
   deploy — não há mais nenhum registro no formato de texto livre.
8. ~~**Uma única rubrica de compatibilidade**~~ (concluído em 2026-09-25) —
   os pesos, a nota mínima e os requisitos eliminatórios agora pertencem ao
   Perfil/Vaga e são aplicados tanto na triagem quanto no Pipeline. A IAAP
   devolve notas por critério e o backend calcula a nota ponderada. Cada
   execução guarda a configuração e a versão utilizadas numa trilha imutável;
   mudanças na vaga ou em dados relevantes do candidato sinalizam a análise
   anterior como desatualizada e exigem reanálise antes da inclusão.
9. **Migrações de schema automatizadas (Alembic ou equivalente)** —
   substituir os `ALTER TABLE` manuais documentados no README por uma
   ferramenta de migração, reduzindo o risco de esquecer um passo em produção.
   Mitigado em parte pelo `deploy/deploy.sh` (item 16), que bloqueia o deploy
   quando `models.py` muda até a migração ser confirmada — mas a migração em
   si continua manual, e agora precisa ser aplicada nos dois bancos (dev e
   produção).
10. **Vínculo direto entre sugestão da importação e candidatura** — criar uma
    referência explícita (chave estrangeira) entre `SugestaoVagaIAAP` e
    `Candidatura`, hoje relacionadas só por candidato+vaga coincidentes.
11. **Métricas de uso da IAAP** — painel com tempo médio de análise, taxa de
    falha e taxa de fallback por provedor, a partir dos dados já coletados em
    `execucoes_llm`.
12. **Posição na fila visível no Pipeline** — mostrar quantos trabalhos estão
    à frente de uma análise em andamento; uma análise pode levar minutos no
    servidor sem GPU e hoje só aparece "IAAP analisando…", sem previsão.
13. **Lock explícito na fila de análises IAAP** — `processar_proxima_analise_iaap`
    seleciona o job "pendente" sem `SELECT ... FOR UPDATE`; inofensivo hoje
    (um único worker), mas arriscado se algum dia houver mais de um processo
    consumindo a fila.
14. **Testes automatizados para a normalização de pontuação** — o fallback
    sugestão→pipeline e a extração da "Pontuação:" foram validados
    manualmente nesta revisão; ainda não têm teste de regressão no `pytest`.
15. ~~**Reprovar candidato direto do card do Pipeline**~~ (concluído em
    2026-09-23) — opção em vermelho no mesmo menu de contexto (botão direito),
    disponível em qualquer etapa ativa (some quando o candidato já está em
    Reprovado ou Banco de talentos). Abre o mesmo modal de motivo de
    reprovação obrigatório já usado ao arrastar um card para "Reprovado" ou ao
    reprovar por uma entrevista, mantendo o padrão visual do sistema.

## Infraestrutura (2026-09-24)

16. ~~**Ambiente de desenvolvimento isolado**~~ (concluído em 2026-09-24) —
    pasta `arq-rsia-dev` na branch `develop`, com serviços próprios (painel
    na porta 8091, API em `127.0.0.1:8002`), banco `arq_rsia_dev` com usuário
    sem acesso ao banco de produção e `JWT_SECRET` diferente. A base de dev é
    uma cópia anonimizada de um backup de produção (dados pessoais e textos
    que citam o currículo real trocados por fictícios, currículos
    substituídos por seis currículos fictícios), recriável com
    `backend/scripts/criar_base_dev.py`. A publicação em produção passa a ser
    feita só pelo `deploy/deploy.sh`, que testa a nova versão antes, faz
    backup e confere os serviços depois. Detalhes na seção "Ambientes" do
    README.
17. ~~**Primeiro deploy pelo novo fluxo**~~ (concluído em 2026-09-24) —
    publicados o `deploy.sh`, as correções de porta do `servidor_site.py`/
    `vagas.html` e o download de backup, validando o fluxo de ponta a ponta.
    A primeira tentativa parou na checagem inicial sem tocar a produção (via
    `sudo`, o git recusava a pasta de outro dono) e foi corrigida no próprio
    script.
18. **API de produção só em `127.0.0.1`** — o site de produção já acessa a
    API pelo proxy de mesma origem; falta vincular o Uvicorn de produção a
    `127.0.0.1` (o de dev já nasce assim), depois de confirmar que nada na
    rede acessa a porta 8001 diretamente (ver pendência B em
    `PENDENCIAS_TECNICAS.md`).

## Entregas de 2026-09-24 e 2026-09-25

19. ~~**Baixar backup pela tela Configurações**~~ (concluído em 2026-09-24) —
    botão "Baixar" em cada backup; só admin, só nomes no formato do sistema,
    e cada download registrado na auditoria (o dump contém os dados pessoais
    dos candidatos).
20. ~~**Importar backup pela tela Configurações**~~ (concluído em 2026-09-24) —
    envia um `.dump` baixado antes; só guarda o arquivo (restaurar continua
    exigindo a frase de confirmação). Recusa arquivos que não sejam backup
    válido do PostgreSQL ou que sejam de outro sistema. No teste real,
    revelou e corrigiu um bug anterior: o backup de segurança feito antes de
    restaurar podia sair com o mesmo nome do backup escolhido e sobrescrevê-lo.
21. ~~**Alerta de ex-colaborador no card do Pipeline**~~ (concluído em
    2026-09-24) — "Já trabalhou na Arqplast", com o trecho do currículo como
    evidência. A IAAP separa experiência de trabalho de carta de
    apresentação (na base real, 1 caso verdadeiro entre 3 menções).
22. ~~**Remover a candidatura com login de candidato**~~ (concluído em
    2026-09-25) — rotas `/candidatos/login`, `/candidatos/me`,
    `POST /candidaturas` e `/candidaturas/minhas` removidas; o cadastro pelo
    site é a única forma de inscrição.
23. ~~**Filtro por coluna no Banco de Talentos no modelo do Excel**~~
    (concluído em 2026-09-25) — AutoFiltro em cada coluna: classificar,
    filtros de texto/número/data, pesquisa, caixas de seleção com
    "(Selecionar Tudo)" e "(Vazias)", filtros em cascata, "Mostrando X de Y" e
    "Limpar filtros".
24. **Bloquear no dev a importação de backups de produção** — com o item 20,
    um backup de produção pode ser importado e restaurado no ambiente de
    desenvolvimento, trazendo dados pessoais reais para o ambiente que deveria
    ser anonimizado (LGPD). Pendente de decisão.
25. **Apagar a coluna `candidatos.senha_hash`** — ficou no banco, vazia e sem
    uso, depois do item 22. Opcional: `ALTER TABLE candidatos DROP COLUMN
    senha_hash` (fazer também no banco de dev).
26. ~~**Auditoria em formato de log, só para administradores**~~ (concluído em
    2026-09-25) — console escuro com uma linha por evento (data/hora com
    segundos, ação colorida por tipo, origem, responsável, mensagem), busca
    com destaque, filtros por origem/ação/responsável e últimos
    200/500/1000 eventos (a API cortava em 100). Antes, qualquer perfil com
    acesso ao Dashboard via a Auditoria; agora a API recusa não-admins e a
    tela some do menu deles.
27. ~~**Modelo da IAAP definido pelo admin para todos os usuários**~~
    (concluído em 2026-09-25) — o seletor "IAAP" só aparece para o admin e a
    escolha fica salva no servidor (`configuracoes_sistema`), valendo para as
    próximas análises de todos; cada troca vai para a Auditoria. O modo
    enviado pelo navegador deixou de ser aceito.

## Entregas de 2026-09-30

28. ~~**Agenda de Entrevistas integrada ao Outlook**~~ (concluído em
    2026-09-30, em produção) — ao agendar, o compromisso é criado na agenda
    Outlook de quem agendou e os participantes internos recebem o convite pelo
    próprio Exchange (o candidato nunca é convidado). A diretoria vem
    pré-marcada a partir de uma lista padrão definida pelo admin em
    Configurações, ajustável em cada agendamento. Reagendar atualiza o evento,
    cancelar/não compareceu o cancela e entrevistas Online geram reunião do
    Teams. O envio roda em segundo plano e nunca bloqueia o agendamento: falhas
    aparecem no detalhe da entrevista com "Tentar novamente". Usa o Microsoft
    Graph com credenciais de aplicação (app "arq-rsiaap" no Entra ID, permissão
    `Calendars.ReadWrite`). No dev, todos os convites são redirecionados para
    um e-mail de teste. Detalhes em "Integração com o Outlook" no README.
29. ~~**Tela Configurações reorganizada**~~ (concluído em 2026-09-30) — faixa
    de resumo com último backup (verde/amarelo/vermelho conforme a idade),
    situação do Outlook e tipos de reprovação; cartões padronizados lado a
    lado; chips para tipos e participantes; backups em tabela com selo "Mais
    recente". Responsiva para tablet e celular.
30. ~~**Candidatos reprovados continuavam na Agenda**~~ (corrigido em
    2026-09-30) — reprovar, mover para o Banco de Talentos (inclusive
    automaticamente, quando a vaga esgota) ou regredir a etapa deixava a
    entrevista "agendada". Agora ela é cancelada na própria movimentação. Os
    3 registros antigos de produção foram corrigidos com
    `backend/scripts/cancelar_entrevistas_orfas.py`.
31. ~~**Fluxo de deploy por cherry-pick documentado**~~ (concluído em
    2026-09-30) — a `main` não tem o Headcount e divergiu da `develop`, então
    o `merge --ff-only` deixou de funcionar. O README descreve o novo fluxo
    (worktree temporário, `cherry-pick -x`, comparação de títulos para achar
    pendências).
32. **Restringir o app do Outlook às caixas do RH** — pendente. Hoje a
    permissão de aplicação alcança a agenda de qualquer caixa do tenant.
    Criar uma Application Access Policy (ou RBAC for Applications) do Exchange
    ligada a um grupo com quem agenda entrevistas. Ver
    `PENDENCIAS_TECNICAS.md`.
33. **Trocar o segredo do app do Outlook** — pendente. O segredo atual foi
    compartilhado em texto durante a implantação e é o mesmo no dev e em
    produção. Gerar segredos separados por ambiente e revogar o atual. Ver
    `PENDENCIAS_TECNICAS.md`.
34. **Headcount em produção** — pendente de decisão. O módulo existe só na
    `develop`; liberar exige aplicar `migrar_headcount.sql` em produção e
    levar os commits por cherry-pick.
35. ~~**Dados pessoais com "|" vindos da migração do RH Gestor**~~ (corrigido
    em 01/10/2026) — a carga em lote de 23/09 (157 currículos, feita fora do
    sistema chamando a rota de importação) gravou valores como "|Masculino",
    "|22/05/1969" e "|Mais de 1" em 22 candidatos: o PDF do RH Gestor separa
    esses dados com "•", e a rota aceitava qualquer texto. Agora gênero,
    estado civil, PCD, filhos e nascimento são normalizados e validados no
    backend em todas as entradas, e os registros existentes são corrigidos
    por `backend/scripts/normalizar_dados_candidatos.py`. Em produção, 21
    valores foram normalizados (4 gêneros, 9 datas, 8 campos de filhos). Três
    datas com ano impossível (1197, 0976 e 1673; o próprio RH Gestor já mostrava
    idades de 829, 1050 e 353 anos) foram apagadas em vez de deduzidas.
36. **Confirmar a data de nascimento de três candidatos** — pendente
    (operacional). Os candidatos #25, #35 e #113 ficaram sem data de
    nascimento após o item 35. O recrutador deve confirmar com cada um e
    preencher pela edição no Banco de Talentos. A Auditoria guarda o valor
    original de cada um.
37. ~~**Arquivos internos fora do site público**~~ (concluído em 01/10/2026,
    em produção) — documentos `.md`, código Python (`.py`/`.pyc`), a pasta
    `deploy/` e `__pycache__/` passaram a responder 404 no `servidor_site.py`
    (pendência A do `PENDENCIAS_TECNICAS.md`).

## Busca inteligente IAAP (2026-09-30)

38. ~~**Busca em linguagem natural no Banco de Talentos**~~ (em produção desde
    01/10/2026). O recrutador descreve o perfil ("operador de injetora que passou
    pela Plasnew ou pela Jaguar, região de Sorocaba") ou cola uma lista de
    empresas. A IAAP só converte a frase em filtros (chips que podem ser
    removidos); a comparação é determinística e mostra a evidência de cada
    critério: **forte** (experiência extraída do currículo ou campo do
    cadastro) ou **fraca** (só citada no texto, para conferir). A IAAP lê
    cada currículo uma vez, após o upload/importação, e grava as experiências
    em `candidato_experiencias` (`app/perfil_profissional.py`); assim
    endereços ("São Bernardo do Campo") e faculdades não viram falso
    positivo. A indexação lê o currículo inteiro (o limite de 6000
    caracteres das análises cortava as experiências mais antigas). Migração:
    `scripts/migrar_busca_inteligente.sql`; currículos existentes:
    `scripts/indexar_perfis.py`. Em 30/09/2026 a migração foi aplicada no dev
    e em produção (com backup antes), e os currículos dos dois bancos foram
    indexados manualmente, sem consumir a IAAP. Em produção foram 158
    candidatos e 900 experiências, combinando a ficha do RH Gestor com o
    currículo original anexado, que costuma trazer empresas mais antigas.
    Publicado em produção em 01/10/2026. Currículos cuja indexação falhar
    (IAAP fora do ar, API reiniciada no meio) são reprocessados todos os dias
    às 03:00 por `deploy/arq-rsia-indexacao.timer`.
39. **Busca de candidatos no LinkedIn** — futura implantação. O LinkedIn não
    oferece API pública de busca de pessoas, e automatizar buscas ou extrair
    perfis (scraping) viola os termos de uso: as contas são banidas e há risco
    jurídico (a Proxycurl encerrou as atividades em 2025 após ação do
    LinkedIn). Caminhos possíveis, a decidir:
    a) **Ponte manual, sem custo:** a IAAP gera, a partir da mesma frase da
       busca interna, a string booleana ou o link de pesquisa do LinkedIn
       (ou do Recruiter, se houver licença). O recrutador abre a pesquisa, e
       os perfis escolhidos entram no sistema pelo PDF do perfil ("Salvar
       como PDF"), usando a importação de currículo que já existe.
    b) **Provedor de dados licenciado** (ex.: People Data Labs, Coresignal,
       Apollo): busca externa direto no sistema, com custo por consulta e
       análise de LGPD (base legal e opção de descadastro).
    c) **Plataforma externa** (ex.: Juicebox/PeopleGPT), integrada por
       exportação/importação.
    Também a definir: se haverá licença do LinkedIn Recruiter ou Recruiter Lite.
40. ~~**Importação automática de currículos por e-mail**~~ (em produção desde
    01/10/2026) — a pasta "IAAP - CURRICULOS" da caixa
    selecao@arqplast.com.br é lida a cada 15 min (configurável em
    Configurações; timer `deploy/arq-rsia-email-curriculos.timer`) e cada
    anexo PDF/DOCX entra no Banco de Talentos pelo mesmo fluxo da importação
    manual, marcado "E-mail – revisar". Candidato já cadastrado tem só o
    currículo substituído. Mensagens vão para "Processados" ou "Com erro";
    falha da IAAP é tentada de novo até 3 vezes. Até 02/10/2026: 19
    importados, 1 atualizado e 2 com erro (e-mail sem anexo; PDF só imagem).
    O app tem a permissão `Mail.ReadWrite`. **Pendente:** a restrição do app
    às caixas do RH (item 32) ainda não foi feita, e hoje ele alcança
    qualquer caixa do tenant. Separar o segredo de dev e produção (item 33)
    também ficou mais importante, já que o app acessa e-mails.
41. ~~**Cópia dos backups e dos currículos no SharePoint**~~ (concluído em
    02/10/2026) — o backup diário só copiava o banco (`pg_dump`); os PDFs dos
    currículos não tinham cópia fora do servidor. Agora, às 02:45, os backups
    vão para `SP_TI/TI/99 - BACKUPS/04 - SISTEMA RSIA/banco` (90 dias) e a pasta
    de currículos é espelhada em `.../curriculos`. O app tem `Sites.Selected`
    com escrita liberada só no site SP_TI.

## Administração, revisão e alertas (2026-10-02)

42. ~~**Gerenciar usuários no estilo do console do AD**~~ (concluído em
    02/10/2026) — árvore (Usuários / Perfis de acesso), lista compacta com
    ordenação, filtros, teclado e menu do botão direito, painel de
    propriedades. A lista mostra o ID e o último acesso (login mais recente
    registrado na Auditoria; a sessão expira em 8 h).
43. ~~**Auditoria de usuários e perfis de acesso**~~ (concluído em 02/10/2026)
    — criação, edição (só o que mudou, sem senha) e exclusão de usuários, e
    criação/edição de perfis de acesso. A exclusão do usuário 77 foi lançada
    como registro retroativo; as mudanças de perfis feitas antes disso
    (Recrutador e Cadastros) não aparecem.
44. ~~**Cadastro de perfis de vaga separado do cadastro de vagas**~~ (concluído
    em 02/10/2026) — as permissões já eram independentes por baixo; os rótulos
    passaram a "Cadastro de vagas e vagas cadastradas" e "Cadastro de perfis de
    vaga", e a lista de perfis fica liberada para quem cadastra vagas
    ("Preencher a partir de um perfil"). Recrutador só visualiza perfis de
    vaga; novo perfil **Cadastros** (Érica) pode editá-los.
45. ~~**Revisão geral do sistema**~~ (concluída em 02/10/2026) — logs, 29
    checagens de consistência no banco de produção, varredura das telas e
    revisão dos fluxos. Corrigidos:
    - editar usuário com e-mail/login de outra conta dava erro 500;
    - excluir vaga com candidaturas e perfil de vaga em uso dava erro 500
      (agora bloqueado com mensagem; os testes passaram a conferir chaves
      estrangeiras no SQLite, que antes escondia esse tipo de erro);
    - CPF gravado em formatos diferentes (agora só os 11 dígitos em todas as
      entradas; os 4 CPFs formatados da carga em lote foram padronizados) e
      e-mail do site sem padronizar;
    - candidatura pelo site sobrescrevia o cadastro de outra pessoa quando o
      e-mail **ou** o CPF batiam: agora, se não conferem com o mesmo cadastro,
      é recusada sem alterar nada e gera alerta para o RH;
    - vaga podia ficar publicada sem posição livre;
    - falha da análise de aderência gravava resultados pela metade.
46. ~~**Sino de alertas no cabeçalho**~~ (concluído em 02/10/2026) — tabela
    `alertas` (`scripts/migrar_alertas.sql`), `app/alertas.py`. Tipos:
    candidatura recusada pelo site, currículo por e-mail não importado,
    entrevista sem resultado (24 h após o horário), falha ao sincronizar com o
    Outlook, análise de aderência com falha, backup, cópia para o SharePoint e
    leitura da caixa de currículos. Alertas com chave não se repetem e se
    resolvem sozinhos quando o problema some. Em Configurações › Alertas o
    admin ativa/desativa cada tipo e escolhe os perfis que recebem (padrão:
    processo seletivo para quem acessa a tela relacionada; rotinas só Admin).
    No dev, o alerta de backup está desativado (não há backup automático).
47. ~~**Configurações em subtelas**~~ (concluído em 02/10/2026) — Geral virou
    visão geral com os cartões-resumo; Alertas, Backup, Convites do Outlook,
    Currículos por e-mail e Tipos de reprovação no mesmo console de Gerenciar
    usuários, sem rolagem dupla. Os subitens só aparecem dentro de
    Configurações. Tipos de reprovação mostram quantas candidaturas usaram cada
    um.
48. ~~**Agendamento de backups pela tela**~~ (concluído em 02/10/2026) — dias da
    semana, horários e retenção (7 a 90 dias) em Configurações › Backup ›
    Agendamento (`app/backup_agendamento.py`). O timer do servidor só verifica
    a cada 5 minutos (`backup_postgres.py --agendado`); horário perdido roda
    quando o servidor volta. O alerta de backup atrasado segue o agendamento,
    e os backups manuais e de segurança usam a retenção configurada. Padrão
    mantido: todo dia às 02:15, 30 dias.
49. ~~**Banco de Talentos sem o cabeçalho da página**~~ (concluído em
    02/10/2026) — a tabela ganhou altura; no celular deixou de ficar com
    altura zero sob os filtros.
50. **Cópia no SharePoint logo após o backup agendado** — sugestão pendente de
    decisão. A cópia segue fixa às 02:45; um backup agendado para depois disso
    só vai ao SharePoint na madrugada seguinte.

## Revisão da IAAP (2026-10-03)

Levantamento feito sobre o gateway (`app/llm_gateway.py`), as tarefas que
chamam a IAAP e a tabela `execucoes_llm`. No dev, a análise de aderência levou
em média 369 s no Ollama local e 12,5 s no modelo secundário.

51. ~~**Aderência e sugestão de vagas sem perder o fim do currículo**~~
    (em produção desde 03/10/2026) — as duas análises
    mandavam só os primeiros 6.000 caracteres do currículo, e em produção 156
    de 225 currículos (69%) passam disso, em geral os da ficha do RH Gestor com
    o currículo original anexado. As empresas mais antigas ficavam de fora e a
    nota de "experiência" saía baixa. O texto continua limitado (servidor sem
    GPU), mas quando há corte o prompt leva também as experiências que a busca
    inteligente já extraiu do currículo inteiro (`curriculo_para_analise` em
    `app/perfil_profissional.py`). A tarefa passou a se chamar
    `candidaturas.aderencia.v2` em `execucoes_llm`.
52. ~~**Prompt de aderência com os dados que a régua avalia**~~ (em produção
    desde 03/10/2026) — o critério "localização" pesa na nota,
    mas o prompt do Pipeline não levava a cidade/UF do cadastro (a sugestão de
    vagas já levava) nem o horário de trabalho da vaga, que já invalidava a
    análise quando mudava. Agora leva os dois, e a IAAP usa a cidade do
    cadastro, recorrendo à do currículo quando ela falta.

    Depois da publicação, as 14 candidaturas ativas com análise (Analisados,
    Analisados IAAP e Banco de Talentos) foram reanalisadas pelo Claude, sem a
    IAAP, lendo o currículo inteiro com o prompt novo. A gravação seguiu o
    caminho do sistema (nota, veredito, histórico de compatibilidade e um
    evento "reanalisou aderência" na Auditoria), sem mudar a etapa; a origem
    aparece como "Claude Opus 5.5 (reanálise manual)". As notas, antes entre
    80 e 94 para quase todos, passaram a variar de 57 a 90, porque a distância
    e a falta de injeção plástica agora pesam. As 6 reprovadas ficaram com a
    análise antiga.
53. ~~**Nova tentativa quando o JSON vem malformado**~~ (concluído em
    2026-10-04) — falha registrada: `Expecting ',' delimiter`. Quando a
    resposta chega inteira mas não passa na validação, o gateway tenta de novo
    no mesmo provedor com temperatura 0, antes do fallback; não repete se a
    temperatura já era 0 nem em falha de conexão, tempo esgotado ou resposta
    cortada. As tarefas cujo contrato é um objeto JSON (aderência, importação
    de currículo pelo painel e por e-mail, índice da busca, passagem pela
    empresa e interpretação da busca) pedem a saída estruturada nativa:
    `format: json` no Ollama e `response_format` `json_object` na API
    OpenAI-compatible. Sugestão de vagas devolve uma lista e a descrição de
    cargo é texto, então essas duas ficam só com a nova tentativa.
54. ~~**OCR para currículo digitalizado e suporte a `.doc`**~~ (em produção
    desde 04/10/2026) — antes voltavam o erro 422 ("pode ser uma imagem
    digitalizada") ou 415. PDF com menos de 50 caracteres de texto passa por
    OCR local: `pdftoppm` a 300 dpi e Tesseract em português, até 6 páginas,
    com cache em memória para a indexação, a passagem pela empresa e a
    aderência não repetirem o OCR. Ficou o Tesseract direto em vez do
    `ocrmypdf`, que gera um PDF novo que não usamos e traz mais dependências.
    `.doc` é convertido pelo LibreOffice headless (Writer instalado; o
    servidor só tinha o Calc), que também lê `.doc` que na verdade é RTF ou
    DOCX renomeado. Importação pelo painel, por e-mail e em lote passam a
    aceitar `.doc`. Medido no servidor: `.doc` em 1,5 s; scan de 6 páginas
    densas em 32 s. Pacotes do sistema instalados no servidor (valem para dev e
    produção): `tesseract-ocr`, `tesseract-ocr-por` e `libreoffice-writer`.
    Fica de fora: anexo de foto (JPG/PNG) por e-mail, que ainda é ignorado.
55. ~~**Versão do prompt em `execucoes_llm`**~~ (em produção desde
    04/10/2026) —
    cada tarefa de `TAREFAS_IAAP` declara a versão e as funções que montam o
    prompt; as chamadas usam `tarefa_versionada()` em vez do `.v1` escrito à
    mão. `execucoes_llm.prompt_hash` guarda o hash do código dessas funções
    (sem comentários e docstrings) e das constantes do módulo que elas citam;
    as importadas, como `CURRICULOS_DIR`, ficam de fora por mudarem entre
    ambientes. `tests/test_versao_prompts.py` falha quando o hash muda sem
    subir a versão, então esquecer o `.v2` deixa de ser possível. Versões
    publicadas: aderência v2, demais tarefas v1. A tela de Configurações ›
    Modelos da IAAP ainda soma todas as versões no tempo médio; a comparação
    é por SQL (ver README). Migração: `scripts/migrar_prompt_hash.sql`,
    aplicada na produção antes do deploy. Conferido na produção com uma
    interpretação de busca de teste: execução 212,
    `banco.busca.interpretar.v1`, Gemini em 867 ms, hash `7b821986eebf`.
    Execuções anteriores ficam sem hash, e os `.v1` antigos podem misturar
    prompts que mudaram sem subir a versão: a comparação confiável começa em
    04/10/2026. Limites conhecidos: o hash cobre só as funções listadas e as
    constantes do próprio módulo, então mudar uma função auxiliar (ex.: o
    corte em `curriculo_para_analise` ou `trechos_com_mencao`) altera o que
    vai ao modelo sem mudar o hash; e na sugestão de vagas o hash inclui as
    consultas de `preparar_sugestoes_vagas`, então mexer só nelas pede uma
    versão nova sem o prompt ter mudado.
56. ~~**Modo da IAAP por tarefa**~~ (em produção desde 03/10/2026) —
    Configurações › Modelos da IAAP lista as 8 tarefas que chamam a IAAP. Para
    cada uma o admin escolhe seguir o modo geral, Automático (local, depois
    secundário), secundário depois local, só local ou só secundário, vendo o
    tempo médio de cada provedor nos últimos 30 dias. A sequência "secundário,
    depois local" também entrou no seletor geral. Na publicação, o modo geral
    da produção era "só secundário" e nenhuma tarefa tinha modo próprio. Nos
    30 dias anteriores, a aderência levou 6 min 18 s no local e 14 s no Gemini,
    com 7 falhas em 32 execuções sem segunda tentativa. Sugestão, a decidir:
    aderência, sugestão de vagas e importação de currículo em "secundário,
    depois local".
57. **Filtro e ordenação por aderência IAAP no Banco de Talentos** — conclui o
    item 2: usar as notas guardadas em `AnaliseCompatibilidadeHistorico`.
58. **Triagem reversa ao publicar uma vaga** — pré-filtro determinístico (área,
    cargos aderentes, experiências) seguido da régua IAAP da vaga sobre o Banco
    de Talentos, com uma lista curta como resultado. O reaproveitamento atual
    só pontua pelo título do cargo.
59. **Comparativo entre finalistas** — notas por critério de 2 a 4 candidatos
    lado a lado, com um resumo das diferenças.
60. ~~**Roteiro de entrevista gerado pela IAAP**~~ (em produção desde
    04/10/2026) — no detalhe da entrevista da Agenda, "Gerar roteiro com IAAP"
    monta de 6 a 10 perguntas a partir dos pontos de atenção, pontos fortes e
    resumo da análise de aderência e dos requisitos da vaga, com objetivo,
    referência e sinais de boa resposta e de alerta. Fica salvo por
    entrevista, roda na fila do trabalhador e avisa quando a análise foi
    refeita depois. Tarefa `entrevistas.roteiro` (v1). Migração:
    `scripts/migrar_roteiro_entrevista.sql`. As perguntas-base por perfil
    seguem no item 3. Na mesma entrega: detalhe da entrevista com 860 px,
    topo e botões fixos, e a tela **Notas de versão** (menu lateral, todos os
    perfis), alimentada por `backend/app/notas_versao.json` — toda entrega
    visível ao usuário ganha uma nota com o passo a passo de uso.
61. ~~**Parecer da entrevista**~~ (em produção desde 06/10/2026, v1.3.0) —
    no detalhe da entrevista, o recrutador cola ou escreve as anotações e usa
    "Organizar e gerar parecer com IAAP". A IAAP preserva o texto original e
    entrega um parecer padronizado com resumo, pontos fortes, riscos,
    recomendação e justificativa. A geração roda na fila persistente, continua
    mesmo com o modal fechado e registra o resultado no histórico da
    candidatura e na Auditoria. Se as anotações forem alteradas depois, o
    parecer é sinalizado como desatualizado. Tarefa `entrevistas.parecer` (v1),
    com migração em `scripts/migrar_parecer_entrevista.sql`. Publicação
    validada pelo fluxo oficial de deploy, com 404 testes e API/site HTTP 200.
62. **Rascunhos de retorno ao candidato** — e-mail de reprovação ou de convite,
    ajustado ao tipo de reprovação, sempre revisado antes do envio.
63. **Detecção de duplicidade** — mesmo candidato com e-mail ou telefone
    diferente (nome, nascimento, experiências). Pesa mais agora que a
    importação por e-mail é automática.
64. **Revisão da descrição da vaga** — além de gerar, a IAAP aponta linguagem
    excludente, requisitos inflados e eliminatórios vagos.
65. **Conjunto de avaliação da IAAP** — currículos com notas definidas pelo RH,
    rodados a cada troca de modelo ou de prompt, antes de mudar o
    `qwen3:4b-instruct`.
66. **Nota mínima da vaga Gerente de Produção** — sugestão pendente de
    decisão. A nota mínima é 55, e depois da reanálise de 03/10/2026 as 14
    candidaturas ficaram entre 57 e 90, todas "aderentes". Subir para 70 ou 75
    faria o veredito separar o grupo. Mudar a nota cria uma nova versão da
    régua e marca as análises atuais como desatualizadas.
67. **Desempenho por versão do prompt em Configurações** — a tela Modelos da
    IAAP soma todas as versões de cada tarefa no tempo médio e nas falhas.
    Separar por `tarefa`/`prompt_hash` (ou mostrar só a versão atual, com a
    anterior ao lado) tornaria a comparação do item 55 visível sem SQL.
68. **Foto de currículo (JPG/PNG) por e-mail** — complementa o item 54: hoje
    o anexo de imagem é ignorado. Exige aceitar imagem como formato de
    currículo também no armazenamento, no download e no cadastro público.
69. ~~**Wallpaper institucional na tela de login**~~ (em produção desde
    05/10/2026) — o painel do recrutador passou a usar
    `arquivos/wallpaperrsia.png` como fundo em tela cheia, com cobertura
    responsiva e camadas de contraste para preservar a leitura. O formulário
    fica centralizado verticalmente e posicionado a 18% da largura da tela a
    partir da margem esquerda, seguindo o mesmo alinhamento do Pipeline IA; em
    telas de até 768 px, volta ao centro horizontal. A imagem recebeu
    versionamento na URL para evitar cache antigo. Publicação validada pelo
    fluxo oficial de deploy (392 testes), com o HTML e o wallpaper respondendo
    HTTP 200 e os serviços da API e do site ativos.
70. ~~**Toggle padronizado para Ativo/Inativo**~~ (em produção desde
    06/10/2026, v1.4.0) — estados binários editáveis passam a usar o mesmo
    controle visual: verde para ativo, cinza para inativo, texto explícito,
    acesso por teclado e gravação imediata. Durante o salvamento o controle
    fica bloqueado; se houver falha, retorna ao estado anterior e informa o
    motivo. O padrão foi aplicado a Gerenciar usuários, Alertas, Backup ›
    Agendamento, Convites do Outlook e Currículos por e-mail. A ativação dos
    Convites do Outlook agora é persistida em `configuracoes_sistema`, exige
    credenciais do Microsoft Graph e deixa registro na Auditoria. A convenção
    para novas funções está documentada no README. Publicação validada pelo
    fluxo oficial de deploy (405 testes), com API/site HTTP 200 e os serviços
    ativos.

## Talent IAAP (2026-10-09)

71. ~~**Talent IAAP — busca de profissionais fora do Banco de Talentos**~~
    (em produção desde 09/10/2026) — nova tela no estilo do Juicebox/PeopleGPT: a IAAP
    converte a frase do recrutador em critérios, a busca vai à Exa (e à
    Icypeas no "buscar mais") pelo treg.to e cada perfil recebe nota 0-100
    explicável por critério. Histórico com custo e reabertura gratuita,
    expurgo LGPD dos perfis após 90 dias, modal "Editar seus filtros de
    busca" no modelo do Juicebox, importação para o Banco como Prospectado
    (e-mail opcional, confirmação de legítimo interesse), inscrição em vaga e
    permissão própria `talent_iaap`. Custo medido nos testes: US$ 0,007 por
    busca de 10 perfis e US$ 0,0038 por 10 perfis no "buscar mais". Publicação
    validada pelo fluxo oficial de deploy (473 testes), após backup e
    `migrar_talent_iaap.sql` no banco de produção; API/site HTTP 200, serviços
    ativos e `/api/talent-iaap/status` configurado. O token do treg é o mesmo
    do desenvolvimento (dividem o saldo) até a troca por uma chave `trg_live_`.
72. ~~**Revelar e-mail e telefone sob demanda**~~ (concluído no
    desenvolvimento em 09/10/2026) — seção Contato no painel do perfil, antes
    de "Por que esta nota": LinkedIn e botões "Buscar e-mail" e "Buscar
    telefone" com o custo aproximado; e-mail verificado antes de exibir,
    resultado guardado na busca (sem nova cobrança), Auditoria sem o dado e
    e-mail/telefone aproveitados na importação. Teste real: e-mail encontrado
    por US$ 0,0048; telefone sem acerto nos provedores dentro do teto.
73. **Aderência do Pipeline para prospectado sem currículo** — a análise de
    aderência exige o arquivo do currículo, então não roda para quem veio da
    Talent IAAP. Usar o texto do perfil importado (experiências, formação)
    no lugar do currículo muda o prompt `candidaturas.aderencia` e exige nova
    versão.
74. **Setor da empresa avaliado pela IAAP** — a nota de setor só lê o que
    está escrito no perfil: a Bericap (tampas plásticas) não atende "plástico"
    porque o nome não contém a palavra. Classificar o setor das empresas com a
    IAAP (com cache por empresa) corrigiria esses casos.
75. **Experiência máxima e demais filtros do Juicebox** — o modal tem só a
    experiência mínima porque a pontuação ainda não usa máximo; idiomas e
    exclusão de perfis já vistos/contatados também ficaram de fora.
76. **Prospectado que depois se candidata pelo site** — o cadastro público
    procura duplicidade por e-mail e CPF; o prospectado sem e-mail vira um
    segundo cadastro. Sugerir a junção (mesmo nome + LinkedIn ou telefone)
    evitaria a duplicidade.

### Experiência de uso da tela Talent IAAP (levantadas em 09/10/2026)

Revisão visual feita sobre as capturas dos testes. Itens 77-82 são ajustes
só de tela (sem custo de API nem backend); 83-87 são médios; 88-89, maiores.

77. ~~**Cards de perfil mais compactos**~~ (concluído no desenvolvimento em
    09/10/2026) — cabiam cerca de 3,5 perfis por tela. No modo **Compacto**
    (padrão) os selos ficam na linha do nome e cargo · empresa · local numa
    linha só: 8 perfis visíveis numa tela de 900 px, contra 4 no
    **Detalhado**. A escolha fica salva no navegador.
78. ~~**Selos só para as exceções**~~ (em produção desde 09/10/2026) — a fileira "✓ Cargo ✓ Cidade ✓ UF ✓ Setor" se repetia em
    quase todos os cards e não diferenciava ninguém. O card agora mostra um
    resumo ("✓ 2/3 critérios", ou "✓ Atende os 3 critérios" quando atende
    tudo, com a lista no tooltip) e só os critérios parciais, sem dado ou não
    atendidos; a UF sai da conta quando a cidade já atende. O painel do perfil
    continua com todos os critérios.
79. ~~**Carregamento visível**~~ (concluído no desenvolvimento em
    09/10/2026) — a busca leva de 3 a 10 s e só o texto do botão mudava.
    Agora a lista mostra cards em esqueleto e as etapas ("Interpretando a
    vaga → Buscando perfis nas bases externas → Calculando as notas"; sem a
    primeira quando a busca vem do modal, sem IA). A API responde tudo de uma
    vez, então as etapas avançam por tempo, como indicação. No "Buscar mais"
    os esqueletos entram no fim da lista; em erro, a lista volta como estava.
80. **Custo antes de buscar** — no próprio botão ("Buscar com IAAP · ~US$
    0,007") e no "Buscar mais", em vez do texto cinza longo do rodapé.
81. ~~**Local padronizado**~~ (concluído no desenvolvimento em 09/10/2026) —
    a Exa devolve "Brazil" e a Icypeas "Brasil"; card, painel, experiências e
    trechos de cidade/UF mostram "Sorocaba – SP" ("Estado de São Paulo"
    quando o perfil só informa o estado). Fora do Brasil, fica como veio.
82. **Aviso de novidades sobre a lista** — o toast central cobre os cards;
    nesta tela ficaria melhor no canto ou acima do rodapé.
83. ~~**Perfis já vistos**~~ (concluído no desenvolvimento em 09/10/2026) —
    clicar num perfil o marca como visto: nome em cinza, selo "Visto" e
    contagem "N vistos" no topo da lista. Fica no navegador de cada usuário,
    por busca (últimas 50), como as notas de versão; o perfil aberto
    automaticamente ao carregar a busca não conta. Compartilhar entre a
    equipe ("visto por alguém", como no Juicebox) exigiria guardar no
    servidor.
84. **Navegação por teclado** — ↑/↓ troca de perfil, Enter abre o LinkedIn,
    I importa.
85. ~~**Ordenar a lista**~~ (concluído no desenvolvimento em 09/10/2026) —
    seletor Maior nota / Mais tempo no cargo / Mais perto de Boituva, salvo
    no navegador. Nas duas últimas o card mostra o dado ("5 anos e 9 meses no
    cargo", "~33 km"); quem não tem o dado vai para o fim e o empate segue a
    nota. A distância é em linha reta, por uma tabela de ~50 cidades da
    região no painel; cidade fora dela aparece como "distância desconhecida".
86. **Números-chave no painel do perfil** — "5,8 anos no cargo · 9 anos de
    carreira · na empresa desde jan/2021" no topo, sem precisar ler a linha
    do tempo.
87. **Destacar os termos procurados** — realçar no cargo e na empresa as
    palavras que casaram com os critérios.
88. **Favoritos e importação em lote** — marcar vários perfis com ☆ e
    importar todos com uma única confirmação LGPD (hoje é um por um).
89. **Painel do perfil em tela cheia no celular** — hoje fica abaixo da
    lista; abrir ao tocar no card, com botão de voltar.

