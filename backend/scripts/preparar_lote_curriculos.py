"""Prepara uma importação em lote de currículos em que o motor é o Claude
(Claude Code), e não a IAAP — ver .claude/skills/importacao-lote-curriculos.

Extrai o texto de cada currículo, divide em lotes e escreve as instruções
que o Claude segue para cada lote. As instruções são montadas a partir dos
mesmos prompts da IAAP (cadastro, experiências, passagem pela Arqplast e
compatibilidade com as vagas), para o resultado seguir as mesmas regras da
importação pelo sistema. Nada é gravado no banco.

Uso, a partir de backend/:
    .venv/bin/python scripts/preparar_lote_curriculos.py \\
        --origem /caminho/dos/pdfs --destino /caminho/do/trabalho --vagas 1 --lotes 8

Saída em --destino:
    textos/<arquivo>.txt            texto completo de cada currículo
    lotes/lote_NN.txt               nomes dos arquivos de cada lote
    instrucoes_cadastro.md          o que extrair e o formato de resposta
    instrucoes_compatibilidade.md   (com --vagas) a avaliação por vaga
    resultados/                     onde o Claude grava os .jsonl de cada lote
    manifesto.json                  resumo do preparo
"""
import argparse
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import SessionLocal  # noqa: E402
from app.ia_utils import extrair_texto_curriculo  # noqa: E402
from app.models import Vaga  # noqa: E402
from app.routers.candidatos import (  # noqa: E402
    INSTRUCOES_SUGESTOES_VAGAS,
    descrever_vagas_para_iaap,
    prompt_extracao_cadastro,
)
from app.routers.vagas import STATUS_PUBLICO_PADRAO  # noqa: E402

EXTENSOES = {".pdf", ".doc", ".docx"}

FORMATO_CADASTRO = """
## Regras adicionais do lote (mesmas da indexação e do alerta de ex-colaborador)

- `experiencias`: TODAS as experiências profissionais (empregos, estágios,
  prestação de serviço), da mais recente para a mais antiga. NÃO inclua
  escolas, faculdades, cursos, endereços nem referências. Use o nome da
  empresa como está no currículo. Currículos exportados do RH Gestor trazem
  uma ficha e, depois dela, o currículo original anexado — leia os dois: o
  anexo costuma ter as empresas mais antigas.
- `trabalhou_na_arqplast`: true somente se o currículo indicar que a pessoa
  JÁ TRABALHOU na Arqplast (emprego, estágio ou prestação de serviço). Carta
  de apresentação ou objetivo dirigido à Arqplast ("quero contribuir com a
  Arqplast") NÃO conta. Sem menção à Arqplast, use false. Em
  `trecho_arqplast`, copie o trecho que comprova (ou null).

## Formato da resposta

Grave em `resultados/cadastro_<lote>.jsonl` UMA linha JSON por currículo do
lote, sem texto fora do JSON:

{"arquivo": "<nome exato do arquivo>", "cadastro": {<as chaves acima>}, "experiencias": [{"empresa": "...", "cargo": "... ou null", "cidade": "... ou null", "inicio": "MM/AAAA, AAAA ou null", "fim": "MM/AAAA, AAAA, atual ou null"}], "trabalhou_na_arqplast": false, "trecho_arqplast": null}
"""

FORMATO_COMPATIBILIDADE = """
## Formato da resposta

O <candidato> é o texto de `textos/<arquivo>.txt`. Grave em
`resultados/compat_<lote>.jsonl` UMA linha JSON por currículo do lote, com a
lista no formato acima (uma entrada por vaga), sem texto fora do JSON:

{"arquivo": "<nome exato do arquivo>", "avaliacoes": [{"vaga_id": 1, "criterios": {...}, "eliminatorios_atendidos": true, "motivos_eliminacao": [], "justificativa": "...", "pontos_fortes": ["..."], "pontos_atencao": ["..."]}]}

Não calcule nota final nem diga se é compatível: o script de importação
calcula com os pesos, a nota mínima e os eliminatórios de cada vaga.
"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--origem", required=True, help="pasta com os currículos (PDF/DOCX)")
    parser.add_argument("--destino", required=True, help="pasta de trabalho do lote")
    parser.add_argument("--vagas", default="", help="IDs das vagas para avaliar compatibilidade, ex.: 1,3")
    parser.add_argument("--lotes", type=int, default=8)
    args = parser.parse_args()

    arquivos = sorted(f for f in os.listdir(args.origem) if os.path.splitext(f)[1].lower() in EXTENSOES)
    if not arquivos:
        raise SystemExit("Nenhum PDF ou DOCX na pasta de origem.")
    for pasta in ("textos", "lotes", "resultados"):
        os.makedirs(os.path.join(args.destino, pasta), exist_ok=True)

    lidos, sem_texto = [], []
    for arquivo in arquivos:
        try:
            texto = extrair_texto_curriculo(os.path.join(args.origem, arquivo), limite=None)
        except Exception as erro:
            sem_texto.append({"arquivo": arquivo, "motivo": str(getattr(erro, "detail", erro))})
            continue
        with open(os.path.join(args.destino, "textos", arquivo + ".txt"), "w") as saida:
            saida.write(texto)
        lidos.append(arquivo)

    quantidade = max(1, min(args.lotes, len(lidos)))
    for indice in range(quantidade):
        with open(os.path.join(args.destino, "lotes", f"lote_{indice:02d}.txt"), "w") as saida:
            saida.write("\n".join(lidos[indice::quantidade]) + "\n")

    cadastro = prompt_extracao_cadastro("<texto do currículo, em textos/<arquivo>.txt>")
    cadastro = cadastro.replace(
        '"ultimo_salario":""}',
        '"ultimo_salario":""}  (dentro de "cadastro", ver formato abaixo)',
    )
    with open(os.path.join(args.destino, "instrucoes_cadastro.md"), "w") as saida:
        saida.write("# Extração do cadastro (mesmo prompt da importação pela IAAP)\n\n" + cadastro + "\n" + FORMATO_CADASTRO)

    vagas = []
    if args.vagas:
        ids = [int(v) for v in args.vagas.split(",") if v.strip()]
        sessao = SessionLocal()
        try:
            vagas = sessao.query(Vaga).filter(Vaga.id.in_(ids)).order_by(Vaga.id).all()
            fechadas = [v.id for v in vagas if v.status != STATUS_PUBLICO_PADRAO]
            faltando = sorted(set(ids) - {v.id for v in vagas})
            if faltando or fechadas:
                raise SystemExit(f"Vagas inexistentes {faltando} ou não publicadas {fechadas}.")
            with open(os.path.join(args.destino, "instrucoes_compatibilidade.md"), "w") as saida:
                saida.write(
                    "# Compatibilidade com as vagas (mesmo prompt das sugestões da IAAP)\n\n"
                    + INSTRUCOES_SUGESTOES_VAGAS + "\n\n<vagas>\n" + descrever_vagas_para_iaap(vagas) + "\n</vagas>\n"
                    + FORMATO_COMPATIBILIDADE
                )
        finally:
            sessao.close()

    manifesto = {
        "preparado_em": datetime.now().isoformat(timespec="seconds"),
        "origem": os.path.abspath(args.origem),
        "curriculos": len(lidos),
        "lotes": quantidade,
        "vagas": [{"id": v.id, "titulo": v.titulo} for v in vagas],
        "sem_texto": sem_texto,
    }
    with open(os.path.join(args.destino, "manifesto.json"), "w") as saida:
        json.dump(manifesto, saida, ensure_ascii=False, indent=2)
    print(json.dumps(manifesto, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
