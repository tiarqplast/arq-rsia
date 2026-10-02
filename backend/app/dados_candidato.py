"""Normalização dos dados pessoais do candidato antes de gravar.

Os formulários usam listas fechadas (gênero, estado civil, PCD, filhos) e
data DD/MM/AAAA, mas a API aceitava qualquer texto. Assim, uma carga em lote
gravou valores como "|Masculino" e "|22/05/1969". Aqui cada valor é limpo
(pontas como "|", "•", ":"), convertido para a opção canônica do formulário
(aceitando variações comuns, como "masculino" ou "Divorciado (a)") e validado.
Usado pelo cadastro público, pela importação de currículo, pela edição no
Banco de Talentos e pelo script de correção
scripts/normalizar_dados_candidatos.py.
"""
import re
import unicodedata
from datetime import date

OPCOES = {
    "genero": ["Não Identificado", "Feminino", "Masculino", "Prefiro não informar"],
    "estado_civil": ["Solteiro(a)", "Casado(a)", "União estável", "Divorciado(a)", "Viúvo(a)", "Prefiro não informar"],
    "pcd": ["Sim", "Não"],
    "possui_filhos": ["Não", "1", "Mais de 1", "Mais de 5"],
}
ROTULOS = {
    "genero": "gênero",
    "estado_civil": "estado civil",
    "pcd": "PCD",
    "possui_filhos": "filhos",
    "nascimento": "data de nascimento",
}

# Variações aceitas, já na forma de _chave() (minúsculas, sem acento/espaço).
_SINONIMOS = {
    "genero": {
        "m": "Masculino", "masc": "Masculino", "homem": "Masculino",
        "f": "Feminino", "fem": "Feminino", "mulher": "Feminino",
        "naoinformado": "Prefiro não informar", "naoinformar": "Prefiro não informar",
    },
    "estado_civil": {
        "solteiro": "Solteiro(a)", "solteira": "Solteiro(a)",
        "casado": "Casado(a)", "casada": "Casado(a)",
        "divorciado": "Divorciado(a)", "divorciada": "Divorciado(a)",
        "viuvo": "Viúvo(a)", "viuva": "Viúvo(a)",
        "uniaoestavel": "União estável",
    },
    "pcd": {"s": "Sim", "n": "Não", "nao": "Não"},
    "possui_filhos": {
        "semfilhos": "Não", "nenhum": "Não", "0": "Não", "nao": "Não",
        "umfilho": "1", "1filho": "1", "umfilha": "1", "1filha": "1",
        "2": "Mais de 1", "3": "Mais de 1", "4": "Mais de 1", "5": "Mais de 1",
        "maisde5": "Mais de 5",
    },
}

# Lixo nas pontas: separadores de tabela/lista e pontuação solta.
_PONTAS = " \t\r\n|•·-–—:;,"
IDADE_MINIMA = 14  # jovem aprendiz
ANO_MINIMO = 1900


class DadoInvalido(ValueError):
    pass


def limpar_texto(valor):
    if valor is None:
        return None
    texto = re.sub(r"\s+", " ", str(valor)).strip(_PONTAS)
    return texto or None


def _chave(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]", "", sem_acento.lower())


def normalizar_opcao(campo: str, valor):
    texto = limpar_texto(valor)
    if texto is None:
        return None
    chave = _chave(texto)
    for opcao in OPCOES[campo]:
        if _chave(opcao) == chave:
            return opcao
    if chave in _SINONIMOS.get(campo, {}):
        return _SINONIMOS[campo][chave]
    raise DadoInvalido(
        f'Valor inválido para {ROTULOS[campo]}: "{texto}". Use: {", ".join(OPCOES[campo])}.'
    )


def normalizar_nascimento(valor, hoje: date | None = None):
    texto = limpar_texto(valor)
    if texto is None:
        return None
    hoje = hoje or date.today()
    if m := re.fullmatch(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})", texto):
        dia, mes, ano = (int(p) for p in m.groups())
    elif m := re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", texto):
        ano, mes, dia = (int(p) for p in m.groups())
    else:
        raise DadoInvalido(f'Data de nascimento inválida: "{texto}". Use o formato DD/MM/AAAA.')
    try:
        data = date(ano, mes, dia)
    except ValueError:
        raise DadoInvalido(f'Data de nascimento inválida: "{texto}".') from None
    limite = date(hoje.year - IDADE_MINIMA, hoje.month, min(hoje.day, 28))
    if data.year < ANO_MINIMO or data > limite:
        raise DadoInvalido(f'Data de nascimento fora do intervalo esperado: "{texto}".')
    return data.strftime("%d/%m/%Y")


def normalizar_cpf(valor, estrito: bool = True):
    """CPF só com os 11 dígitos — o formato gravado no banco, para que
    "000.000.000-00" e "00000000000" sejam reconhecidos como a mesma pessoa.
    Vazio vira None. Fora de 11 dígitos: DadoInvalido quando `estrito` (dado
    digitado por uma pessoa); None quando não (dado extraído pela IAAP, que
    pode vir cortado — melhor sem CPF do que com um CPF errado)."""
    digitos = re.sub(r"\D", "", str(valor or ""))
    if not digitos:
        return None
    if len(digitos) != 11:
        if estrito:
            raise DadoInvalido("CPF inválido: informe os 11 dígitos.")
        return None
    return digitos


def normalizar_dados_pessoais(dados: dict) -> dict:
    """Devolve uma cópia de `dados` com os campos conhecidos normalizados.
    Levanta DadoInvalido com mensagem pronta para o usuário."""
    resultado = dict(dados)
    for campo in OPCOES:
        if campo in resultado:
            resultado[campo] = normalizar_opcao(campo, resultado[campo])
    if "nascimento" in resultado:
        resultado["nascimento"] = normalizar_nascimento(resultado["nascimento"])
    return resultado
