---
name: importacao-lote-curriculos
description: Importação em lote de currículos para o Banco de Talentos do arq-rsia usando o próprio Claude como motor (sem IAAP local nem Gemini) — extrai cadastro, experiências e alerta de ex-colaborador, avalia compatibilidade com vagas e grava pelo mesmo caminho da importação do sistema. Use quando o usuário pedir para importar/migrar uma pasta de currículos em lote (ex.: currículos do RH Gestor numa pasta de rede) "usando o Claude".
---

# Importação em lote de currículos — motor Claude

Modelo usado em 23/09/2026 na migração dos 157 currículos do RH Gestor
(vaga Gerente de Produção), agora com as lacunas daquela carga corrigidas. O
Claude faz o papel da IAAP; dois scripts do repositório cuidam do resto:

- `backend/scripts/preparar_lote_curriculos.py` — extrai os textos, divide em
  lotes e gera as instruções **a partir dos mesmos prompts da IAAP**.
- `backend/scripts/importar_lote_curriculos.py` — valida os resultados e grava
  pelo caminho do sistema (normalização, Auditoria, notas por critério com a
  rubrica de cada vaga, alerta de ex-colaborador, índice da busca, Inscritos).

Nenhum passo chama a IAAP. Confirme com o usuário antes de gravar em produção.

## 1. Combinar com o usuário

- Pasta de origem e ambiente (produção = `/home/administrator/arq-rsia`,
  Python `/usr/bin/python3`; dev = `/home/administrator/arq-rsia-dev`, `.venv`).
- Vaga(s) para avaliar compatibilidade (IDs; precisam estar publicadas) ou
  nenhuma (só Banco de Talentos).
- Se os elegíveis entram direto em **Inscritos** (`--inscrever-elegiveis`) ou
  ficam como sugestões pendentes para o recrutador decidir.
- Se os importados recebem o selo de revisão (`--revisao-pendente`).

## 2. Copiar os currículos para uma pasta de trabalho

Use o scratchpad da sessão, **não** `backend/storage/curriculos` (o script de
gravação copia cada arquivo para lá com nome aleatório; copiar os originais
direto para o storage deixa duplicatas com nomes legíveis). Pasta de rede:

```bash
mkdir -p "$TRABALHO/pdfs"
smbclient //192.168.0.163/arquivos -N -c "cd curriculos; lcd $TRABALHO/pdfs; prompt OFF; mget *.pdf; mget *.doc; mget *.docx"
```

PDF, DOC e DOCX são lidos. PDF digitalizado passa pelo OCR local (Tesseract),
então a preparação demora uns 5 s a mais por página escaneada.

## 3. Preparar

```bash
cd <backend do ambiente>
<python> scripts/preparar_lote_curriculos.py --origem "$TRABALHO/pdfs" --destino "$TRABALHO/lote" --vagas 1 --lotes 8
```

Confira `manifesto.json` (`sem_texto` lista PDFs só-imagem/protegidos — avise
o usuário; eles não entram).

## 4. Processar os lotes (o Claude é o motor)

Para cada `lotes/lote_NN.txt`, ler `instrucoes_cadastro.md` (e
`instrucoes_compatibilidade.md`, se existir) e o texto de cada arquivo em
`textos/`, e gravar:

- `resultados/cadastro_lote_NN.jsonl` — uma linha JSON por currículo;
- `resultados/compat_lote_NN.jsonl` — uma linha JSON por currículo (se houver vagas).

Siga os formatos das instruções **à risca** (JSON, nunca separadores como
`|||`, que desalinharam campos em 2026-09-23). Não calcule nota final nem
"compatível": o script calcula com os pesos, nota mínima e eliminatórios da vaga.

Em lotes grandes, com o aval do usuário, processe os lotes em paralelo com um
subagente por lote. Prompt de cada subagente:

> Você vai processar o lote `<lote_NN.txt>` de uma importação de currículos.
> Leia `<TRABALHO>/lote/instrucoes_cadastro.md` [e `instrucoes_compatibilidade.md`]
> e siga exatamente as regras e o formato. Para cada arquivo listado em
> `<TRABALHO>/lote/lotes/<lote_NN.txt>`, leia `<TRABALHO>/lote/textos/<arquivo>.txt`
> e grave uma linha JSON por currículo em
> `<TRABALHO>/lote/resultados/cadastro_<lote_NN>.jsonl` [e `compat_<lote_NN>.jsonl`].
> Não use nenhuma API de IA externa; não invente dados ausentes. Ao terminar,
> informe quantas linhas gravou e quais currículos ficaram sem e-mail.

Se a sessão bater no limite de uso, ao retomar verifique quais
`resultados/*.jsonl` estão completos (uma linha por arquivo do lote) e refaça
só os incompletos.

## 5. Validar (simulação)

```bash
<python> scripts/importar_lote_curriculos.py --trabalho "$TRABALHO/lote" --origem "$TRABALHO/pdfs"
```

Qualquer problema de formato bloqueia a importação inteira e é listado —
corrija o `.jsonl` e rode de novo. Mostre ao usuário o resumo
(`relatorio_simulacao.json`): quantos entram, quantos pulados e por quê
(sem e-mail, já cadastrado), quantos sem resultado.

## 6. Gravar

Depois do OK do usuário, backup e gravação:

```bash
<python> scripts/backup_postgres.py
<python> scripts/importar_lote_curriculos.py --trabalho "$TRABALHO/lote" --origem "$TRABALHO/pdfs" --gravar [--inscrever-elegiveis] [--revisao-pendente]
```

Responsável na Auditoria: "Importação em lote (Claude)" — nunca rotule como
IAAP. Os candidatos ficam com `origem = "lote"`.

## 7. Encerrar

- Relatório para o usuário: importados, inscritos por vaga, pulados com motivo
  (`relatorio_importacao.json`); se ele pedir planilha, gere a partir do
  relatório e dos `compat_*.jsonl`.
- Apague a pasta de trabalho (textos e PDFs são dados pessoais).
