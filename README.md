# Site de Carreiras — Arqplast

Site estático (HTML/CSS/JS puro, sem build) com a prévia do portal de vagas da
Arqplast, para substituir o RH Gestor.

## Arquivos

- `index.html` — página completa (header, hero com vídeo sticky, seção "Por
  que a Arqplast", listagem de vagas em cards, modal de login/cadastro, CTA
  final e rodapé)
- `logo-completa.png` — logo colorida (usada no header)
- `logo-branca.png` — logo em branco (usada no rodapé)
- `arqplast-hero-v2.mp4` — vídeo de fundo do hero (H.264, perfil Constrained
  Baseline — compatibilidade ampla com navegadores)

## Como rodar localmente

Não precisa de build nem de servidor especial — é HTML estático. Basta servir
a pasta com qualquer servidor HTTP simples, por exemplo:

```bash
npx serve .
# ou
python3 -m http.server 8080
```

Não abra o `index.html` direto como arquivo (`file://`) para testar o vídeo —
alguns navegadores restringem `autoplay`/carregamento de vídeo em arquivos
locais. Sirva via HTTP mesmo que localmente.

## Estado atual (o que é real vs. prévia)

Este é um **front-end estático de demonstração** — nenhum dado é persistido.
O que está fixo/hardcoded no `index.html` e precisa virar dinâmico no sistema
de gestão de vagas:

- **Lista de vagas** (seção `#vagas`, 8 `<article class="job-card">`): título,
  área, tipo de contrato e descrição de cada vaga estão escritos direto no
  HTML. O sistema de gestão deve alimentar essa lista via API/banco de dados.
- **Contador "8 oportunidades em Boituva - SP"** e as estatísticas do hero
  (`8 vagas abertas agora`, `1 unidade`, `100% online`) — hoje são texto fixo.
- **Filtros por área** (`.jobs-filters` — Produção, Manutenção, Logística,
  Reciclagem, PCD) — hoje são apenas visuais (`<span>`, sem funcionalidade de
  filtro real).
- **Busca do hero** (`.search-card`, campos "Cargo ou palavra-chave" e
  "Cidade") — formulário sem ação (`onsubmit="return false"`).

## Modal de login / cadastro (`#auth-overlay`)

Ao clicar em "Candidatar-se" em qualquer vaga (`openAuthModal(this)` no
JavaScript no fim do arquivo), abre um modal com:

1. **Tela de login** (`#auth-screen-login`) — campos "E-mail ou CPF" e
   "Senha". Link "Criar uma conta? Clique Aqui!" alterna para o cadastro.
2. **Tela de cadastro** (`#auth-screen-signup`) — campos: nome completo,
   gênero, país, CPF, data de nascimento, telefone, CEP, estado, cidade,
   e-mail (+ confirmação) e senha (+ confirmação). Link "Já tem uma conta?"
   volta para o login.

Hoje o `submit` dos dois formulários só mostra um `alert()` de exemplo
(função `submitAuthForm` no JS) e fecha o modal — **não há autenticação real
nem envio de dados**. O sistema de gestão de vagas deve substituir isso por
chamadas reais de API (registro de candidato, login, associação da
candidatura à vaga selecionada — o título da vaga clicada já é capturado nos
atributos `data-job-title` / `data-job-loc` de cada botão "Candidatar-se" e
exibido no modal via `#auth-job-title` / `#auth-job-loc`).

O modal fecha **somente** pelo botão "✕" (clique fora e tecla Esc foram
desativados de propósito, a pedido do cliente).

## Efeitos implementados

- **Hero "sticky"**: o vídeo de fundo fica fixo (`position:sticky`) enquanto
  o conteúdo abaixo (`.content-overlay`, com `border-radius` arredondado)
  sobe por cima dele ao rolar a página — efeito inspirado no site da ROQT.
- **Scroll-reveal**: elementos com a classe `.reveal` (cards de "Por que a
  Arqplast", cards de vagas, títulos de seção, CTA final) aparecem com
  fade + leve zoom/subida ao entrarem na tela, e o efeito se repete toda vez
  que voltam a ficar visíveis (via `IntersectionObserver`, no script no fim
  do arquivo).
- **Responsividade**: grid de vagas ajusta de 4 → 3 → 2 → 1 colunas conforme
  a largura da tela; hero reduz fontes/espaçamentos em telas de pouca altura
  (notebooks) via `@media (max-height: ...)`.

## Fonte e paleta

- Fonte: **Geist** (Google Fonts), carregada via `<link>` no `<head>`.
- Cores (variáveis CSS em `:root`, topo do `<style>`): `--brand` (azul
  institucional), `--brand-2` (azul-água), `--leaf`/`--leaf-dark` (verde),
  fundo/superfícies em `--bg`/`--surface`/`--surface-2`.

## Próximos passos sugeridos para o sistema de gestão de vagas

1. API para CRUD de vagas (título, área, descrição, tipo de contrato, status
   aberta/fechada) alimentando a seção `#vagas` dinamicamente.
2. Autenticação real de candidato (cadastro/login) substituindo o
   `submitAuthForm` de exemplo.
3. Fluxo de candidatura: ao logar/cadastrar dentro do modal já com uma vaga
   selecionada, registrar a candidatura vinculando candidato + vaga.
4. Painel administrativo (fora deste pacote) para gestão de vagas e
   candidaturas recebidas.
