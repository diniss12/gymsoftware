"""Motor de consultas do assistente (estilo "query builder").

O modelo NAO escreve codigo nem consultas a base de dados: traduz a pergunta
para uma consulta estruturada (entidade, filtros, agrupamento, metricas,
ordenacao) e este modulo executa-a sobre linhas ja preparadas pelo chat.py.
Assim, contar, somar, fazer medias e ordenar e sempre exato (os modelos
enganam-se a contar) e so ha acesso aos campos listados no CATALOGO (nada de
NIF, data de nascimento ou morada).

Funcoes puras: recebem listas de dicionarios e a data de hoje.
"""

import re
import unicodedata
from datetime import date

from validacao import ErroApi

MAX_LINHAS = 50

# tipo de cada campo: texto | numero | data (AAAA-MM-DD) | mes (AAAA-MM) | bool | enum
CATALOGO = {
    "socios": {
        "descricao": "Um registo por sócio (cliente). Por omissão só ATIVOS; para incluir inativos filtra o campo estado. "
                     "meses_por_pagar lista os meses ainda não pagos (em atraso ou ainda no prazo), ex.: '2026-11, 2026-12'.",
        "campos": {
            "socio_id": "texto", "nome": "texto", "estado": ("enum", ["ATIVO", "INATIVO"]), "sexo": ("enum", ["M", "F"]),
            "plano": "texto", "vezes_por_semana": "numero", "preco_mensal_eur": "numero", "localidade": "texto",
            "idade": "numero", "faixa_etaria": ("enum", ["< 18", "18–24", "25–34", "35–44", "45–54", "55–64", "65+"]),
            "socio_desde": "data", "data_saida": "data", "total_pago_eur": "numero", "n_pagamentos": "numero",
            "ultimo_pagamento": "data", "meses_em_atraso": "numero", "valor_em_atraso_eur": "numero",
            "meses_por_pagar": "texto", "n_meses_por_pagar": "numero", "valor_por_pagar_eur": "numero",
            "mes_aniversario": "numero", "dia_aniversario": "numero",
        },
    },
    "pagamentos": {
        "descricao": "Um registo por pagamento de mensalidade (dinheiro recebido), com os dados do sócio que pagou.",
        "campos": {
            "valor_eur": "numero", "metodo": ("enum", ["MBWAY", "DINHEIRO"]), "mes": "mes", "data_pagamento": "data",
            "socio_id": "texto", "socio_nome": "texto", "socio_estado": ("enum", ["ATIVO", "INATIVO"]), "socio_sexo": ("enum", ["M", "F"]),
            "socio_localidade": "texto", "socio_plano": "texto", "socio_idade": "numero",
        },
    },
    "historico_planos": {
        "descricao": "Um registo por período em que um sócio esteve num plano (mudanças de plano, entradas e saídas).",
        "campos": {
            "socio_nome": "texto", "plano": "texto", "preco_eur": "numero", "vezes_por_semana": "numero",
            "data_inicio": "data", "data_fim": "data", "em_vigor": "bool", "duracao_dias": "numero",
        },
    },
    "planos": {
        "descricao": "Um registo por plano do ginásio.",
        "campos": {
            "nome": "texto", "preco_mensal_eur": "numero", "vezes_por_semana": "numero", "disponivel": "bool",
            "socios_ativos": "numero",
        },
    },
}

OPS = ("eq", "ne", "gt", "gte", "lt", "lte", "contem", "comeca_por", "em", "entre", "existe", "nao_existe")
METRICAS = ("count", "count_distinct", "sum", "avg", "min", "max")
SINONIMOS = {  # valores que os modelos (e as pessoas) escrevem de outra forma
    "m": "M", "masculino": "M", "homem": "M", "homens": "M", "f": "F", "feminino": "F", "mulher": "F", "mulheres": "F",
    "mbway": "MBWAY", "mb way": "MBWAY", "dinheiro": "DINHEIRO", "numerario": "DINHEIRO",
    "ativo": "ATIVO", "ativos": "ATIVO", "inativo": "INATIVO", "inativos": "INATIVO",
}
MESES_PT = {m: i for i, m in enumerate(
    ["janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"], 1)}


def norm(t) -> str:
    """Minusculas, sem acentos, × = x: 'Mensal 3× Semana' ~ 'mensal 3x semana'."""
    s = unicodedata.normalize("NFKD", str(t))
    return "".join(c for c in s if not unicodedata.combining(c)).lower().replace("×", "x").strip()


def _erro(msg: str):
    raise ErroApi(400, msg)


def _tipo(entidade: str, campo: str):
    campos = CATALOGO[entidade]["campos"]
    if campo not in campos:
        _erro(f"Campo '{campo}' não existe em {entidade}. Campos válidos: {', '.join(campos)}.")
    t = campos[campo]
    return (t[0], t[1]) if isinstance(t, tuple) else (t, None)


# ---------------------------------------------------------------- datas
def _mes_rel(y: int, m: int) -> tuple[int, int]:
    while m < 1:
        y, m = y - 1, m + 12
    return y, m


def intervalo(valor, hoje: date) -> tuple[str, str]:
    """Texto de data -> (inicio, fim) em AAAA-MM-DD, inclusive.
    Aceita '2026-09-15', '2026-09', '2026', 'setembro', 'setembro de 2026',
    'hoje', 'este mes', 'mes passado', 'este ano', 'ano passado'.
    Mes sem ano = o mais recente ate hoje."""
    v = norm(valor)
    if v == "hoje":
        return hoje.isoformat(), hoje.isoformat()
    if v in ("este mes", "mes atual", "este_mes"):
        v = f"{hoje.year}-{hoje.month:02d}"
    elif v in ("mes passado", "mes anterior", "ultimo mes"):
        y, m = _mes_rel(hoje.year, hoje.month - 1)
        v = f"{y}-{m:02d}"
    elif v in ("este ano", "ano atual"):
        v = str(hoje.year)
    elif v in ("ano passado", "ano anterior"):
        v = str(hoje.year - 1)
    nome = re.fullmatch(r"([a-z]+)(?:\s+(?:de\s+)?(\d{4}))?", v)
    if nome and nome.group(1) in MESES_PT:
        m = MESES_PT[nome.group(1)]
        y = int(nome.group(2)) if nome.group(2) else (hoje.year if m <= hoje.month else hoje.year - 1)
        v = f"{y}-{m:02d}"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        return v, v
    if re.fullmatch(r"\d{4}-\d{2}", v):
        return f"{v}-01", f"{v}-31"  # comparacao de texto ISO: -31 apanha o mes inteiro
    if re.fullmatch(r"\d{4}", v):
        return f"{v}-01-01", f"{v}-12-31"
    _erro(f"Data '{valor}' não reconhecida. Usa AAAA-MM-DD, AAAA-MM, AAAA ou nomes como 'setembro', 'este mês', 'este ano'.")


# ---------------------------------------------------------------- filtros
def _lista(valor) -> list:
    if isinstance(valor, list):
        return valor
    return [x.strip() for x in str(valor).split(",") if x.strip()]


def _par(valor) -> tuple:
    partes = valor if isinstance(valor, list) else re.split(r"\s*(?:,|\.\.|\be\b|\ba\b)\s*", str(valor).strip())
    partes = [p for p in partes if str(p).strip() != ""]
    if len(partes) != 2:
        _erro("'entre' precisa de dois valores, ex.: \"18,30\" ou \"2026-01,2026-06\".")
    return partes[0], partes[1]


def _numero(valor) -> float:
    try:
        return float(str(valor).replace(",", ".")) if not isinstance(valor, (int, float)) else float(valor)
    except ValueError:
        _erro(f"'{valor}' não é um número.")


def _bool(valor) -> bool:
    if isinstance(valor, bool):
        return valor
    v = norm(valor)
    if v in ("true", "sim", "1", "verdadeiro"):
        return True
    if v in ("false", "nao", "0", "falso"):
        return False
    _erro(f"'{valor}' não é verdadeiro/falso.")


def _enum(valor, valores: list) -> str:
    v = SINONIMOS.get(norm(valor), str(valor).strip())
    for opcao in valores:
        if norm(opcao) == norm(v):
            return opcao
    _erro(f"Valor '{valor}' inválido. Valores possíveis: {', '.join(valores)}.")


def _condicao(entidade: str, f: dict, hoje: date):
    """Devolve uma funcao linha -> bool para um filtro {campo, op, valor}."""
    if not isinstance(f, dict):
        _erro("Cada filtro tem de ser um objeto {campo, op, valor}.")
    campo, op, valor = f.get("campo"), f.get("op", "eq"), f.get("valor")
    tipo, valores = _tipo(entidade, campo)
    if op not in OPS:
        _erro(f"Operador '{op}' inválido. Operadores: {', '.join(OPS)}.")
    if op == "existe":
        return lambda r: r.get(campo) not in (None, "")
    if op == "nao_existe":
        return lambda r: r.get(campo) in (None, "")
    if valor is None or valor == "":
        _erro(f"O filtro sobre '{campo}' precisa de um valor.")

    if tipo in ("data", "mes"):
        corta = 7 if tipo == "mes" else 10
        if op == "entre":
            a, b = _par(valor)
            ini, fim = intervalo(a, hoje)[0][:corta], intervalo(b, hoje)[1][:corta]
        elif op == "em":
            ints = [intervalo(x, hoje) for x in _lista(valor)]
            return lambda r: r.get(campo) is not None and any(i[:corta] <= r[campo][:corta] <= fi[:corta] for i, fi in ints)
        else:
            ini, fim = (x[:corta] for x in intervalo(valor, hoje))
        teste = {
            "eq": lambda x: ini <= x <= fim, "entre": lambda x: ini <= x <= fim, "ne": lambda x: not ini <= x <= fim,
            "gt": lambda x: x > fim, "gte": lambda x: x >= ini, "lt": lambda x: x < ini, "lte": lambda x: x <= fim,
        }.get(op)
        if not teste:
            _erro(f"Operador '{op}' não se aplica a datas.")
        return lambda r: r.get(campo) is not None and teste(r[campo][:corta])

    if tipo == "numero":
        if op == "entre":
            a, b = (_numero(x) for x in _par(valor))
            return lambda r: r.get(campo) is not None and a <= r[campo] <= b
        if op == "em":
            nums = {_numero(x) for x in _lista(valor)}
            return lambda r: r.get(campo) in nums
        n = _numero(valor)
        teste = {"eq": lambda x: x == n, "ne": lambda x: x != n, "gt": lambda x: x > n, "gte": lambda x: x >= n,
                 "lt": lambda x: x < n, "lte": lambda x: x <= n}.get(op)
        if not teste:
            _erro(f"Operador '{op}' não se aplica a números.")
        return lambda r: r.get(campo) is not None and teste(r[campo])

    if tipo == "bool":
        b = _bool(valor)
        if op not in ("eq", "ne"):
            _erro("Campos verdadeiro/falso só aceitam eq ou ne.")
        return lambda r: (bool(r.get(campo)) == b) == (op == "eq")

    # texto / enum: comparacao sem maiusculas nem acentos
    conv = (lambda x: norm(_enum(x, valores))) if tipo == "enum" else norm
    if op == "em":
        alvos = {conv(x) for x in _lista(valor)}
        return lambda r: norm(r.get(campo) or "") in alvos
    alvo = conv(valor)
    teste = {"eq": lambda x: x == alvo, "ne": lambda x: x != alvo, "contem": lambda x: alvo in x,
             "comeca_por": lambda x: x.startswith(alvo)}.get(op)
    if not teste:
        _erro(f"Operador '{op}' não se aplica a texto; usa eq, ne, contem, comeca_por ou em.")
    return lambda r: teste(norm(r.get(campo) or ""))


# ---------------------------------------------------------------- metricas
def _metrica(entidade: str, m: dict) -> tuple[str, callable]:
    if isinstance(m, str):
        m = {"op": m}
    op, campo = m.get("op"), m.get("campo")
    if op not in METRICAS:
        _erro(f"Métrica '{op}' inválida. Métricas: {', '.join(METRICAS)}.")
    if op == "count":
        return "count", len
    if not campo:
        _erro(f"A métrica {op} precisa de um campo.")
    tipo, _ = _tipo(entidade, campo)
    if op in ("sum", "avg") and tipo != "numero":
        _erro(f"{op} só se aplica a campos numéricos; '{campo}' é {tipo}.")
    nome = f"{op}_{campo}"

    def calc(linhas):
        vals = [r[campo] for r in linhas if r.get(campo) not in (None, "")]
        if op == "count_distinct":
            return len({norm(x) if isinstance(x, str) else x for x in vals})
        if not vals:
            return None
        if op == "sum":
            return round(sum(vals), 2)
        if op == "avg":
            return round(sum(vals) / len(vals), 2)
        return min(vals) if op == "min" else max(vals)

    return nome, calc


# ---------------------------------------------------------------- execucao
def _juntar_iguais(filtros: list) -> list:
    """Varios "eq" sobre o mesmo campo viram um "em" (OU). Os filtros combinam-se
    com E, e "sexo = M E sexo = F" nunca e verdade: os modelos mandam isto para
    "quantos homens e quantas mulheres" e recebiam 0."""
    iguais: dict[str, list] = {}
    for f in filtros:
        if isinstance(f, dict) and f.get("op", "eq") == "eq" and f.get("valor") not in (None, ""):
            iguais.setdefault(f.get("campo"), []).append(f)
    repetidos = {c for c, fs in iguais.items() if len(fs) > 1}
    if not repetidos:
        return filtros
    out = [f for f in filtros if not (isinstance(f, dict) and f.get("campo") in repetidos and f.get("op", "eq") == "eq")]
    for c in repetidos:
        out.append({"campo": c, "op": "em", "valor": [f["valor"] for f in iguais[c]]})
    return out


def executar(entidade: str, linhas: list[dict], hoje: date, filtros=None, agrupar_por=None, metricas=None,
             campos=None, ordenar_por=None, ordem="desc", limite=20) -> dict:
    if entidade not in CATALOGO:
        _erro(f"Entidade '{entidade}' não existe. Entidades: {', '.join(CATALOGO)}.")
    filtros = filtros or []
    if isinstance(filtros, dict):
        filtros = [filtros]
    filtros = _juntar_iguais(filtros)
    if entidade == "socios" and not any(isinstance(f, dict) and f.get("campo") == "estado" for f in filtros):
        filtros = [{"campo": "estado", "op": "eq", "valor": "ATIVO"}, *filtros]  # como as Estatisticas
    condicoes = [_condicao(entidade, f, hoje) for f in filtros]
    sel = [r for r in linhas if all(c(r) for c in condicoes)]
    try:
        limite = max(1, min(MAX_LINHAS, int(limite or 20)))
    except (TypeError, ValueError):
        limite = 20
    desc = (ordem or "desc") != "asc"
    agrupar_por = [agrupar_por] if isinstance(agrupar_por, str) else (agrupar_por or [])
    for g in agrupar_por:
        _tipo(entidade, g)
    mets = [_metrica(entidade, m) for m in (metricas or [])]
    base = {"entidade": entidade, "filtros_aplicados": filtros, "total_registos": len(sel)}

    def chave_ord(nome):
        return lambda r: (r.get(nome) is None, norm(r[nome]) if isinstance(r.get(nome), str) else (r.get(nome) or 0))

    if agrupar_por:
        if not mets:
            mets = [_metrica(entidade, {"op": "count"})]
        grupos: dict[tuple, dict] = {}
        for r in sel:
            k = tuple(norm(r.get(g)) if isinstance(r.get(g), str) else r.get(g) for g in agrupar_por)
            grupos.setdefault(k, {"rotulo": {g: r.get(g) for g in agrupar_por}, "linhas": []})["linhas"].append(r)
        out = [{**g["rotulo"], **{n: f(g["linhas"]) for n, f in mets}} for g in grupos.values()]
        ordem_por = ordenar_por if ordenar_por in (out[0] if out else {}) else mets[0][0]
        out.sort(key=chave_ord(ordem_por), reverse=desc)
        if desc:  # None no fim tambem em ordem decrescente
            out.sort(key=lambda r: r.get(ordem_por) is None)
        return {**base, "agrupado_por": agrupar_por, "grupos": out[:limite], "truncado": len(out) > limite}

    if mets:
        return {**base, "resultado": {n: f(sel) for n, f in mets}}

    if ordenar_por:
        _tipo(entidade, ordenar_por)
        sel = sorted(sel, key=chave_ord(ordenar_por), reverse=desc)
        if desc:
            sel.sort(key=lambda r: r.get(ordenar_por) is None)
    if campos:
        for c in campos:
            _tipo(entidade, c)
        sel = [{c: r.get(c) for c in campos} for r in sel]
    else:
        sel = [{c: r.get(c) for c in CATALOGO[entidade]["campos"]} for r in sel]
    return {**base, "linhas": sel[:limite], "truncado": len(sel) > limite}


def descricao_catalogo() -> str:
    """Texto compacto com entidades e campos, para a descricao da ferramenta."""
    partes = []
    for ent, info in CATALOGO.items():
        cs = []
        for c, t in info["campos"].items():
            cs.append(f"{c} ({'|'.join(t[1])})" if isinstance(t, tuple) else f"{c} ({t})")
        partes.append(f"- {ent}: {info['descricao']} Campos: {', '.join(cs)}.")
    return "\n".join(partes)
