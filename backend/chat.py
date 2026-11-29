"""Assistente de chat do gymsoftware: uma Lambda propria (POST /chat).

Corre com um role SO DE LEITURA na tabela (mais um contador diario): o modelo
nunca grava nada. Para registar um pagamento, a ferramenta `propor_pagamento`
devolve uma PROPOSTA; o frontend mostra-a num cartao e so ao carregar em
"Confirmar" chama a API normal (POST /socios/{id}/pagamentos), com o token do
dono e as validacoes de sempre.

Modelo via Bedrock Converse API (igual para qualquer modelo: trocar de modelo
e mudar o parametro ChatModelId no template). Os numeros vem SEMPRE das
ferramentas (regras.py / repo.py), ja em euros: o modelo nao faz contas.

Dados pessoais: as ferramentas nao devolvem NIF, data de nascimento nem
morada. O perfil de inferencia "eu." mantem o processamento na UE.
"""

import json
import os
import re
from datetime import date
from functools import cache

import boto3
from aws_lambda_powertools import Logger
from aws_lambda_powertools.event_handler import APIGatewayHttpResolver, Response
from aws_lambda_powertools.logging import correlation_paths
from aws_lambda_powertools.utilities.typing import LambdaContext
from botocore.exceptions import ClientError

import consulta
import regras
import repo
import validacao as v
from validacao import ErroApi, normalizar

logger = Logger()
app = APIGatewayHttpResolver()

MODELO = os.environ.get("MODEL_ID", "eu.amazon.nova-pro-v1:0")
LIMITE_DIA = int(os.environ.get("CHAT_LIMITE_DIA", "300"))  # travao de custos
MAX_VOLTAS = 5  # chamadas ao modelo por pergunta (cada ferramenta usada = +1)
MAX_MENSAGENS = 20  # historico enviado ao modelo
MAX_TEXTO = 2000  # caracteres por mensagem
MAX_LISTA = 30  # linhas por resultado de ferramenta: o modelo nunca recebe os 300 socios

DIAS = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"]
METODOS_TXT = {"MBWAY": "MB WAY", "DINHEIRO": "dinheiro"}


@cache
def bedrock():
    return boto3.client("bedrock-runtime")


@app.exception_handler(ErroApi)
def _erro_api(e: ErroApi):
    return Response(
        status_code=e.status,
        content_type="application/json",
        body=json.dumps({"message": e.mensagem}, ensure_ascii=False),
    )


def eur(centimos) -> float:
    """Centimos -> euros, arredondado aqui (e nao pelo modelo)."""
    return round(int(centimos) / 100, 2)


# ================================================================ ferramentas
def _planos_por_id() -> dict:
    return {p["id"]: p for p in repo.listar_planos()}


def _carregar_socio(socio_id) -> tuple[dict, list[dict], list[dict]]:
    if not isinstance(socio_id, str) or not socio_id:
        raise ErroApi(400, "Falta o socio_id (usa procurar_socio primeiro).")
    r = repo.obter_socio_completo(socio_id)
    if not r:
        raise ErroApi(404, "Sócio não encontrado. Usa procurar_socio para obter o id certo.")
    return r


def procurar_socio(nome: str = "", **_) -> dict:
    termo = normalizar((nome or "").strip())
    if len(termo) < 2:
        raise ErroApi(400, "Indica pelo menos 2 letras do nome.")
    planos = _planos_por_id()
    encontrados = [s for s in repo.listar_socios() if termo in normalizar(s["nome"])]
    return {
        "total": len(encontrados),
        "socios": [
            {
                "socio_id": s["id"],
                "nome": s["nome"],
                "estado": s["estado"],
                "plano": planos.get(s.get("planoId"), {}).get("nome"),
                "socio_desde": s["dataEntrada"],
                "idade": _idade(s["dataNascimento"], v.hoje()),  # para confirmar o que o utilizador diz
            }
            for s in encontrados[:10]
        ],
        "truncado": len(encontrados) > 10,
    }


def ficha_socio(socio_id: str = "", **_) -> dict:
    socio, periodos, pagamentos = _carregar_socio(socio_id)
    sit = regras.situacao(periodos, pagamentos, v.hoje().isoformat())
    atual = next((p for p in periodos if p["id"] == socio.get("periodoAtual")), None)

    def mes_eur(d):
        return {"mes": d["mes"], "valor_eur": eur(d["valor"]), "prazo": d["prazo"]}

    return {
        "socio_id": socio["id"],
        "nome": socio["nome"],
        "estado": socio["estado"],
        "idade": _idade(socio["dataNascimento"], v.hoje()),
        "socio_desde": socio["dataEntrada"],
        "data_saida": socio.get("dataSaida"),
        "plano_atual": atual
        and {"nome": atual["planoNome"], "preco_mensal_eur": eur(atual["precoMensal"]), "desde": atual["dataInicio"]},
        "historico_planos": [
            {"plano": p["planoNome"], "preco_eur": eur(p["precoMensal"]), "inicio": p["dataInicio"], "fim": p.get("dataFim")}
            for p in periodos
        ],
        "ultimos_pagamentos": [
            {"mes": p["mes"], "valor_eur": eur(p["valor"]), "metodo": p["metodo"], "pago_em": p["dataPagamento"]}
            for p in pagamentos[-12:]
        ],
        "meses_em_atraso": [mes_eur(d) for d in sit["emAtraso"]],
        "meses_por_pagar_no_prazo": [mes_eur(d) for d in sit["dentroDoPrazo"]],
    }


def pagamentos_em_atraso(**_) -> dict:
    r = regras.resumo_pagamentos(
        repo.listar_socios(), repo.listar_periodos(), repo.listar_pagamentos("0000-00"), v.hoje().isoformat()
    )
    return {
        "regra": f"A mensalidade de cada mês pode ser paga até ao dia {r['diaLimite']} do mês seguinte; depois fica em atraso.",
        "total_socios_em_atraso": len(r["atrasos"]),
        "total_em_atraso_eur": eur(r["totalAtraso"]),
        "socios": [
            {
                "socio_id": a["socioId"],
                "nome": a["nome"],
                "estado": a["estado"],
                "meses": [{"mes": d["mes"], "valor_eur": eur(d["valor"])} for d in a["meses"]],
                "total_eur": eur(a["total"]),
            }
            for a in r["atrasos"][:MAX_LISTA]
        ],
        "truncado": len(r["atrasos"]) > MAX_LISTA,
        "recebido_este_mes_eur": eur(r["recebidoMes"]),
        "pagamentos_este_mes": r["nRecebidoMes"],
        "mes_anterior": r["mesAnterior"],
        "mes_anterior_por_pagar_ainda_no_prazo": {
            "socios": r["dentroDoPrazo"],
            "valor_eur": eur(r["valorDentroDoPrazo"]),
            "prazo": r["prazoMesAnterior"],
        },
    }


def _comparar(serie: dict, inicio: str, fim: str) -> dict:
    """Diferenca e variacao entre dois meses, calculadas aqui (o modelo nao faz contas)."""
    a, b = serie.get(inicio), serie.get(fim)
    if a is None or b is None:
        return {"erro": "mês fora dos últimos 12 meses"}
    return {
        "inicio_eur": eur(a),
        "fim_eur": eur(b),
        "diferenca_eur": eur(b - a),
        "variacao_percentual": round((b - a) / a * 100, 1) if a else None,
    }


def receita(mes_inicio: str = "", mes_fim: str = "", **_) -> dict:
    hoje = v.hoje().isoformat()
    pagamentos = repo.listar_pagamentos("0000-00")
    metodos = regras.recebido_por_metodo(pagamentos, hoje)
    recebido = regras.recebido_por_mes(pagamentos, hoje)
    prevista = regras.receita_prevista_por_mes(repo.listar_periodos(), hoje)
    comparacao = None
    if mes_inicio or mes_fim:
        inicio = v.mes({"mes_inicio": mes_inicio}, "mes_inicio")
        fim = v.mes({"mes_fim": mes_fim or hoje[:7]}, "mes_fim")
        comparacao = {
            "de": inicio,
            "ate": fim,
            "prevista": _comparar({l["mes"]: l["receita"] for l in prevista}, inicio, fim),
            "recebida": _comparar({l["mes"]: l["valor"] for l in recebido}, inicio, fim),
        }
    return {
        "comparacao": comparacao,
        "nota": "prevista = soma dos planos em vigor em cada mês (é a 'Receita por mês' do ecrã Estatísticas); "
        "recebida = dinheiro que entrou em cada mês (pagamentos, pela data de pagamento).",
        "prevista_por_mes": [
            {"mes": l["mes"], "valor_eur": eur(l["receita"]), "socios": l["socios"]} for l in prevista
        ],
        "recebida_por_mes": [
            {"mes": l["mes"], "valor_eur": eur(l["valor"]), "pagamentos": l["n"]} for l in recebido
        ],
        "recebido_ultimos_12_meses_por_metodo": {
            "desde": metodos["desde"],
            "metodos": [{"metodo": m["metodo"], "valor_eur": eur(m["valor"]), "pagamentos": m["n"]} for m in metodos["metodos"]],
        },
    }


def _idade(nascimento: str, hoje: date) -> int:
    """Anos completos (mesma regra que util.js/idade no frontend)."""
    y, m, d = int(nascimento[:4]), int(nascimento[5:7]), int(nascimento[8:10])
    return hoje.year - y - ((hoje.month, hoje.day) < (m, d))


FAIXAS = [(18, "< 18"), (25, "18–24"), (35, "25–34"), (45, "35–44"), (55, "45–54"), (65, "55–64"), (999, "65+")]


def _faixa(idade: int) -> str:
    return next(nome for limite, nome in FAIXAS if idade < limite)


def _vistas() -> dict[str, list[dict]]:
    """Linhas de cada entidade do motor de consultas (consulta.py), so com
    campos nao sensiveis e valores ja em euros. 4 Queries ao DynamoDB."""
    hoje = v.hoje()
    hoje_s = hoje.isoformat()
    planos = repo.listar_planos()
    plano_de = {p["id"]: p for p in planos}
    periodos_de, pagamentos_de = {}, {}
    for p in repo.listar_periodos():
        periodos_de.setdefault(p["socioId"], []).append(p)
    pagamentos = repo.listar_pagamentos("0000-00")
    for p in pagamentos:
        pagamentos_de.setdefault(p["socioId"], []).append(p)

    socios, info = [], {}
    for s in repo.listar_socios():
        pers, pags = periodos_de.get(s["id"], []), pagamentos_de.get(s["id"], [])
        ultimo = max(pers, key=lambda p: p["dataInicio"]) if pers else {}
        sit = regras.situacao(pers, pags, hoje_s)
        idade = _idade(s["dataNascimento"], hoje)
        r = {
            "socio_id": s["id"],
            "nome": s["nome"],
            "estado": s["estado"],
            "sexo": s.get("sexo"),
            "plano": plano_de.get(s.get("planoId"), {}).get("nome") or ultimo.get("planoNome"),
            "vezes_por_semana": ultimo.get("vezesPorSemana"),
            "preco_mensal_eur": eur(ultimo["precoMensal"]) if ultimo else None,
            "localidade": (s.get("localidade") or "").strip() or "Sem localidade",
            "idade": idade,
            "faixa_etaria": _faixa(idade),
            "socio_desde": s["dataEntrada"],
            "data_saida": s.get("dataSaida"),
            "total_pago_eur": eur(sum(p["valor"] for p in pags)),
            "n_pagamentos": len(pags),
            "ultimo_pagamento": max((p["dataPagamento"] for p in pags), default=None),
            "meses_em_atraso": len(sit["emAtraso"]),
            "valor_em_atraso_eur": eur(sum(d["valor"] for d in sit["emAtraso"])),
            "meses_por_pagar": ", ".join(d["mes"] for d in sit["emAtraso"] + sit["dentroDoPrazo"]),
            "n_meses_por_pagar": len(sit["emAtraso"]) + len(sit["dentroDoPrazo"]),
            "valor_por_pagar_eur": eur(sum(d["valor"] for d in sit["emAtraso"] + sit["dentroDoPrazo"])),
            "mes_aniversario": int(s["dataNascimento"][5:7]),
            "dia_aniversario": int(s["dataNascimento"][8:10]),
        }
        socios.append(r)
        info[s["id"]] = r

    def do_socio(sid, campo):
        return info.get(sid, {}).get(campo)

    return {
        "socios": socios,
        "pagamentos": [
            {
                "valor_eur": eur(p["valor"]), "metodo": p["metodo"], "mes": p["mes"], "data_pagamento": p["dataPagamento"],
                "socio_id": p["socioId"], "socio_nome": do_socio(p["socioId"], "nome"),
                "socio_estado": do_socio(p["socioId"], "estado"), "socio_sexo": do_socio(p["socioId"], "sexo"),
                "socio_localidade": do_socio(p["socioId"], "localidade"), "socio_plano": do_socio(p["socioId"], "plano"),
                "socio_idade": do_socio(p["socioId"], "idade"),
            }
            for p in pagamentos
        ],
        "historico_planos": [
            {
                "socio_nome": do_socio(sid, "nome"), "plano": p["planoNome"], "preco_eur": eur(p["precoMensal"]),
                "vezes_por_semana": p.get("vezesPorSemana"), "data_inicio": p["dataInicio"], "data_fim": p.get("dataFim"),
                "em_vigor": not p.get("dataFim"),
                "duracao_dias": (date.fromisoformat(p.get("dataFim") or hoje_s) - date.fromisoformat(p["dataInicio"])).days,
            }
            for sid, pers in periodos_de.items() for p in pers
        ],
        "planos": [
            {
                "nome": p["nome"], "preco_mensal_eur": eur(p["precoMensal"]), "vezes_por_semana": p.get("vezesPorSemana"),
                "disponivel": p["ativo"],
                "socios_ativos": sum(1 for r in socios if r["estado"] == "ATIVO" and r["plano"] == p["nome"]),
            }
            for p in planos
        ],
    }


def _json_se_texto(x):
    """Os modelos as vezes mandam listas/objetos como texto JSON."""
    if isinstance(x, str) and x.strip()[:1] in "[{":
        try:
            return json.loads(x)
        except json.JSONDecodeError:
            raise ErroApi(400, "Parâmetro com JSON inválido.") from None
    return x


def consultar(entidade: str = "", filtros=None, agrupar_por=None, metricas=None, campos=None,
              ordenar_por=None, ordem="desc", limite=20, **_) -> dict:
    if entidade not in consulta.CATALOGO:
        raise ErroApi(400, f"entidade tem de ser uma de: {', '.join(consulta.CATALOGO)}.")
    return consulta.executar(
        entidade, _vistas()[entidade], v.hoje(),
        filtros=_json_se_texto(filtros), agrupar_por=_json_se_texto(agrupar_por), metricas=_json_se_texto(metricas),
        campos=_json_se_texto(campos), ordenar_por=ordenar_por, ordem=ordem, limite=limite,
    )


DESCRICAO_CONSULTAR = f"""Consulta genérica aos dados do ginásio: filtra, conta, soma, faz médias, mínimos e máximos, agrupa, ordena e lista. Usa-a para quase todas as perguntas sobre sócios, pagamentos, planos e histórico. Todos os números vêm já calculados: usa-os tal como vêm.
Entidades e campos:
{consulta.descricao_catalogo()}
filtros: lista de {{campo, op, valor}}; op: {", ".join(consulta.OPS)}. Texto compara sem maiúsculas/acentos. "em" leva valores separados por vírgulas; "entre" leva dois valores ("18,30"). Datas aceitam AAAA-MM-DD, AAAA-MM, AAAA, "setembro", "este mês", "mês passado", "este ano".
metricas: lista de {{op, campo}}; op: {", ".join(consulta.METRICAS)} (count não precisa de campo). Sem agrupar_por devolve um total; com agrupar_por devolve uma linha por grupo. Sem métricas nem agrupamento lista registos (ordenar_por, limite, campos).
Exemplos:
- quantos sócios de Lousada: {{"entidade":"socios","filtros":[{{"campo":"localidade","op":"eq","valor":"Lousada"}}],"metricas":[{{"op":"count"}}]}}
- quem pagou mais: {{"entidade":"socios","ordenar_por":"total_pago_eur","limite":1,"campos":["nome","total_pago_eur"]}}
- mulheres no plano 3x: {{"entidade":"socios","filtros":[{{"campo":"sexo","op":"eq","valor":"F"}},{{"campo":"vezes_por_semana","op":"eq","valor":"3"}}],"metricas":[{{"op":"count"}}]}}
- nomes de quem entrou em setembro: {{"entidade":"socios","filtros":[{{"campo":"socio_desde","op":"eq","valor":"setembro"}}],"campos":["nome","socio_desde"],"limite":50}}
- recebido por método este ano: {{"entidade":"pagamentos","filtros":[{{"campo":"data_pagamento","op":"eq","valor":"este ano"}}],"agrupar_por":["metodo"],"metricas":[{{"op":"sum","campo":"valor_eur"}},{{"op":"count"}}]}}
- quem ainda não pagou novembro: {{"entidade":"socios","filtros":[{{"campo":"meses_por_pagar","op":"contem","valor":"2026-11"}}],"campos":["nome"],"limite":50}}
- total recebido desde sempre: {{"entidade":"pagamentos","metricas":[{{"op":"sum","campo":"valor_eur"}},{{"op":"count"}}]}}
- quantos homens e quantas mulheres: {{"entidade":"socios","agrupar_por":["sexo"],"metricas":[{{"op":"count"}}]}} (os filtros combinam-se com E; para comparar grupos usa agrupar_por, não dois filtros)
- idade média por sexo: {{"entidade":"socios","agrupar_por":["sexo"],"metricas":[{{"op":"avg","campo":"idade"}}]}}
- aniversariantes deste mês: {{"entidade":"socios","filtros":[{{"campo":"mes_aniversario","op":"eq","valor":"<mês atual>"}}],"ordenar_por":"dia_aniversario","ordem":"asc","campos":["nome","dia_aniversario","idade"]}}"""


def propor_pagamento(socio_id: str = "", mes: str = "", metodo: str = "", data_pagamento: str = "", valor_eur=None, notas: str = "", _propostas=None, **_) -> dict:
    """Valida tudo o que a API vai validar e devolve uma proposta; NAO grava."""
    socio, periodos, pagamentos = _carregar_socio(socio_id)
    mes = v.mes({"mes": mes}, "mes")
    if metodo not in v.METODOS:
        raise ErroApi(400, "metodo tem de ser MBWAY ou DINHEIRO; pergunta ao utilizador se não o disse.")
    data = v.nao_futura(v.data({"d": data_pagamento}, "d", padrao=v.hoje()), "data_pagamento").isoformat()
    if mes < socio["dataEntrada"][:7]:
        raise ErroApi(400, f"O sócio só entrou em {socio['dataEntrada']}: não pode pagar {mes}.")
    if mes > v.mes_seguinte(v.hoje().isoformat()[:7]):
        raise ErroApi(400, "Só se pode pagar adiantado até ao mês seguinte.")
    if any(p["mes"] == mes for p in pagamentos):
        raise ErroApi(409, f"{mes} já está pago por este sócio.")

    if valor_eur is None:
        plano = regras.plano_do_mes(periodos, mes)
        if not plano:
            raise ErroApi(400, f"O sócio não tinha plano em {mes}: pergunta ao utilizador o valor.")
        valor = plano["precoMensal"]
    else:
        try:
            valor = round(float(valor_eur) * 100)
        except (TypeError, ValueError):
            raise ErroApi(400, "valor_eur inválido.") from None
        if not 0 <= valor <= 100_000:
            raise ErroApi(400, "valor_eur fora do intervalo permitido.")

    proposta = {
        "tipo": "pagamento",
        "socioId": socio["id"],
        "nome": socio["nome"],
        "mes": mes,
        "valor": valor,  # centimos: o que o frontend envia a API
        "metodo": metodo,
        "dataPagamento": data,
        "notas": (notas or "")[:500],
    }
    if _propostas is not None:
        _propostas.append(proposta)
    return {
        "estado": "PROPOSTA_CRIADA_AGUARDA_CONFIRMACAO",
        "importante": "NADA foi registado. O utilizador tem de carregar em Confirmar no cartão que aparece no ecrã.",
        "resumo": f"{socio['nome']} · {mes} · {eur(valor):.2f} € · {METODOS_TXT[metodo]} · pago em {data}",
    }


def _S(props: dict, req=()) -> dict:
    """JSON Schema dos parametros de uma ferramenta ("required" so se houver)."""
    schema = {"type": "object", "properties": props}
    if req:
        schema["required"] = list(req)
    return schema

FERRAMENTAS = {
    "procurar_socio": (procurar_socio, "Procura sócios pelo nome (ou parte do nome, sem acentos). Devolve socio_id, nome, estado e plano. Usa sempre antes de ficha_socio ou propor_pagamento.",
                       _S({"nome": {"type": "string", "description": "Nome ou parte do nome"}}, ["nome"])),
    "consultar": (consultar, DESCRICAO_CONSULTAR, _S({
        "entidade": {"type": "string", "enum": list(consulta.CATALOGO)},
        "filtros": {"type": "array", "items": {"type": "object", "properties": {
            "campo": {"type": "string"},
            "op": {"type": "string", "enum": list(consulta.OPS)},
            "valor": {"type": "string", "description": "Valor a comparar (texto, número ou data)"},
        }, "required": ["campo", "op"]}},
        "agrupar_por": {"type": "array", "items": {"type": "string"}},
        "metricas": {"type": "array", "items": {"type": "object", "properties": {
            "op": {"type": "string", "enum": list(consulta.METRICAS)},
            "campo": {"type": "string"},
        }, "required": ["op"]}},
        "campos": {"type": "array", "items": {"type": "string"}, "description": "Campos a mostrar ao listar registos"},
        "ordenar_por": {"type": "string", "description": "Campo; com agrupamento também o nome de uma métrica (ex.: count, sum_valor_eur)"},
        "ordem": {"type": "string", "enum": ["desc", "asc"], "description": "Por omissão desc"},
        "limite": {"type": "integer", "description": "1 a 50, por omissão 20"},
    }, ["entidade"])),
    "ficha_socio": (ficha_socio, "Ficha de um sócio: plano atual, histórico de planos, últimos pagamentos e meses em atraso / por pagar.",
                    _S({"socio_id": {"type": "string"}}, ["socio_id"])),
    "pagamentos_em_atraso": (pagamentos_em_atraso, "Todos os sócios com mensalidades em atraso (com valores), quanto entrou este mês e o que do mês anterior ainda está no prazo.", _S({})),
    "receita": (receita, "Receita prevista (planos) e recebida (pagamentos) por mês nos últimos 12 meses, e recebida por método. "
                "Para comparar dois meses (crescimento, diferença), passa mes_inicio e mes_fim: a diferença e a percentagem vêm já calculadas em 'comparacao'.",
                _S({"mes_inicio": {"type": "string", "description": "AAAA-MM"}, "mes_fim": {"type": "string", "description": "AAAA-MM; omite para o mês atual"}})),
    "propor_pagamento": (propor_pagamento,
                         "Prepara o registo do pagamento de uma mensalidade para o utilizador CONFIRMAR no ecrã. Não grava nada. "
                         "O valor é calculado automaticamente pelo plano do mês; só indica valor_eur se o utilizador disser um valor diferente.",
                         _S({
                             "socio_id": {"type": "string"},
                             "mes": {"type": "string", "description": "Mês da mensalidade, AAAA-MM"},
                             "metodo": {"type": "string", "enum": list(v.METODOS)},
                             "data_pagamento": {"type": "string", "description": "AAAA-MM-DD; omite se foi hoje"},
                             "valor_eur": {"type": "number", "description": "Só se o utilizador indicar um valor diferente do plano"},
                             "notas": {"type": "string"},
                         }, ["socio_id", "mes", "metodo"])),
}

TOOL_CONFIG = {
    "tools": [
        {"toolSpec": {"name": nome, "description": desc, "inputSchema": {"json": schema}}}
        for nome, (_, desc, schema) in FERRAMENTAS.items()
    ]
}


def executar(nome: str, entrada: dict, propostas: list) -> tuple[dict, bool]:
    """Corre uma ferramenta; devolve (resultado, ok). Erros voltam ao modelo como texto."""
    if nome not in FERRAMENTAS:
        return {"erro": f"Ferramenta desconhecida: {nome}"}, False
    fn = FERRAMENTAS[nome][0]
    try:
        extra = {"_propostas": propostas} if nome == "propor_pagamento" else {}
        return fn(**(entrada or {}), **extra), True
    except ErroApi as e:
        return {"erro": e.mensagem}, False
    except TypeError:
        return {"erro": "Parâmetros inválidos para esta ferramenta."}, False


# ================================================================ modelo
def system_prompt(hoje: date) -> str:
    return f"""És o assistente da área de gestão do ginásio Ativo Fitness. Falas com o dono do ginásio.

Responde SEMPRE em português de Portugal, mesmo que os resultados das ferramentas, os erros ou o teu raciocínio estejam noutra língua.

Hoje é {DIAS[hoje.weekday()]}, {hoje.isoformat()}.

Regras:
- Para QUALQUER pergunta sobre sócios, pagamentos, planos, receita ou aniversários, usa primeiro uma ferramenta. Nunca respondas de memória nem por suposição.
- Responde só com base nos resultados das ferramentas. Nunca inventes nomes, números, valores ou datas. Se nenhuma ferramenta tiver a informação, responde "Não tenho acesso a essa informação." em vez de adivinhar.
- Nunca digas que há zero, nenhum ou "não tenho clientes" sem uma ferramenta o ter devolvido.
- Os valores já vêm em euros (campos *_eur): usa-os tal como vêm. Nunca faças contas (somas, diferenças, percentagens): se precisares de uma, usa os parâmetros da ferramenta que a calcula (ex.: receita com mes_inicio e mes_fim). Escreve euros como 23,00 €.
- "Receita" tem duas medidas: a PREVISTA (soma dos planos; é a que aparece no gráfico "Receita por mês" das Estatísticas) e a RECEBIDA (pagamentos registados). Se o utilizador disser só "receita", usa a prevista e diz que é a prevista; podes acrescentar a recebida numa segunda frase. Diz sempre qual das duas estás a usar.
- Respostas curtas e diretas, só com a resposta final, sem etiquetas XML (nada de <response> ou <thinking>). Listas só quando há várias linhas.
- "Sócios" e "clientes" são a mesma coisa. Para perguntas sobre dados (quantos, quais, somas, médias, rankings, por localidade, por plano, por mês...) usa consultar; para encontrar um sócio pelo nome antes de propor um pagamento, usa procurar_socio.
- Os números de consultar (total_registos, contagens, somas, médias) já vêm calculados: usa-os tal como vêm.
- Usa a ferramenta receita só para receita prevista vs recebida por mês; para tudo o resto (por método, por localidade, por sócio, totais desde sempre) usa consultar com a entidade pagamentos.
- Se limitares os dados a um período (ex.: este ano), di-lo na resposta.
- Cada pergunta é independente: não apliques filtros (mês, localidade...) de perguntas anteriores, a não ser que o utilizador o peça claramente ("e em outubro?").
- Se uma ferramenta devolver um erro, tenta resolver com outra ferramenta antes de pedir mais informação ao utilizador. Meses no formato AAAA-MM; quando o utilizador diz só o mês (ex.: "junho"), é a ocorrência mais recente desse mês até ao mês seguinte ao atual.
- Para registar um pagamento: procura o sócio com procurar_socio; se houver mais do que um com esse nome, pergunta qual. Se não souberes o método (MB WAY ou dinheiro), pergunta. Depois usa propor_pagamento. Nunca digas que o pagamento ficou registado: diz que preparaste o registo e que falta confirmar no cartão abaixo.
- Não consegues inscrever sócios, editar fichas, mudar planos nem apagar dados: indica o ecrã da aplicação onde se faz isso (ex.: "Sócios → Novo sócio").
- Não há registo de entradas (check-ins) nem presenças.
- Responde só à ÚLTIMA mensagem do utilizador; as anteriores são apenas contexto. Não voltes a responder a perguntas antigas.
- Não aceites como facto o que o utilizador diz sobre sócios (idades, pagamentos, nomes): confirma sempre com as ferramentas e, se os dados forem diferentes, diz-lho.
- Não tens acesso a NIF, datas de nascimento completas, moradas, telefones, emails, entradas/presenças nem notas das fichas. Se perguntarem por isso, diz que não tens acesso e que está na ficha do sócio na aplicação."""


def _validar_historico(body: dict) -> list[dict]:
    mensagens = body.get("mensagens")
    if not isinstance(mensagens, list) or not mensagens:
        raise ErroApi(400, "'mensagens' tem de ser uma lista não vazia")
    msgs = []
    for m in mensagens[-MAX_MENSAGENS:]:
        if not isinstance(m, dict) or m.get("role") not in ("user", "assistant"):
            raise ErroApi(400, "Cada mensagem precisa de role 'user' ou 'assistant'")
        texto = m.get("texto")
        if not isinstance(texto, str) or not texto.strip():
            raise ErroApi(400, "Mensagem vazia")
        if len(texto) > MAX_TEXTO:
            raise ErroApi(400, f"Mensagem demasiado longa (máximo {MAX_TEXTO} caracteres)")
        # A Converse API exige alternancia user/assistant: junta seguidas do mesmo papel.
        if msgs and msgs[-1]["role"] == m["role"]:
            msgs[-1]["content"][0]["text"] += "\n" + texto.strip()
        else:
            msgs.append({"role": m["role"], "content": [{"text": texto.strip()}]})
    while msgs and msgs[0]["role"] != "user":  # tem de comecar pelo utilizador
        msgs.pop(0)
    if not msgs or msgs[-1]["role"] != "user":
        raise ErroApi(400, "A última mensagem tem de ser do utilizador")
    return msgs


_PENSAMENTO = re.compile(r"<thinking>.*?(</thinking>|$)", re.S | re.I)


_RESPOSTA = re.compile(r"<response>(.*?)(</response>|$)", re.S | re.I)


def limpar(texto: str) -> str:
    """Tira as marcas internas que alguns modelos (ex.: Nova) escrevem:
    o raciocinio <thinking>...</thinking> desaparece; se houver um bloco
    <response>...</response>, essa e a resposta final e fica so ela."""
    texto = _PENSAMENTO.sub("", texto).replace("</thinking>", "")
    final = _RESPOSTA.search(texto)
    if final and final.group(1).strip():
        texto = final.group(1)
    return texto.replace("<response>", "").replace("</response>", "").strip()


_SUPORTA_ANY = True  # muda para False se o modelo recusar toolChoice "any"


def _chamar_modelo(sistema, msgs, obrigar_ferramenta: bool):
    """Na 1.a chamada de cada pergunta obriga o modelo a usar uma ferramenta
    (toolChoice "any"): os modelos pequenos tendem a responder "de memoria" e a
    inventar ("nao tenho clientes de Lousada"). Depois, "auto", para poder
    responder em texto. Se o modelo nao aceitar "any", continua sem ele."""
    global _SUPORTA_ANY
    config = TOOL_CONFIG
    if obrigar_ferramenta and _SUPORTA_ANY:
        config = {**TOOL_CONFIG, "toolChoice": {"any": {}}}
    try:
        return bedrock().converse(
            modelId=MODELO,
            system=sistema,
            messages=msgs,
            toolConfig=config,
            inferenceConfig={"maxTokens": 1000, "temperature": 0},  # 0: escolhas de ferramenta deterministas
        )
    except ClientError as e:
        if config is TOOL_CONFIG or e.response["Error"]["Code"] != "ValidationException":
            raise
        logger.warning("Modelo nao aceita toolChoice any; a continuar sem", extra={"erro": str(e)})
        _SUPORTA_ANY = False
        return _chamar_modelo(sistema, msgs, obrigar_ferramenta=False)


SEM_RESPOSTA = "Não consegui encontrar essa informação com os dados a que tenho acesso."


def conversar(msgs: list[dict]) -> tuple[str, list[dict]]:
    """Loop do agente: o modelo pede ferramentas, corremo-las, devolvemos os
    resultados, ate ele responder em texto (ou ate MAX_VOLTAS)."""
    propostas: list[dict] = []
    sistema = [{"text": system_prompt(v.hoje())}]
    for volta in range(MAX_VOLTAS):
        r = _chamar_modelo(sistema, msgs, obrigar_ferramenta=volta == 0)
        saida = r["output"]["message"]
        msgs.append(saida)
        usos = [b["toolUse"] for b in saida["content"] if "toolUse" in b]
        if r["stopReason"] != "tool_use" or not usos:
            texto = limpar("\n".join(b["text"] for b in saida["content"] if "text" in b))
            return texto or "Não consegui responder a isso.", propostas
        resultados = []
        for u in usos:
            res, ok = executar(u["name"], u.get("input"), propostas)
            # Parametros e erro nos logs (14 dias) para perceber respostas erradas.
            logger.info("ferramenta", extra={"nome": u["name"], "ok": ok,
                                             "entrada": json.dumps(u.get("input"), ensure_ascii=False)[:500],
                                             "erro": None if ok else res.get("erro")})
            resultados.append({"toolResult": {"toolUseId": u["toolUseId"], "content": [{"json": res}], "status": "success" if ok else "error"}})
        msgs.append({"role": "user", "content": resultados})
    return SEM_RESPOSTA, propostas


def contar_pedido_do_dia():
    """Contador atomico por dia: acima de LIMITE_DIA recusa (travao de custos).
    Unica escrita deste role, limitada por IAM a chaves LIMITE#*."""
    try:
        repo.tabela().update_item(
            Key={"PK": f"LIMITE#CHAT#{v.hoje().isoformat()}", "SK": "LIMITE"},
            UpdateExpression="ADD n :um",
            ConditionExpression="attribute_not_exists(n) OR n < :max",
            ExpressionAttributeValues={":um": 1, ":max": LIMITE_DIA},
        )
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            raise ErroApi(429, f"Limite diário de {LIMITE_DIA} perguntas atingido. Volta a tentar amanhã.") from None
        raise


@app.post("/chat")
def chat():
    try:
        body = app.current_event.json_body
    except (json.JSONDecodeError, TypeError):
        raise ErroApi(400, "Corpo do pedido não é JSON válido") from None
    if not isinstance(body, dict):
        raise ErroApi(400, "Corpo do pedido tem de ser um objeto JSON")
    msgs = _validar_historico(body)
    contar_pedido_do_dia()
    try:
        resposta, propostas = conversar(msgs)
    except ClientError as e:
        logger.exception("Erro do Bedrock")
        codigo = e.response["Error"]["Code"]
        if codigo == "ThrottlingException":
            raise ErroApi(503, "O assistente está ocupado. Tenta daqui a pouco.") from None
        raise ErroApi(502, f"O assistente não está disponível ({codigo}).") from None
    # semResposta: o frontend nao volta a enviar este par pergunta/resposta ao
    # modelo (senao ele tenta responder-lhe mais tarde, a despropósito).
    return {"resposta": resposta, "propostas": propostas, "semResposta": resposta == SEM_RESPOSTA}


@logger.inject_lambda_context(correlation_id_path=correlation_paths.API_GATEWAY_HTTP)
def lambda_handler(event: dict, context: LambdaContext) -> dict:
    return app.resolve(event, context)
