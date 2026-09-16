# Pendências técnicas — próximos aprimoramentos

Este documento registra os itens identificados na revisão de fluxo após a
implantação da primeira camada de permissões por perfil.

## Concluído nesta etapa

- Perfis de acesso configuráveis por tela, com níveis **Ver** e **Editar**.
- Bloqueio de operações de edição no backend para Vagas, Perfis de Vaga,
  Pipeline e Banco de Talentos.
- Ocultação, no painel, das telas que o perfil não pode visualizar.

## Próximas correções, em ordem de prioridade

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

### 3. Banco de Talentos por área

Ao encerrar uma vaga, os candidatos já permanecem no Banco de Talentos. Criar
uma regra explícita para relacionar o candidato à área/cargo de interesse e
permitir filtrar ou sugerir esses candidatos ao abrir uma nova vaga compatível.

### 4. Invalidar tokens de contas inativas

`get_recrutador_atual` deve recusar a sessão quando `Recrutador.ativo` for
falso. Assim, desativar uma conta corta o acesso imediatamente, sem aguardar o
vencimento natural do JWT.

### 5. Restringir CORS para produção

Substituir `allow_origins=["*"]` pelas origens reais do painel e site de
vagas. Manter uma lista explícita por ambiente para evitar que qualquer origem
web faça chamadas à API.

### 6. Refinar experiência de perfil somente leitura

O backend já bloqueia edições. Como melhoria de UX, esconder ou desabilitar os
botões de criar, editar, excluir, arrastar no Pipeline e gerar IA para quem
tem somente a permissão **Ver**, evitando tentativas que resultariam em 403.

### 7. Criar testes automatizados de fluxo

Adicionar testes para:

- permissões de Ver/Editar e bloqueio de acesso direto à API;
- visibilidade pública versus administrativa de vagas;
- fechamento, reabertura e disponibilidade de posições;
- transições do Pipeline e etapa IAAP;
- candidatura, currículo e Banco de Talentos;
- expiração e invalidação de sessão.
