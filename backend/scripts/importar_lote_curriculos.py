"""Grava no Banco de Talentos uma importação em lote cujo motor foi o Claude
(ver scripts/preparar_lote_curriculos.py e .claude/skills/importacao-lote-curriculos).

Lê os resultados em <trabalho>/resultados/*.jsonl e grava cada currículo pelo
mesmo caminho da importação do sistema:
- normalização dos dados pessoais e criação do candidato com
  `criar_candidato_importado` (arquivo com nome aleatório, Auditoria);
- alerta de ex-colaborador da Arqplast (`passagem_empresa`) e índice da busca
  inteligente (texto + experiências), a partir do que o Claude extraiu;
- compatibilidade com as vagas gravada por `_persistir_sugestoes_iaap`
  (notas por critério, pesos e versão da rubrica de cada vaga, histórico);
- com --inscrever-elegiveis, os elegíveis entram em Inscritos como pelo botão
  do painel (`incluir_sugestao_no_pipeline`); os demais ficam só no Banco de
  Talentos, com as sugestões pendentes para o recrutador.

Nenhuma chamada à IAAP. Candidato já cadastrado (mesmo e-mail ou CPF) é
pulado e listado no relatório.

Uso, a partir de backend/ (produção: /usr/bin/python3 em /home/administrator/arq-rsia/backend):
    python scripts/importar_lote_curriculos.py --trabalho DIR --origem PDFS            # simulação
    python scripts/importar_lote_curriculos.py --trabalho DIR --origem PDFS --gravar --inscrever-elegiveis
"""
import argparse
import glob
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.auditoria import registrar_auditoria  # noqa: E402
from app.config import CURRICULO_TAMANHO_MAXIMO  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.email_curriculos import ErroDefinitivo, _campos_do_cadastro, _email_valido  # noqa: E402
from app.models import Candidato, CandidatoExperiencia, SugestaoVagaIAAP, Vaga  # noqa: E402
from app.perfil_profissional import extrair_resposta as validar_experiencias, normalizar_busca  # noqa: E402
from app.routers.candidatos import (  # noqa: E402
    _extrair_lista_sugestoes_iaap,
    _persistir_sugestoes_iaap,
    buscar_candidato_existente,
    criar_candidato_importado,
    incluir_sugestao_no_pipeline,
)
from app.routers.vagas import STATUS_PUBLICO_PADRAO  # noqa: E402

EXTENSOES = {".pdf", ".docx"}
CHAVES_CADASTRO = {
    "nome", "email", "cpf", "genero", "pais", "nascimento", "telefone", "cep", "estado", "cidade",
    "estado_civil", "formacao", "ultimo_cargo", "pcd", "possui_filhos", "pretensao_salarial",
    "ultima_empresa", "ultimo_salario",
}


def ler_jsonl(padrao: str) -> tuple[dict, list[str]]:
    dados, problemas = {}, []
    for caminho in sorted(glob.glob(padrao)):
        for numero, linha in enumerate(open(caminho, encoding="utf-8"), start=1):
            if not linha.strip():
                continue
            onde = f"{os.path.basename(caminho)}:{numero}"
            try:
                item = json.loads(linha)
            except json.JSONDecodeError as erro:
                problemas.append(f"{onde}: JSON inválido ({erro})")
                continue
            arquivo = item.get("arquivo") if isinstance(item, dict) else None
            if not arquivo:
                problemas.append(f"{onde}: sem o campo \"arquivo\"")
            elif arquivo in dados:
                problemas.append(f"{onde}: \"{arquivo}\" repetido")
            else:
                dados[arquivo] = item
    return dados, problemas


def validar(cadastros: dict, compats: dict, origem: str, trabalho: str) -> list[str]:
    problemas = []
    for arquivo, item in cadastros.items():
        cadastro = item.get("cadastro")
        if not isinstance(cadastro, dict) or not CHAVES_CADASTRO.issubset(cadastro):
            problemas.append(f"{arquivo}: \"cadastro\" sem todas as chaves esperadas")
        try:
            validar_experiencias(json.dumps({"experiencias": item.get("experiencias")}))
        except ValueError as erro:
            problemas.append(f"{arquivo}: experiências inválidas ({erro})")
        if not isinstance(item.get("trabalhou_na_arqplast"), bool):
            problemas.append(f"{arquivo}: \"trabalhou_na_arqplast\" deve ser true ou false")
        if not os.path.exists(os.path.join(origem, arquivo)):
            problemas.append(f"{arquivo}: arquivo não encontrado em --origem")
        if not os.path.exists(os.path.join(trabalho, "textos", arquivo + ".txt")):
            problemas.append(f"{arquivo}: texto não encontrado em textos/")
    for arquivo, item in compats.items():
        if arquivo not in cadastros:
            problemas.append(f"{arquivo}: tem compatibilidade mas não tem cadastro")
            continue
        try:
            _extrair_lista_sugestoes_iaap(json.dumps(item.get("avaliacoes")))
        except (ValueError, TypeError) as erro:
            problemas.append(f"{arquivo}: avaliações fora do contrato da IAAP ({erro})")
    return problemas


def gravar_indice(sessao, candidato: Candidato, item: dict, texto: str) -> None:
    candidato.curriculo_texto = normalizar_busca(texto) or None
    for ordem, experiencia in enumerate(validar_experiencias(json.dumps({"experiencias": item["experiencias"]}))):
        sessao.add(CandidatoExperiencia(
            candidato_id=candidato.id, empresa_normalizada=normalizar_busca(experiencia["empresa"]),
            ordem=ordem, **experiencia,
        ))
    candidato.perfil_indexado_em = datetime.utcnow()
    candidato.passagem_empresa = "sim" if item["trabalhou_na_arqplast"] else "nao"
    candidato.passagem_empresa_trecho = (item.get("trecho_arqplast") or None) if item["trabalhou_na_arqplast"] else None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--trabalho", required=True, help="pasta gerada por preparar_lote_curriculos.py")
    parser.add_argument("--origem", required=True, help="pasta com os currículos originais (PDF/DOCX)")
    parser.add_argument("--responsavel", default="Importação em lote (Claude)")
    parser.add_argument("--inscrever-elegiveis", action="store_true",
                        help="inclui em Inscritos as vagas em que o candidato for elegível")
    parser.add_argument("--revisao-pendente", action="store_true",
                        help="marca os importados com o selo de revisão pendente")
    parser.add_argument("--gravar", action="store_true", help="sem isto, só simula")
    args = parser.parse_args()

    cadastros, problemas = ler_jsonl(os.path.join(args.trabalho, "resultados", "cadastro_*.jsonl"))
    compats, problemas_compat = ler_jsonl(os.path.join(args.trabalho, "resultados", "compat_*.jsonl"))
    problemas += problemas_compat + validar(cadastros, compats, args.origem, args.trabalho)
    textos = {os.path.basename(p)[:-4] for p in glob.glob(os.path.join(args.trabalho, "textos", "*.txt"))}
    sem_resultado = sorted(textos - set(cadastros))
    if problemas:
        print("Resultados com problema — corrija antes de importar:")
        print("\n".join(f"  - {p}" for p in problemas))
        return 1

    sessao = SessionLocal()
    relatorio = {"modo": "gravado" if args.gravar else "simulação", "importados": [], "pulados": [],
                 "sem_resultado": sem_resultado, "inscritos": 0}
    try:
        for arquivo, item in sorted(cadastros.items()):
            cadastro = item["cadastro"]
            email = _email_valido(cadastro.get("email"))
            if not email:
                relatorio["pulados"].append({"arquivo": arquivo, "motivo": "sem e-mail válido no currículo"})
                continue
            try:
                campos = _campos_do_cadastro(cadastro, email)
            except ErroDefinitivo as erro:
                relatorio["pulados"].append({"arquivo": arquivo, "motivo": str(erro)})
                continue
            existente = buscar_candidato_existente(sessao, email, campos.get("cpf"))
            if existente:
                relatorio["pulados"].append({"arquivo": arquivo, "motivo": f"já cadastrado: {existente.nome} (ID {existente.id})"})
                continue
            extensao = os.path.splitext(arquivo)[1].lower()
            with open(os.path.join(args.origem, arquivo), "rb") as entrada:
                conteudo = entrada.read()
            if extensao not in EXTENSOES or not conteudo or len(conteudo) > CURRICULO_TAMANHO_MAXIMO:
                relatorio["pulados"].append({"arquivo": arquivo, "motivo": "formato não aceito, vazio ou maior que 5 MB"})
                continue
            if not args.gravar:
                relatorio["importados"].append({"arquivo": arquivo, "nome": campos["nome"], "email": email})
                continue

            candidato = criar_candidato_importado(
                sessao, campos, conteudo, extensao, arquivo, args.responsavel,
                f'Importou o currículo de "{campos["nome"]}" para o Banco de Talentos (importação em lote, motor Claude).',
                origem="lote", revisao_pendente=args.revisao_pendente,
            )
            with open(os.path.join(args.trabalho, "textos", arquivo + ".txt"), encoding="utf-8") as entrada:
                gravar_indice(sessao, candidato, item, entrada.read())
            sessao.commit()

            avaliacoes = (compats.get(arquivo) or {}).get("avaliacoes") or []
            vagas_abertas = {
                v.id for v in sessao.query(Vaga).filter(
                    Vaga.id.in_([a["vaga_id"] for a in avaliacoes]), Vaga.status == STATUS_PUBLICO_PADRAO,
                ).all()
            } if avaliacoes else set()
            if vagas_abertas:
                _persistir_sugestoes_iaap(candidato.id, vagas_abertas, json.dumps(avaliacoes, ensure_ascii=False))
            inscrito_em = []
            if args.inscrever_elegiveis and vagas_abertas:
                sessao.expire_all()
                for sugestao in sessao.query(SugestaoVagaIAAP).filter(
                    SugestaoVagaIAAP.candidato_id == candidato.id,
                    SugestaoVagaIAAP.status == "pendente",
                    SugestaoVagaIAAP.elegivel.is_(True),
                ).all():
                    if incluir_sugestao_no_pipeline(
                        sessao, sugestao, args.responsavel,
                        "Incluído em Inscritos pela importação em lote (compatibilidade avaliada pelo Claude).",
                    ):
                        inscrito_em.append(sugestao.vaga_id)
                if inscrito_em:
                    registrar_auditoria(
                        sessao, "adicionou sugestões ao pipeline", "candidato", candidato.id,
                        f'Incluiu "{candidato.nome}" em Inscritos nas vagas {inscrito_em} (importação em lote).',
                        args.responsavel,
                    )
                sessao.commit()
                relatorio["inscritos"] += len(inscrito_em)
            relatorio["importados"].append({"arquivo": arquivo, "candidato_id": candidato.id,
                                            "nome": candidato.nome, "inscrito_em": inscrito_em})
    finally:
        sessao.close()

    destino = os.path.join(args.trabalho, f"relatorio_{'importacao' if args.gravar else 'simulacao'}.json")
    with open(destino, "w") as saida:
        json.dump(relatorio, saida, ensure_ascii=False, indent=2)
    print(f"{relatorio['modo'].upper()}: {len(relatorio['importados'])} importado(s), "
          f"{relatorio['inscritos']} inscrição(ões), {len(relatorio['pulados'])} pulado(s), "
          f"{len(sem_resultado)} sem resultado do Claude. Relatório: {destino}")
    for pulado in relatorio["pulados"]:
        print(f"  - pulado {pulado['arquivo']}: {pulado['motivo']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
