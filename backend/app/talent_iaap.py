"""Talent IAAP: busca de profissionais fora do Banco de Talentos.

Fluxo (no estilo do Juicebox/PeopleGPT):
1. a IAAP converte a frase do recrutador em critérios + uma descrição de
   busca ("Gerente de Produção em indústria de plásticos na região de
   Sorocaba, SP, Brasil");
2. a descrição vai para a Exa (busca semântica) e, no "buscar mais", os
   cargos + cidades vão para a Icypeas (app/talent_fontes.py);
3. cada perfil é comparado com os critérios de forma determinística — como
   na busca do Banco de Talentos (app/busca_talentos.py) — para a nota ser
   explicável: cada critério recebe atende / parcial / sem dado / não atende
   com o trecho do perfil que justifica.

Nota 0-100: soma dos pesos dos critérios preenchidos, ponderada pelo
crédito do status (atende 1, parcial 0,5, sem dado 0,25, não atende 0).
"Sem dado" vale um pouco porque perfis externos raramente listam formação
e competências — a ausência não é evidência de que a pessoa não tem.
"""
import json
import re
from datetime import date, datetime, timedelta
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from . import config
from .busca_talentos import _UFS, empresa_casa, expressao_casa
from .llm_gateway import gerar_texto_llm, tarefa_versionada
from .cargos_aderentes import serializar_cargos_aderentes
from .models import Candidato, CandidatoExperiencia, TalentBusca
from .perfil_profissional import MAXIMO_EXPERIENCIAS, normalizar_busca
from .talent_fontes import normalizar_linkedin

CRITERIOS = ("cargos", "cidades", "estados", "setores", "empresas", "formacao", "competencias")
MAXIMO_POR_CRITERIO = 15
PESOS = {
    "cargos": 35, "cidades": 15, "estados": 5, "setores": 15, "empresas": 10,
    "anos_experiencia_min": 10, "formacao": 5, "competencias": 5,
}
CREDITO = {"atende": 1.0, "parcial": 0.5, "sem_dado": 0.25, "nao_atende": 0.0}
_LIGACOES = {"de", "do", "da", "dos", "das", "e", "em", "na", "no", "of", "and", "the"}
_NOME_UF = {sigla: nome for nome, sigla in _UFS.items()}
# Nome por extenso, com acento, para a frase enviada à busca semântica.
_NOME_UF_EXIBICAO = {
    "ac": "Acre", "al": "Alagoas", "ap": "Amapá", "am": "Amazonas", "ba": "Bahia", "ce": "Ceará",
    "df": "Distrito Federal", "es": "Espírito Santo", "go": "Goiás", "ma": "Maranhão", "mt": "Mato Grosso",
    "ms": "Mato Grosso do Sul", "mg": "Minas Gerais", "pa": "Pará", "pb": "Paraíba", "pr": "Paraná",
    "pe": "Pernambuco", "pi": "Piauí", "rj": "Rio de Janeiro", "rn": "Rio Grande do Norte",
    "rs": "Rio Grande do Sul", "ro": "Rondônia", "rr": "Roraima", "sc": "Santa Catarina", "sp": "São Paulo",
    "se": "Sergipe", "to": "Tocantins",
}


# ---- Critérios ----

def _limpar_lista(valores) -> list[str]:
    if isinstance(valores, str):
        valores = [valores]
    if not isinstance(valores, list):
        raise ValueError("Cada critério deve ser uma lista.")
    vistos, limpos = set(), []
    for valor in valores:
        texto = " ".join(str(valor or "").split())[:120]
        chave = normalizar_busca(texto)
        if chave and chave not in vistos:
            vistos.add(chave)
            limpos.append(texto)
    return limpos[:MAXIMO_POR_CRITERIO]


def normalizar_filtros(dados) -> dict:
    """Formato único dos critérios, venha da IAAP ou dos chips do painel."""
    if not isinstance(dados, dict):
        raise ValueError("Os filtros devem ser um objeto.")
    filtros = {criterio: _limpar_lista(dados.get(criterio) or []) for criterio in CRITERIOS}
    filtros["estados"] = [e.upper() if len(e) == 2 else e for e in filtros["estados"]]
    anos = dados.get("anos_experiencia_min")
    try:
        anos = int(anos) if anos not in (None, "") else None
    except (TypeError, ValueError):
        anos = None
    filtros["anos_experiencia_min"] = anos if anos and 0 < anos <= 50 else None
    filtros["descricao_busca"] = " ".join(str(dados.get("descricao_busca") or "").split())[:500]
    return filtros


def filtros_vazios(filtros: dict) -> bool:
    return not filtros.get("descricao_busca") and not any(filtros.get(c) for c in CRITERIOS)


def descricao_para_busca(filtros: dict) -> str:
    """Frase enviada à Exa. Usa a da IAAP (ou a editada no painel); sem ela,
    monta a partir dos critérios."""
    if filtros.get("descricao_busca"):
        return filtros["descricao_busca"]
    partes = [" ou ".join(filtros["cargos"][:3]) or "Profissional"]
    if filtros["setores"]:
        partes.append("no setor de " + ", ".join(filtros["setores"][:6]))
    if filtros["empresas"]:
        partes.append("com passagem por " + ", ".join(filtros["empresas"][:3]))
    if filtros["anos_experiencia_min"]:
        partes.append(f"com {filtros['anos_experiencia_min']}+ anos de experiência")
    locais = filtros["cidades"][:4] + [_NOME_UF_EXIBICAO.get(e.lower(), e) for e in filtros["estados"][:2]]
    partes.append(("em " + ", ".join(locais) + ", Brasil") if locais else "no Brasil")
    return " ".join(partes)


def _montar_prompt(consulta: str) -> str:
    return (
        "Você ajuda uma recrutadora de uma indústria de plásticos (Arqplast, "
        "Boituva-SP) a procurar profissionais em bases externas como o LinkedIn. "
        "Converta o pedido abaixo em critérios de busca.\n"
        "- cargos: o cargo pedido e de 2 a 5 títulos equivalentes, em português "
        "e em inglês (ex.: Gerente de Produção, Gerente Industrial, Production Manager).\n"
        "- cidades: cidades citadas. Se o pedido falar em \"região de X\", inclua X "
        "e até 8 cidades vizinhas a ela.\n"
        "- estados: siglas UF citadas ou implícitas nas cidades.\n"
        "- setores: setores ou segmentos de indústria desejados, em palavras curtas "
        "(ex.: plástico, embalagem, extrusão, injeção).\n"
        "- empresas: empresas onde a pessoa deve ter trabalhado.\n"
        "- formacao: cursos ou formações exigidos.\n"
        "- competencias: habilidades, máquinas, softwares ou certificações.\n"
        "- anos_experiencia_min: número mínimo de anos no cargo, ou null.\n"
        "- descricao_busca: uma frase em português descrevendo o profissional ideal, "
        "com cargo, setor e localização, terminando em \"Brasil\".\n"
        "Deixe vazio o que o pedido não mencionar. Não invente requisitos.\n\n"
        f"Pedido: \"\"\"\n{consulta[:3000]}\n\"\"\"\n\n"
        "Responda ESTRITAMENTE em JSON, sem texto fora dele: "
        '{"cargos": [], "cidades": [], "estados": [], "setores": [], "empresas": [], '
        '"formacao": [], "competencias": [], "anos_experiencia_min": null, "descricao_busca": ""}'
    )


def _extrair_resposta(texto: str) -> dict:
    limpo = texto.strip().replace("```json", "").replace("```", "").strip()
    inicio, fim = limpo.find("{"), limpo.rfind("}")
    if inicio == -1 or fim <= inicio:
        raise ValueError("A resposta não contém um objeto JSON.")
    return normalizar_filtros(json.loads(limpo[inicio : fim + 1]))


def interpretar_consulta(consulta: str, modo: Optional[str] = None) -> dict:
    resultado = gerar_texto_llm(
        _montar_prompt(consulta),
        modo=modo,
        num_predict=900,
        temperature=0.0,
        tarefa=tarefa_versionada("talent.busca.interpretar"),
        validar=_extrair_resposta,
        json_estruturado=True,
    )
    return _extrair_resposta(resultado.texto)


# ---- Aderência ----

def menciona(procurada: str, texto: str) -> bool:
    """Palavras-chave já normalizadas presentes no texto, aceitando variação
    de final ("plastico" casa "plasticas", "embalagem" casa "embalagens")."""
    palavras = [p for p in procurada.split() if p not in _LIGACOES] or procurada.split()
    alvo = texto.split()
    if not palavras or not alvo:
        return False

    def casa(palavra: str) -> bool:
        if len(palavra) < 4:
            return palavra in alvo
        # Palavra longa: tira só as 2 últimas letras ("polimeros" → "polimer"),
        # para "polimeros" não casar com "Polimet Metalúrgica".
        radical = palavra[: max(6, len(palavra) - 2)] if len(palavra) > 6 else palavra[: max(4, len(palavra) - 1)]
        return any(t.startswith(radical) for t in alvo)

    return all(casa(p) for p in palavras)


def _texto_experiencia(e: dict) -> str:
    periodo = " a ".join(p for p in (e.get("inicio"), e.get("fim") or ("atual" if e.get("inicio") else None)) if p)
    return " — ".join(p for p in (e.get("cargo"), e.get("empresa"), periodo) if p)


def _meses(inicio: Optional[str], fim: Optional[str], hoje: date) -> int:
    def ler(valor: Optional[str]) -> Optional[tuple[int, int]]:
        if not valor:
            return None
        partes = valor.split("-")
        return int(partes[0]), int(partes[1]) if len(partes) > 1 else 1

    comeco = ler(inicio)
    if not comeco:
        return 0
    final = ler(fim) or (hoje.year, hoje.month)
    return max(0, (final[0] - comeco[0]) * 12 + final[1] - comeco[1])


def _resultado(criterio: str, status: str, valor: str = "", trecho: str = "") -> dict:
    return {"criterio": criterio, "status": status, "valor": valor, "trecho": trecho}


def _avaliar(criterio: str, valores, perfil: dict, hoje: date) -> dict:
    experiencias = perfil.get("experiencias") or []
    atual = [e for e in experiencias if not e.get("fim")] or experiencias[:1]
    anteriores = [e for e in experiencias if e not in atual]
    local = normalizar_busca(perfil.get("localizacao"))

    if criterio == "cargos":
        chaves = [(v, normalizar_busca(v)) for v in valores]
        cargo_atual = normalizar_busca(perfil.get("cargo_atual"))
        for valor, chave in chaves:
            if cargo_atual and expressao_casa(chave, cargo_atual):
                return _resultado(criterio, "atende", valor, f"Cargo atual: {perfil['cargo_atual']}")
        for e in anteriores:
            for valor, chave in chaves:
                if e.get("cargo") and expressao_casa(chave, normalizar_busca(e["cargo"])):
                    return _resultado(criterio, "parcial", valor, f"Já atuou: {_texto_experiencia(e)}")
        return _resultado(criterio, "nao_atende", ", ".join(valores[:3]), perfil.get("cargo_atual") or "")

    if criterio == "cidades":
        for valor in valores:
            if local and re.search(rf"\b{re.escape(normalizar_busca(valor))}\b", local):
                return _resultado(criterio, "atende", valor, perfil.get("localizacao") or "")
        for e in experiencias:
            for valor in valores:
                if e.get("local") and re.search(rf"\b{re.escape(normalizar_busca(valor))}\b", normalizar_busca(e["local"])):
                    return _resultado(criterio, "parcial", valor, f"Trabalhou em {e['local']}: {_texto_experiencia(e)}")
        if not local:
            return _resultado(criterio, "sem_dado", ", ".join(valores[:3]))
        return _resultado(criterio, "nao_atende", ", ".join(valores[:3]), perfil.get("localizacao") or "")

    if criterio == "estados":
        for valor in valores:
            nome = _NOME_UF.get(valor.lower(), normalizar_busca(valor))
            if local and (re.search(rf"\b{re.escape(nome)}\b", local) or re.search(rf"\b{valor.lower()}\b", local)):
                return _resultado(criterio, "atende", valor, perfil.get("localizacao") or "")
        if not local:
            return _resultado(criterio, "sem_dado", ", ".join(valores))
        return _resultado(criterio, "nao_atende", ", ".join(valores), perfil.get("localizacao") or "")

    if criterio in ("setores", "competencias"):
        texto_atual = normalizar_busca(" ".join(filter(None, [
            perfil.get("empresa_atual"), perfil.get("setor_empresa"), perfil.get("cargo_atual"), perfil.get("resumo"),
        ])))
        for valor in valores:
            if menciona(normalizar_busca(valor), texto_atual):
                trecho = perfil.get("empresa_atual") or perfil.get("resumo") or ""
                if perfil.get("setor_empresa"):
                    trecho = f"{trecho} ({perfil['setor_empresa']})"
                return _resultado(criterio, "atende", valor, trecho)
        extras = anteriores + ([{"cargo": f["curso"], "empresa": f["instituicao"]} for f in perfil.get("formacao") or []]
                               if criterio == "competencias" else [])
        for e in extras:
            texto = normalizar_busca(f"{e.get('cargo') or ''} {e.get('empresa') or ''}")
            for valor in valores:
                if menciona(normalizar_busca(valor), texto):
                    return _resultado(criterio, "parcial", valor, _texto_experiencia(e))
        # Competência quase nunca aparece no perfil público: ausência ≠ não ter.
        status = "sem_dado" if criterio == "competencias" else "nao_atende"
        return _resultado(criterio, status, ", ".join(valores[:3]), perfil.get("empresa_atual") or "")

    if criterio == "empresas":
        for e in experiencias:
            for valor in valores:
                if e.get("empresa") and empresa_casa(normalizar_busca(valor), normalizar_busca(e["empresa"])):
                    return _resultado(criterio, "atende", valor, _texto_experiencia(e))
        return _resultado(criterio, "nao_atende", ", ".join(valores[:3]))

    if criterio == "formacao":
        cursos = perfil.get("formacao") or []
        for f in cursos:
            alvo = normalizar_busca(f"{f.get('curso') or ''} {f.get('instituicao') or ''}")
            for valor in valores:
                if expressao_casa(normalizar_busca(valor), alvo):
                    return _resultado(criterio, "atende", valor, " — ".join(filter(None, [f.get("curso"), f.get("instituicao")])))
        return _resultado(criterio, "nao_atende" if cursos else "sem_dado", ", ".join(valores[:3]))

    if criterio == "anos_experiencia_min":
        minimo, cargos = valores
        relevantes = [
            e for e in experiencias
            if not cargos or any(e.get("cargo") and expressao_casa(normalizar_busca(c), normalizar_busca(e["cargo"])) for c in cargos)
        ]
        com_data = [e for e in relevantes if e.get("inicio")]
        if not com_data:
            return _resultado(criterio, "sem_dado", f"{minimo}+ anos")
        anos = sum(_meses(e["inicio"], e.get("fim"), hoje) for e in com_data) / 12
        trecho = f"{anos:.1f} anos" + (" no cargo" if cargos else " de experiência")
        status = "atende" if anos >= minimo else "parcial" if anos >= minimo / 2 else "nao_atende"
        return _resultado(criterio, status, f"{minimo}+ anos", trecho)

    raise ValueError(f"Critério desconhecido: {criterio}")


def classificar(pontuacao: int) -> str:
    return "alta" if pontuacao >= 75 else "media" if pontuacao >= 50 else "baixa"


def avaliar_perfil(perfil: dict, filtros: dict, hoje: Optional[date] = None) -> dict:
    """{pontuacao 0-100, classificacao, criterios: [{criterio, status, valor, trecho}]}."""
    hoje = hoje or date.today()
    avaliacoes = [_avaliar(c, filtros[c], perfil, hoje) for c in CRITERIOS if filtros.get(c)]
    if filtros.get("anos_experiencia_min"):
        avaliacoes.append(_avaliar("anos_experiencia_min", (filtros["anos_experiencia_min"], filtros.get("cargos") or []), perfil, hoje))
    peso_total = sum(PESOS[a["criterio"]] for a in avaliacoes)
    if not peso_total:
        return {"pontuacao": 0, "classificacao": "baixa", "criterios": []}
    pontos = sum(PESOS[a["criterio"]] * CREDITO[a["status"]] for a in avaliacoes)
    pontuacao = round(100 * pontos / peso_total)
    return {"pontuacao": pontuacao, "classificacao": classificar(pontuacao), "criterios": avaliacoes}


def ordenar(resultados: list[dict]) -> list[dict]:
    return sorted(resultados, key=lambda r: (-r["pontuacao"], normalizar_busca(r["perfil"].get("nome"))))


# ---- Já está no Banco de Talentos? ----

def localizar_no_banco(db: Session, perfis: list[dict]) -> list[Optional[dict]]:
    """Candidato do Banco de Talentos que é a mesma pessoa do perfil externo:
    - "confirmado": mesmo LinkedIn (candidatos.linkedin_url);
    - "provavel": mesmo nome (sem acento/caixa) e mesma cidade ou empresa;
    - "possivel": só o nome — o recrutador confere antes de importar."""
    linkedins = {normalizar_linkedin(p.get("linkedin_url")) for p in perfis} - {None}
    nomes = {normalizar_busca(p.get("nome")) for p in perfis if p.get("nome")}
    if not nomes and not linkedins:
        return [None] * len(perfis)
    por_linkedin: dict[str, Candidato] = {}
    if linkedins:
        for candidato in db.query(Candidato).filter(Candidato.linkedin_url.in_(linkedins)).all():
            por_linkedin.setdefault(candidato.linkedin_url, candidato)
    por_nome: dict[str, list[Candidato]] = {}
    for candidato in db.query(Candidato).all():
        chave = normalizar_busca(candidato.nome)
        if chave in nomes:
            por_nome.setdefault(chave, []).append(candidato)

    encontrados = []
    for perfil in perfis:
        mesmo_linkedin = por_linkedin.get(normalizar_linkedin(perfil.get("linkedin_url")) or "")
        if mesmo_linkedin:
            encontrados.append({"candidato_id": mesmo_linkedin.id, "nome": mesmo_linkedin.nome, "confianca": "confirmado"})
            continue
        candidatos = por_nome.get(normalizar_busca(perfil.get("nome")), [])
        if not candidatos:
            encontrados.append(None)
            continue
        local = normalizar_busca(perfil.get("localizacao"))
        empresas = [normalizar_busca(e.get("empresa")) for e in perfil.get("experiencias") or [] if e.get("empresa")]

        def coincide(c: Candidato) -> bool:
            cidade = normalizar_busca(c.cidade)
            ultima = normalizar_busca(c.ultima_empresa)
            return bool((cidade and re.search(rf"\b{re.escape(cidade)}\b", local))
                        or (ultima and any(empresa_casa(ultima, e) for e in empresas)))

        melhor = next((c for c in candidatos if coincide(c)), candidatos[0])
        encontrados.append({
            "candidato_id": melhor.id,
            "nome": melhor.nome,
            "confianca": "provavel" if coincide(melhor) else "possivel",
        })
    return encontrados


# ---- Histórico (talent_buscas) ----

def expurgar_resultados_antigos(db: Session, agora: Optional[datetime] = None) -> int:
    """Apaga os perfis externos das buscas mais antigas que
    TALENT_RETENCAO_DIAS (LGPD). A busca e o custo continuam no histórico."""
    agora = agora or datetime.utcnow()
    limite = agora - timedelta(days=config.TALENT_RETENCAO_DIAS)
    antigas = (db.query(TalentBusca)
               .filter(TalentBusca.atualizado_em < limite, TalentBusca.resultados_expurgados_em.is_(None))
               .all())
    for busca in antigas:
        busca.resultados = None
        busca.pagina_icypeas = None
        busca.resultados_expurgados_em = agora
    return len(antigas)


def gasto_do_mes(db: Session, agora: Optional[datetime] = None) -> tuple[int, int]:
    """(custo em micro-USD, quantidade de buscas) do mês corrente (UTC)."""
    agora = agora or datetime.utcnow()
    inicio = agora.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    custo, quantidade = (db.query(func.coalesce(func.sum(TalentBusca.custo_micro), 0), func.count(TalentBusca.id))
                         .filter(TalentBusca.criado_em >= inicio).one())
    return int(custo or 0), int(quantidade or 0)


# ---- Importação para o Banco de Talentos ----

_PAISES_BRASIL = {"brazil", "brasil"}


def separar_localizacao(localizacao: Optional[str]) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """"Sorocaba, São Paulo, Brazil" → ("Sorocaba", "SP", "Brasil")."""
    partes = [p.strip() for p in (localizacao or "").split(",") if p.strip()]
    pais = None
    if partes and normalizar_busca(partes[-1]) in _PAISES_BRASIL:
        pais = "Brasil"
        partes = partes[:-1]
    estado = None
    if partes:
        chave = normalizar_busca(re.sub(r"^(state of|estado de)\s+", "", partes[-1], flags=re.I))
        sigla = _UFS.get(chave) or (chave if chave in _NOME_UF else None)
        if sigla:
            estado = sigla.upper()
            partes = partes[:-1]
    cidade = partes[0] if partes else None
    return cidade, estado, pais


def _data_curriculo(valor: Optional[str]) -> Optional[str]:
    """"2021-01" → "01/2021" (formato das experiências extraídas do currículo)."""
    if not valor:
        return None
    partes = valor.split("-")
    return f"{partes[1]}/{partes[0]}" if len(partes) > 1 else partes[0]


def texto_do_perfil(perfil: dict) -> str:
    """Texto pesquisável do perfil externo, no lugar do currículo, para a
    busca inteligente do Banco de Talentos (app/busca_talentos.py)."""
    linhas = [perfil.get("cargo_atual"), perfil.get("empresa_atual"), perfil.get("localizacao"), perfil.get("resumo")]
    for e in perfil.get("experiencias") or []:
        linhas.append(" ".join(filter(None, [e.get("cargo"), e.get("empresa"), e.get("local")])))
    for f in perfil.get("formacao") or []:
        linhas.append(" ".join(filter(None, [f.get("curso"), f.get("instituicao")])))
    return normalizar_busca(" ".join(filter(None, linhas)))


def criar_candidato_de_perfil(db: Session, perfil: dict, email: Optional[str]) -> Candidato:
    """Cria o candidato (sem commit) com o que o perfil público informa. As
    experiências já vêm estruturadas, então o índice da busca do Banco de
    Talentos nasce pronto (perfil_indexado_em preenchido)."""
    cidade, estado, pais = separar_localizacao(perfil.get("localizacao"))
    formacao = next((" — ".join(filter(None, [f.get("curso"), f.get("instituicao")]))
                     for f in perfil.get("formacao") or [] if f.get("curso")), None)
    candidato = Candidato(
        nome=" ".join(perfil["nome"].split())[:200],
        email=email or None,
        cidade=cidade, estado=estado, pais=pais,
        ultimo_cargo=perfil.get("cargo_atual"),
        ultima_empresa=perfil.get("empresa_atual"),
        formacao=formacao,
        cargos_aderentes=serializar_cargos_aderentes([perfil["cargo_atual"]] if perfil.get("cargo_atual") else []),
        linkedin_url=normalizar_linkedin(perfil.get("linkedin_url")),
        origem="talent_iaap",
        curriculo_texto=texto_do_perfil(perfil) or None,
        perfil_indexado_em=datetime.utcnow(),
    )
    db.add(candidato)
    db.flush()
    ordem = 0
    for e in (perfil.get("experiencias") or [])[:MAXIMO_EXPERIENCIAS]:
        if not e.get("empresa") or not normalizar_busca(e["empresa"]):
            continue
        db.add(CandidatoExperiencia(
            candidato_id=candidato.id,
            empresa=e["empresa"][:200],
            empresa_normalizada=normalizar_busca(e["empresa"]),
            cargo=(e.get("cargo") or "")[:200] or None,
            cidade=separar_localizacao(e.get("local"))[0] if e.get("local") else None,
            inicio=_data_curriculo(e.get("inicio")),
            fim=_data_curriculo(e.get("fim")) or ("atual" if e.get("inicio") else None),
            ordem=ordem,
        ))
        ordem += 1
    return candidato
