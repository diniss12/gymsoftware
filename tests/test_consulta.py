"""Testes do motor de consultas (backend/consulta.py): funcoes puras, sem AWS."""

import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

import consulta  # noqa: E402
from validacao import ErroApi  # noqa: E402

HOJE = date(2026, 11, 29)


def socio(nome, estado="ATIVO", sexo="M", localidade="Felgueiras", idade=30, plano="Mensal 3× semana", vezes=3,
          desde="2026-01-10", pago=0.0, atraso=0, mes_aniv=5):
    return {"socio_id": nome[:3], "nome": nome, "estado": estado, "sexo": sexo, "plano": plano, "vezes_por_semana": vezes,
            "preco_mensal_eur": 25.0, "localidade": localidade, "idade": idade, "faixa_etaria": "25–34",
            "socio_desde": desde, "data_saida": None if estado == "ATIVO" else "2026-10-01", "total_pago_eur": pago,
            "n_pagamentos": int(pago // 25), "ultimo_pagamento": None, "meses_em_atraso": atraso,
            "valor_em_atraso_eur": 25.0 * atraso, "mes_aniversario": mes_aniv, "dia_aniversario": 1}


SOCIOS = [
    socio("Ana Silva", sexo="F", localidade="Lousada", idade=25, pago=250.0, desde="2026-09-03"),
    socio("Bruno Costa", localidade="lousada", idade=52, pago=100.0, atraso=2, plano="Mensal 5× semana", vezes=5),
    socio("Carla Sousa", sexo="F", idade=41, pago=300.0, desde="2025-12-01"),
    socio("Duarte Pinto", estado="INATIVO", idade=70, pago=50.0),
]
PAGAMENTOS = [
    {"valor_eur": 25.0, "metodo": "MBWAY", "mes": "2026-09", "data_pagamento": "2026-09-05", "socio_nome": "Ana Silva", "socio_localidade": "Lousada"},
    {"valor_eur": 25.0, "metodo": "DINHEIRO", "mes": "2026-10", "data_pagamento": "2026-10-04", "socio_nome": "Ana Silva", "socio_localidade": "Lousada"},
    {"valor_eur": 30.0, "metodo": "MBWAY", "mes": "2026-10", "data_pagamento": "2026-11-02", "socio_nome": "Carla Sousa", "socio_localidade": "Felgueiras"},
    {"valor_eur": 21.0, "metodo": "MBWAY", "mes": "2025-12", "data_pagamento": "2025-12-03", "socio_nome": "Carla Sousa", "socio_localidade": "Felgueiras"},
]


def q(entidade="socios", linhas=None, **kw):
    return consulta.executar(entidade, SOCIOS if linhas is None and entidade == "socios" else (linhas or PAGAMENTOS), HOJE, **kw)


# ---------------------------------------------------------------- contar / filtrar
def test_por_omissao_so_ativos():
    assert q(metricas=[{"op": "count"}])["resultado"] == {"count": 3}
    assert q(filtros=[{"campo": "estado", "op": "em", "valor": "ATIVO,INATIVO"}], metricas=["count"])["resultado"] == {"count": 4}
    assert q(filtros=[{"campo": "estado", "op": "eq", "valor": "inativos"}], metricas=["count"])["resultado"] == {"count": 1}


@pytest.mark.parametrize(
    "filtro,total",
    [
        ({"campo": "localidade", "op": "eq", "valor": "LOUSADA"}, 2),  # sem maiusculas
        ({"campo": "localidade", "op": "ne", "valor": "Lousada"}, 1),
        ({"campo": "localidade", "op": "em", "valor": "lousada, felgueiras"}, 3),
        ({"campo": "nome", "op": "contem", "valor": "sousa"}, 1),
        ({"campo": "nome", "op": "comeca_por", "valor": "b"}, 1),
        ({"campo": "sexo", "op": "eq", "valor": "mulheres"}, 2),  # sinonimo
        ({"campo": "plano", "op": "contem", "valor": "3x"}, 2),  # × = x
        ({"campo": "vezes_por_semana", "op": "eq", "valor": "5"}, 1),
        ({"campo": "idade", "op": "gte", "valor": 41}, 2),
        ({"campo": "idade", "op": "entre", "valor": "20,45"}, 2),
        ({"campo": "idade", "op": "lt", "valor": "30"}, 1),
        ({"campo": "total_pago_eur", "op": "gt", "valor": "99,5"}, 3),  # virgula decimal
        ({"campo": "socio_desde", "op": "eq", "valor": "setembro"}, 1),
        ({"campo": "socio_desde", "op": "eq", "valor": "2026-09"}, 1),
        ({"campo": "socio_desde", "op": "eq", "valor": "este ano"}, 2),
        ({"campo": "socio_desde", "op": "lt", "valor": "2026"}, 1),
        ({"campo": "socio_desde", "op": "entre", "valor": "dezembro de 2025, janeiro de 2026"}, 2),
        ({"campo": "data_saida", "op": "existe"}, 0),  # so ativos por omissao
        ({"campo": "meses_em_atraso", "op": "gt", "valor": "0"}, 1),
    ],
)
def test_filtros(filtro, total):
    assert q(filtros=[filtro])["total_registos"] == total


# ---------------------------------------------------------------- metricas / agrupar / ordenar
def test_metricas_sem_agrupar():
    r = q(metricas=[{"op": "count"}, {"op": "sum", "campo": "total_pago_eur"}, {"op": "avg", "campo": "idade"},
                    {"op": "min", "campo": "idade"}, {"op": "max", "campo": "socio_desde"},
                    {"op": "count_distinct", "campo": "localidade"}])["resultado"]
    assert r == {"count": 3, "sum_total_pago_eur": 650.0, "avg_idade": 39.33, "min_idade": 25, "max_socio_desde": "2026-09-03",
                 "count_distinct_localidade": 2}  # "Lousada" e "lousada" contam como uma


def test_agrupar_junta_maiusculas_e_ordena_pela_metrica():
    r = q(agrupar_por="localidade")
    assert [(g["localidade"], g["count"]) for g in r["grupos"]] == [("Lousada", 2), ("Felgueiras", 1)]
    r = q(agrupar_por=["sexo"], metricas=[{"op": "sum", "campo": "total_pago_eur"}], ordem="asc")
    assert r["grupos"] == [{"sexo": "M", "sum_total_pago_eur": 100.0}, {"sexo": "F", "sum_total_pago_eur": 550.0}]


def test_pagamentos_por_metodo_e_por_data():
    r = q("pagamentos", filtros=[{"campo": "data_pagamento", "op": "eq", "valor": "este ano"}], agrupar_por=["metodo"],
          metricas=[{"op": "sum", "campo": "valor_eur"}, {"op": "count"}])
    assert r["grupos"] == [{"metodo": "MBWAY", "sum_valor_eur": 55.0, "count": 2}, {"metodo": "DINHEIRO", "sum_valor_eur": 25.0, "count": 1}]
    # mes passado (outubro), pela data de pagamento
    assert q("pagamentos", filtros=[{"campo": "data_pagamento", "op": "eq", "valor": "mês passado"}], metricas=["count"])["resultado"] == {"count": 1}
    # mes de referencia (campo tipo mes)
    assert q("pagamentos", filtros=[{"campo": "mes", "op": "eq", "valor": "outubro"}], metricas=["count"])["resultado"] == {"count": 2}
    assert q("pagamentos", filtros=[{"campo": "metodo", "op": "eq", "valor": "mb way"}], metricas=["count"])["resultado"] == {"count": 3}


def test_listar_ordenado_com_campos_e_limite():
    r = q(ordenar_por="total_pago_eur", limite=2, campos=["nome", "total_pago_eur"])
    assert r["linhas"] == [{"nome": "Carla Sousa", "total_pago_eur": 300.0}, {"nome": "Ana Silva", "total_pago_eur": 250.0}]
    assert r["total_registos"] == 3 and r["truncado"] is True
    assert q(ordenar_por="nome", ordem="asc", limite=1, campos=["nome"])["linhas"] == [{"nome": "Ana Silva"}]


def test_listar_sem_campos_so_mostra_campos_do_catalogo():
    linhas = [{**SOCIOS[0], "nif": "123456789", "dataNascimento": "2001-05-01"}]
    r = consulta.executar("socios", linhas, HOJE)
    assert "nif" not in r["linhas"][0] and "dataNascimento" not in r["linhas"][0]


def test_datas_relativas():
    assert consulta.intervalo("hoje", HOJE) == ("2026-11-29", "2026-11-29")
    assert consulta.intervalo("este mês", HOJE) == ("2026-11-01", "2026-11-31")
    assert consulta.intervalo("mes passado", date(2026, 1, 10)) == ("2025-12-01", "2025-12-31")
    assert consulta.intervalo("dezembro", HOJE) == ("2025-12-01", "2025-12-31")  # o mais recente
    assert consulta.intervalo("Março de 2026", HOJE) == ("2026-03-01", "2026-03-31")
    assert consulta.intervalo("ano passado", HOJE) == ("2025-01-01", "2025-12-31")


@pytest.mark.parametrize(
    "kw,mensagem",
    [
        ({"filtros": [{"campo": "nif", "op": "eq", "valor": "1"}]}, "Campos válidos"),
        ({"filtros": [{"campo": "idade", "op": "parecido", "valor": "1"}]}, "Operadores"),
        ({"filtros": [{"campo": "idade", "op": "contem", "valor": "1"}]}, "números"),
        ({"filtros": [{"campo": "idade", "op": "eq", "valor": "muitos"}]}, "número"),
        ({"filtros": [{"campo": "sexo", "op": "eq", "valor": "X"}]}, "Valores possíveis"),
        ({"filtros": [{"campo": "socio_desde", "op": "eq", "valor": "ontem à tarde"}]}, "não reconhecida"),
        ({"filtros": [{"campo": "idade", "op": "entre", "valor": "20"}]}, "dois valores"),
        ({"filtros": [{"campo": "nome", "op": "eq"}]}, "precisa de um valor"),
        ({"metricas": [{"op": "mediana", "campo": "idade"}]}, "Métricas"),
        ({"metricas": [{"op": "sum", "campo": "nome"}]}, "numéricos"),
        ({"metricas": [{"op": "avg"}]}, "precisa de um campo"),
        ({"agrupar_por": ["cor"]}, "Campos válidos"),
        ({"ordenar_por": "altura"}, "Campos válidos"),
    ],
)
def test_erros_explicam_como_corrigir(kw, mensagem):
    with pytest.raises(ErroApi) as e:
        q(**kw)
    assert e.value.status == 400 and mensagem in e.value.mensagem


def test_entidade_invalida():
    with pytest.raises(ErroApi):
        consulta.executar("faturas", [], HOJE)


def test_catalogo_descrito_para_o_modelo():
    texto = consulta.descricao_catalogo()
    assert all(ent in texto for ent in consulta.CATALOGO) and "total_pago_eur" in texto and "nif" not in texto


def test_varios_eq_no_mesmo_campo_viram_ou():
    # o modelo manda "sexo = M" e "sexo = F" para "homens e mulheres": antes dava 0
    r = q(filtros=[{"campo": "sexo", "op": "eq", "valor": "M"}, {"campo": "sexo", "op": "eq", "valor": "F"}], agrupar_por=["sexo"])
    assert sorted((g["sexo"], g["count"]) for g in r["grupos"]) == [("F", 2), ("M", 1)]
    # campos diferentes continuam a combinar com E
    assert q(filtros=[{"campo": "sexo", "op": "eq", "valor": "F"}, {"campo": "localidade", "op": "eq", "valor": "Lousada"}])["total_registos"] == 1
