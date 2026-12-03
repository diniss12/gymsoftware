// Funcoes puras de formatacao e calculo, partilhadas pelas paginas.

const EUR = new Intl.NumberFormat('pt-PT', { style: 'currency', currency: 'EUR' })

/** 2100 (centimos) -> "21,00 €" */
export const euros = (centimos) => EUR.format((centimos ?? 0) / 100)

/** "21,5" ou "21.50" -> 2150; null se invalido */
export function paraCentimos(texto) {
  const n = Number(String(texto).trim().replace(',', '.'))
  return Number.isFinite(n) && n >= 0 ? Math.round(n * 100) : null
}

/** Minusculas e sem acentos, para pesquisar "alvaro" e encontrar "Álvaro". */
export const normalizar = (s) =>
  (s ?? '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase()

/** Data de hoje (hora local do browser) em AAAA-MM-DD. */
export function hojeISO() {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

/** "2026-01-10" -> "10/01/2026" */
export const dataPt = (iso) => (iso ? iso.split('-').reverse().join('/') : '—')

/** Idade em anos completos a partir de "AAAA-MM-DD". Calculada, nunca guardada. */
export function idade(nascimento, hoje = hojeISO()) {
  if (!nascimento) return null
  const [ay, am, ad] = nascimento.split('-').map(Number)
  const [hy, hm, hd] = hoje.split('-').map(Number)
  return hy - ay - (hm < am || (hm === am && hd < ad) ? 1 : 0)
}

export const FAIXAS = ['< 18', '18–24', '25–34', '35–44', '45–54', '55–64', '65+']

export function faixaEtaria(anos) {
  if (anos < 18) return '< 18'
  if (anos < 25) return '18–24'
  if (anos < 35) return '25–34'
  if (anos < 45) return '35–44'
  if (anos < 55) return '45–54'
  if (anos < 65) return '55–64'
  return '65+'
}

/** Digito de controlo do NIF (mesma regra que o backend). */
export function nifValido(nif) {
  if (!/^\d{9}$/.test(nif)) return false
  const soma = [...nif.slice(0, 8)].reduce((s, d, i) => s + Number(d) * (9 - i), 0)
  const resto = soma % 11
  return Number(nif[8]) === (resto < 2 ? 0 : 11 - resto)
}

export const SEXOS = { M: 'Masculino', F: 'Feminino' }

export const vezes = (p) => (p?.vezesPorSemana ? `${p.vezesPorSemana}× semana` : 'Livre')

const DIAS_SEMANA = ['dom', 'seg', 'ter', 'qua', 'qui', 'sex', 'sáb']

/**
 * Socios ativos que fazem anos nos proximos `dias` dias (hoje incluido),
 * do mais proximo para o mais distante. Atravessa o fim do ano (dezembro ->
 * janeiro). Quem nasceu a 29/02 festeja a 28/02 nos anos nao bissextos.
 * Devolve [{ socio, em: 0 = hoje, rotulo: 'Hoje' | 'Amanhã' | 'sáb, 6/12', faz }]
 */
export function proximosAniversarios(socios, hoje = hojeISO(), dias = 7) {
  const [hy, hm, hd] = hoje.split('-').map(Number)
  const bissexto = (y) => (y % 4 === 0 && y % 100 !== 0) || y % 400 === 0
  const lista = []
  for (let i = 0; i < dias; i++) {
    const d = new Date(hy, hm - 1, hd + i, 12) // meio-dia: imune a mudancas de hora
    const y = d.getFullYear()
    const md = `${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`
    const rotulo = i === 0 ? 'Hoje' : i === 1 ? 'Amanhã' : `${DIAS_SEMANA[d.getDay()]}, ${d.getDate()}/${d.getMonth() + 1}`
    for (const s of socios) {
      if (s.estado !== 'ATIVO' || !s.dataNascimento) continue
      let nasc = s.dataNascimento.slice(5)
      if (nasc === '02-29' && !bissexto(y)) nasc = '02-28'
      if (nasc === md) lista.push({ socio: s, em: i, rotulo, faz: y - Number(s.dataNascimento.slice(0, 4)) })
    }
  }
  return lista
}

// ================================================================ meses e pagamentos
export const MESES = ['Janeiro', 'Fevereiro', 'Março', 'Abril', 'Maio', 'Junho', 'Julho', 'Agosto', 'Setembro', 'Outubro', 'Novembro', 'Dezembro']

export const METODOS = { MBWAY: 'MB WAY', DINHEIRO: 'Dinheiro' }

const pad2 = (n) => String(n).padStart(2, '0')

export function mesSeguinte(mes) {
  const y = Number(mes.slice(0, 4))
  const m = Number(mes.slice(5, 7))
  return m === 12 ? `${y + 1}-01` : `${y}-${pad2(m + 1)}`
}

/** "2026-07" -> "Julho 2026" */
export const mesNome = (mes) => `${MESES[Number(mes.slice(5, 7)) - 1]} ${mes.slice(0, 4)}`

/** "2026-07" -> "Jul 2026" */
export const mesCurto = (mes) => `${MESES[Number(mes.slice(5, 7)) - 1].slice(0, 3)} ${mes.slice(0, 4)}`

// As regras de pagamento (meses devidos, prazos, atrasos) vivem no backend:
// backend/regras.py, a mesma definicao para o ecra e para o chat.

// ================================================================ exportar
/**
 * Descarrega um CSV que o Excel (configuracao portuguesa) abre diretamente:
 * separador ";", BOM UTF-8 (sem ele o Excel estraga os acentos) e quebras de
 * linha CRLF. Valores que comecam por = + - @ levam um apostrofo a frente, para
 * o Excel nao os executar como formulas (injecao de CSV).
 * colunas: [{ titulo, valor: (linha) => texto|numero }]
 */
export function descarregarCSV(nomeFicheiro, colunas, linhas) {
  const celula = (v) => {
    if (v === null || v === undefined) return ''
    let t = typeof v === 'number' ? String(v).replace('.', ',') : String(v)
    if (/^[=+\-@]/.test(t)) t = `'${t}`
    // Entre aspas tambem com virgula: o LibreOffice pode usar , e ; como separadores
    return /[;,"\r\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t
  }
  const texto = [colunas.map((c) => celula(c.titulo)), ...linhas.map((l) => colunas.map((c) => celula(c.valor(l))))]
    .map((linha) => linha.join(';'))
    .join('\r\n')
  const url = URL.createObjectURL(new Blob(['﻿' + texto], { type: 'text/csv;charset=utf-8' }))
  const a = Object.assign(document.createElement('a'), { href: url, download: nomeFicheiro })
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}

/** Filtro da lista de socios (pagina Socios e relatorio PDF usam o mesmo). */
export function filtrarSocios(socios, { pesquisa = '', estado = 'ATIVO', plano = '' } = {}) {
  const termo = normalizar(pesquisa.trim())
  return socios.filter(
    (s) =>
      (!estado || s.estado === estado) &&
      (!plano || s.planoId === plano) &&
      (!termo || normalizar(s.nome).includes(termo) || s.nif.includes(termo)),
  )
}
