"""Fontes externas da Talent IAAP: busca de profissionais via treg.to.

Cada provedor devolve um formato próprio; aqui tudo vira o mesmo "perfil
externo" (dict), para a tela e a pontuação de aderência não dependerem do
provedor:

    {fonte, id_externo, nome, cargo_atual, empresa_atual, localizacao,
     linkedin_url, foto_url, resumo, setor_empresa,
     experiencias: [{cargo, empresa, local, inicio, fim}],
     formacao: [{curso, instituicao, inicio, fim}]}

Datas ficam como "AAAA-MM" ou "AAAA" (o que o provedor informar) e `fim`
None significa emprego atual.

- Exa: busca semântica por frase livre ("gerente de produção em indústria
  de plásticos na região de Sorocaba"); traz histórico completo. Motor
  principal — US$ 0,007 por chamada de até 10 perfis.
- Icypeas: filtros estruturados (cargos + locais), só o emprego atual, mas
  com volume e paginação. Complemento do "buscar mais" — US$ 0,00038/perfil.
"""
import re
from dataclasses import dataclass, field
from typing import Optional
from urllib.parse import unquote, urlsplit

from . import treg_client

EXA_ENDPOINT = "exa.people.search"
ICYPEAS_ENDPOINT = "icypeas.people.search"
MAXIMO_POR_BUSCA = 25


@dataclass
class ResultadoBusca:
    perfis: list[dict]
    custo_micro: int = 0
    call_ids: list[str] = field(default_factory=list)
    total_estimado: Optional[int] = None
    proxima_pagina: Optional[str] = None


def normalizar_linkedin(url: Optional[str]) -> Optional[str]:
    """`https://br.linkedin.com/in/jos%C3%A9-x/?trk=1` → `linkedin.com/in/josé-x`.
    Chave para reconhecer a mesma pessoa vinda de provedores diferentes ou
    já cadastrada no Banco de Talentos."""
    if not url:
        return None
    partes = urlsplit(url if "://" in url else f"https://{url}")
    host = partes.netloc.lower()
    if not (host == "linkedin.com" or host.endswith(".linkedin.com")):
        return None
    caminho = unquote(partes.path).rstrip("/").lower()
    if not re.match(r"^/in/[^/]+$", caminho):
        return None
    return f"linkedin.com{caminho}"


def _data(valor) -> Optional[str]:
    """"2021-01-01" → "2021-01"; "2011" → "2011"; "01-2019" → "2019-01"."""
    if not valor:
        return None
    texto = str(valor).strip()
    if m := re.match(r"^(\d{4})-(\d{2})", texto):
        return f"{m.group(1)}-{m.group(2)}"
    if m := re.match(r"^(\d{2})-(\d{4})$", texto):
        return f"{m.group(2)}-{m.group(1)}"
    if m := re.match(r"^(\d{4})$", texto):
        return m.group(1)
    return None


def _texto(valor) -> Optional[str]:
    texto = " ".join(str(valor).split()) if valor else ""
    return texto or None


def _perfil_vazio(fonte: str) -> dict:
    return {
        "fonte": fonte, "id_externo": None, "nome": None, "cargo_atual": None,
        "empresa_atual": None, "localizacao": None, "linkedin_url": None,
        "foto_url": None, "resumo": None, "setor_empresa": None,
        "experiencias": [], "formacao": [],
    }


def _perfil_exa(resultado: dict) -> Optional[dict]:
    entidades = resultado.get("entities") or []
    propriedades = (entidades[0].get("properties") if entidades else None) or {}
    perfil = _perfil_vazio("exa")
    perfil["id_externo"] = resultado.get("id") or resultado.get("url")
    perfil["nome"] = _texto(propriedades.get("name") or resultado.get("title"))
    perfil["localizacao"] = _texto(propriedades.get("location"))
    perfil["linkedin_url"] = resultado.get("url") if normalizar_linkedin(resultado.get("url")) else None
    perfil["foto_url"] = resultado.get("image")
    perfil["resumo"] = _texto((resultado.get("text") or "")[:600])
    for item in propriedades.get("workHistory") or []:
        datas = item.get("dates") or {}
        perfil["experiencias"].append({
            "cargo": _texto(item.get("title")),
            "empresa": _texto((item.get("company") or {}).get("name")),
            "local": _texto(item.get("location")),
            "inicio": _data(datas.get("from")),
            "fim": _data(datas.get("to")),
        })
    for item in propriedades.get("educationHistory") or []:
        datas = item.get("dates") or {}
        perfil["formacao"].append({
            "curso": _texto(item.get("degree")),
            "instituicao": _texto((item.get("institution") or {}).get("name")),
            "inicio": _data(datas.get("from")),
            "fim": _data(datas.get("to")),
        })
    atual = next((e for e in perfil["experiencias"] if not e["fim"]), None)
    if atual is None and perfil["experiencias"]:
        atual = perfil["experiencias"][0]
    if atual:
        perfil["cargo_atual"], perfil["empresa_atual"] = atual["cargo"], atual["empresa"]
    return perfil if perfil["nome"] else None


def _perfil_icypeas(lead: dict) -> Optional[dict]:
    perfil = _perfil_vazio("icypeas")
    nome = " ".join(p for p in (_texto(lead.get("firstname")), _texto(lead.get("lastname"))) if p)
    perfil["nome"] = nome or None
    perfil["id_externo"] = lead.get("profileUrl")
    perfil["linkedin_url"] = lead.get("profileUrl") if normalizar_linkedin(lead.get("profileUrl")) else None
    perfil["localizacao"] = _texto(lead.get("address"))
    perfil["cargo_atual"] = _texto(lead.get("lastJobTitle") or lead.get("headline"))
    perfil["empresa_atual"] = _texto(lead.get("lastCompanyName"))
    perfil["setor_empresa"] = _texto(lead.get("lastCompanyIndustry"))
    perfil["resumo"] = _texto(lead.get("headline") or lead.get("description"))
    if perfil["cargo_atual"] or perfil["empresa_atual"]:
        perfil["experiencias"].append({
            "cargo": perfil["cargo_atual"], "empresa": perfil["empresa_atual"], "local": None,
            "inicio": _data(lead.get("lastJobStartDate")), "fim": None,
        })
    return perfil if perfil["nome"] else None


def buscar_exa(descricao: str, quantidade: int = 10) -> ResultadoBusca:
    """Busca semântica por frase livre, restrita a perfis do LinkedIn."""
    descricao = (descricao or "").strip()
    if not descricao:
        raise ValueError("Descreva o profissional procurado.")
    corpo = {
        "query": descricao,
        "category": "people",
        "numResults": max(1, min(int(quantidade), MAXIMO_POR_BUSCA)),
    }
    resposta = treg_client.chamar(EXA_ENDPOINT, corpo)
    perfis = [p for p in (_perfil_exa(r) for r in resposta.dados.get("results") or []) if p]
    return ResultadoBusca(perfis=perfis, custo_micro=resposta.custo_micro,
                          call_ids=[resposta.call_id] if resposta.call_id else [])


def buscar_icypeas(cargos: list[str], locais: Optional[list[str]] = None, quantidade: int = 10,
                   pagina: Optional[str] = None) -> ResultadoBusca:
    """Filtro estruturado: qualquer um dos `cargos` (OU) em qualquer um dos
    `locais` (OU). `pagina` é o `proxima_pagina` de um resultado anterior."""
    cargos = [c.strip() for c in cargos or [] if c and c.strip()]
    if not cargos:
        raise ValueError("Informe ao menos um cargo para a busca estruturada.")
    filtros = {"currentJobTitle": {"include": cargos}}
    locais = [l.strip() for l in locais or [] if l and l.strip()]
    if locais:
        filtros["location"] = {"include": locais}
    paginacao = {"size": max(1, min(int(quantidade), MAXIMO_POR_BUSCA))}
    if pagina:
        paginacao["token"] = pagina
    resposta = treg_client.chamar(ICYPEAS_ENDPOINT, {"query": filtros, "pagination": paginacao})
    leads = resposta.dados.get("leads") or []
    perfis = [p for p in (_perfil_icypeas(l) for l in leads) if p]
    proxima = (resposta.dados.get("pagination") or {}).get("token") if leads else None
    total = resposta.dados.get("total")
    return ResultadoBusca(perfis=perfis, custo_micro=resposta.custo_micro,
                          call_ids=[resposta.call_id] if resposta.call_id else [],
                          total_estimado=total if isinstance(total, int) else None,
                          proxima_pagina=proxima)


def mesclar_perfis(*listas: list[dict]) -> list[dict]:
    """Junta resultados de provedores, sem repetir a mesma pessoa (mesmo
    LinkedIn). A primeira ocorrência vence — passe a fonte mais rica antes."""
    vistos, mesclados = set(), []
    for lista in listas:
        for perfil in lista:
            chave = normalizar_linkedin(perfil.get("linkedin_url")) or (perfil["fonte"], perfil.get("id_externo"))
            if chave in vistos:
                continue
            vistos.add(chave)
            mesclados.append(perfil)
    return mesclados
