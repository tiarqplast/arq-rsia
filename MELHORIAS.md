# Melhorias planejadas

1. **LGPD e retenção de dados** — em implantação: consentimento obrigatório e versionado, política pública e, na próxima etapa, rotina controlada de anonimização após o prazo definido.
2. **Busca inteligente no Banco de Talentos** — filtros por localização, formação, experiência, aderência IAAP e texto de currículo.
3. **Templates de entrevista** — roteiros por perfil, avaliação padronizada e decisão registrada.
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
8. **Uma única rubrica de compatibilidade** — mantido como está por decisão
   explícita em 2026-09-23. A triagem da importação usa pesos configuráveis
   por importação (indispensáveis/desejáveis/formação/experiência/
   localização) que não ficam salvos em lugar nenhum, enquanto a análise
   dedicada do Pipeline não usa pesos; unificar exigiria decidir uma política
   de produto (pesos fixos nos dois fluxos vs. persistir os pesos da
   importação em nova coluna/tabela para reaproveitar depois) e revalidar a
   confiabilidade do prompt da análise dedicada com o peso adicionado (mesma
   sensibilidade do Ollama sem GPU a tamanho de prompt). Além disso, a
   triagem compara contra várias vagas ao mesmo tempo e a análise dedicada
   contra uma vaga isolada — mesmo com rubrica idêntica, essa diferença de
   contexto pode continuar gerando notas diferentes (o item já é reconciliado
   na exibição, ver item 7).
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
