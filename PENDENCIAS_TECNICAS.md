# Pendências técnicas — próximos aprimoramentos

Este documento registra os itens identificados na revisão de fluxo após a
implantação da primeira camada de permissões por perfil.

## Concluído nesta etapa

- Perfis de acesso configuráveis por tela, com níveis **Ver** e **Editar**.
- Bloqueio de operações de edição no backend para Vagas, Perfis de Vaga,
  Pipeline e Banco de Talentos.
- Ocultação, no painel, das telas que o perfil não pode visualizar.

## Próximas correções, em ordem de prioridade

### 1. Separar a API pública da administrativa de vagas

`GET /api/vagas?status=all` ainda pode retornar vagas não públicas sem exigir
autenticação. A rota pública deve retornar exclusivamente vagas com status
`publicada`; a listagem administrativa completa deve exigir perfil com
permissão de visualização de Vagas.

Também precisam ser protegidos os indicadores usados pelo Dashboard, para que
um perfil sem acesso à tela não consiga consultá-los diretamente.

### 2. Melhorar o controle de posições preenchidas

Hoje `Vaga.quantidade` é reduzida quando alguém é aprovado. Evoluir o modelo
para separar:

- quantidade total originalmente aberta;
- quantidade preenchida;
- quantidade disponível, calculada a partir das duas anteriores.

Ao reprovar um candidato que já estava aprovado/em admissão/integração, a
posição precisa voltar a ficar disponível. Se uma vaga encerrada voltar a ter
posição disponível por esse motivo, definir e implementar a regra de
reabertura apropriada.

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
