# Sistema de Vagas Arqplast — progresso (substituto do RH Gestor)

## Linha do tempo / decisão de abordagem
1. Sessão anterior: chegou a ser construído um MVP completo com backend real
   (FastAPI + PostgreSQL + React), com frontend público replicando o design do
   artifact. Ficou salvo em `D:\03 - CLAUDE\arqplast-vagas\` no PC do usuário
   ("arqcpu139") e como zip enviado ao usuário.
2. **Nesta sessão**, o usuário optou por seguir trabalhando direto no artifact
   de prévia (`https://claude.ai/code/artifact/b46be441-1889-40e2-a402-bf8e6a75fc79`,
   "Carreiras Arqplast") em vez de continuar no MVP com backend — fizemos uma
   sequência grande de ajustes visuais e de UX nele (ver abaixo).
3. Ao final desta sessão, o usuário pediu para **exportar esse artifact como
   pacote estático** para levar a um servidor interno, de onde ele vai montar
   o sistema de gestão de vagas. Entreguei `arqplast-vagas-site.zip` via
   SendUserFile contendo: `index.html`, `logo-completa.png`, `logo-branca.png`,
   `arqplast-hero-v2.mp4` e um `README.md` explicando a estrutura.

**Atenção para sessões futuras**: agora existem dois artefatos de trabalho
paralelos — o MVP com backend (pasta local do usuário) e o zip estático mais
recente exportado desta sessão (que reflete o design mais atualizado/aprovado
pelo usuário, incluindo o modal de login/cadastro). Se o usuário continuar a
partir do zip estático no servidor interno, o MVP com backend antigo pode
estar desatualizado no visual — vale perguntar qual base ele está usando antes
de propor mudanças.

## O que está no zip exportado (`arqplast-vagas-site.zip`)
Site estático standalone (sem build, sem dependências além de um link ao
Google Fonts). Estrutura:
```
arqplast-vagas-site/
  index.html
  logo-completa.png
  logo-branca.png
  arqplast-hero-v2.mp4
  README.md
```

### Ajustes feitos nesta sessão (todos já refletidos no zip exportado)
- **Fonte**: trocada para Geist (Google Fonts), pedida pelo usuário por ser a
  mesma do site de referência ROQT (roqt.com.br). Títulos com peso 500 (não
  mais 800/bold) — usuário pediu peso normal no H1 do hero.
- **Layout de vagas**: de lista vertical para grid de cards (4 colunas em
  telas largas, reduzindo para 3/2/1 conforme a largura).
- **Largura do site**: container aumentado de 1120px para 1520px max-width,
  com padding lateral responsivo (24px/32px/56px por breakpoint) para
  aproveitar melhor telas grandes.
- **Overlay do hero**: `.hero__scrim` ajustado para azul institucional sólido
  semi-transparente (`rgba(12,39,64,0.85)`) sobre o vídeo.
- **Botão de play do vídeo**: agora começa oculto via CSS (`display:none` +
  classe `.is-visible`) para não "piscar" ao carregar a página.
- **Scroll-reveal**: cards de "Por que a Arqplast", cards de vagas, títulos de
  seção e CTA final entram com fade + leve scale(0.94→1) ao rolar a tela,
  via `IntersectionObserver`. O efeito **se repete** toda vez que o elemento
  volta a ficar visível (usa `classList.toggle`, não `unobserve`) — pedido
  explícito do usuário.
- **Modal de login/cadastro ao candidatar-se**: cada botão "Candidatar-se"
  (`data-job-title`/`data-job-loc`) abre um modal (`#auth-overlay`) com tela
  de login (e-mail/CPF + senha) e tela de cadastro (nome, gênero, país, CPF,
  nascimento, telefone, CEP, estado/cidade, e-mail, senha), alternáveis entre
  si. Layout do cadastro em 2 colunas para caber sem rolagem excessiva.
  Fecha **somente** pelo botão "✕" (clique fora / Esc desativados a pedido).
  Submit hoje só mostra `alert()` de exemplo — é o ponto de integração com o
  futuro backend (ver `submitAuthForm` no JS).
- **Responsividade de altura**: hero reduz fontes/espaçamentos via
  `@media (max-height:800px)` e `@media (max-height:680px)` para não cortar
  as estatísticas do hero em notebooks/monitores baixos — bug relatado e
  corrigido nesta sessão (causa raiz: `.hero{overflow:hidden}` + conteúdo
  maior que 100vh; também um bug separado de `.hero__inner{padding:...0...}`
  zerando o padding lateral herdado de `.container`).
- Removida a frase "Prévia — vagas listadas são exemplos ilustrativos...".
- Removido o texto fixo "Vagas abertas em produção, manutenção, logística e
  reciclagem" (trocado por texto genérico, já que as áreas abertas mudam).

## O que ainda é fixo/estático (ver README.md do zip para detalhes)
- As 8 vagas listadas (título, área, descrição) são HTML hardcoded.
- Contadores "8 vagas abertas", "1 unidade", "100% online" são texto fixo.
- Filtros por área (`.jobs-filters`) são só visuais, sem função de filtro.
- Busca do hero (`.search-card`) não tem ação real.
- Modal de login/cadastro não autentica nem persiste nada de verdade.

## Onde retomar
Se o usuário voltar pedindo para "conectar isso a um backend" ou "criar o
sistema de gestão de vagas", a base é o `index.html` deste zip — os pontos de
integração já estão mapeados no README (função `submitAuthForm`, atributos
`data-job-title`/`data-job-loc`, seção `#vagas` para popular dinamicamente).
Vale perguntar se ele quer reaproveitar o MVP com backend já construído
anteriormente (FastAPI+PostgreSQL+React) adaptando-o a este novo visual, ou
recomeçar o backend do zero a partir deste HTML estático.