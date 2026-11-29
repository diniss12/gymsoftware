// Relatorio de socios para imprimir / guardar em PDF (janela de impressao do
// browser -> "Guardar como PDF"). Sem bibliotecas: e uma pagina desenhada para
// papel A4 (ver "relatorio" e @media print no styles.css). Usa os mesmos
// filtros da pagina Socios (passados pela navegacao).

import { useEffect, useMemo } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { useDados } from '../dados.jsx'
import { MESES, dataPt, euros, filtrarSocios, hojeISO, idade } from '../util.js'
import { Aguardar } from './comum.jsx'
import logo from '../assets/logo.png'

export default function RelatorioSocios() {
  return (
    <Aguardar>
      <Relatorio />
    </Aguardar>
  )
}

const ESTADOS = { ATIVO: 'Sócios ativos', INATIVO: 'Sócios inativos', '': 'Todos os sócios' }
const plural = (n, um, varios) => `${n} ${n === 1 ? um : varios}`

function Relatorio() {
  const { socios, planoPorId } = useDados()
  const navigate = useNavigate()
  const filtros = useLocation().state ?? { estado: 'ATIVO' }
  const hoje = hojeISO()

  const lista = useMemo(
    () => filtrarSocios(socios, filtros).sort((a, b) => a.nome.localeCompare(b.nome, 'pt')),
    [socios, filtros],
  )

  const r = useMemo(() => {
    const ativos = lista.filter((s) => s.estado === 'ATIVO')
    const idades = lista.map((s) => idade(s.dataNascimento))
    const porPlano = new Map()
    for (const s of ativos) {
      const p = planoPorId[s.planoId]
      const linha = porPlano.get(s.planoId) ?? { nome: p?.nome ?? '—', socios: 0, receita: 0 }
      linha.socios += 1
      linha.receita += p?.precoMensal ?? 0
      porPlano.set(s.planoId, linha)
    }
    const planos = [...porPlano.values()].sort((a, b) => b.socios - a.socios)
    return {
      total: lista.length,
      ativos: ativos.length,
      homens: lista.filter((s) => s.sexo === 'M').length,
      mulheres: lista.filter((s) => s.sexo === 'F').length,
      idadeMedia: idades.length ? Math.round(idades.reduce((a, b) => a + b, 0) / idades.length) : null,
      planos,
      receita: planos.reduce((t, p) => t + p.receita, 0),
      novos: lista.filter((s) => s.dataEntrada.startsWith(hoje.slice(0, 7))).length,
    }
  }, [lista, planoPorId, hoje])

  // O titulo da pagina e o nome sugerido para o PDF; a janela de impressao
  // abre sozinha uma vez (e pode reabrir-se com o botao).
  useEffect(() => {
    const anterior = document.title
    document.title = `Relatorio-socios-${hoje}`
    const t = setTimeout(() => window.print(), 400)
    return () => {
      clearTimeout(t)
      document.title = anterior
    }
  }, [hoje])

  const descricaoFiltros = [
    ESTADOS[filtros.estado ?? 'ATIVO'] ?? ESTADOS[''],
    filtros.plano ? `plano ${planoPorId[filtros.plano]?.nome ?? ''}` : 'todos os planos',
    filtros.pesquisa?.trim() ? `pesquisa "${filtros.pesquisa.trim()}"` : null,
  ].filter(Boolean).join(' · ')

  const inativos = r.total - r.ativos
  const maisEscolhido = r.planos[0]

  return (
    <>
      <div className="relatorio-acoes nao-imprimir">
        <button className="btn" onClick={() => navigate(-1)}>Voltar</button>
        <button className="btn btn-primario" onClick={() => window.print()}>Imprimir / guardar PDF</button>
        <span className="texto-ajuda">Na janela de impressão, escolhe "Guardar como PDF" como destino.</span>
      </div>

      <article className="relatorio">
        <header className="relatorio-cabecalho">
          <img src={logo} alt="Ativo Fitness" className="relatorio-logo" />
          <div className="relatorio-meta">
            <h1>Relatório de sócios</h1>
            <p>{dataPt(hoje)} · {descricaoFiltros}</p>
          </div>
        </header>

        <section className="relatorio-resumo">
          <h2>Resumo</h2>
          {r.total === 0 ? (
            <p>Não há sócios com estes filtros.</p>
          ) : (
            <p>
              Este relatório inclui {plural(r.total, 'sócio', 'sócios')}
              {inativos > 0 && r.ativos > 0 && ` (${r.ativos} ativos e ${inativos} inativos)`}:{' '}
              {plural(r.homens, 'homem', 'homens')} e {plural(r.mulheres, 'mulher', 'mulheres')}, com uma idade média de{' '}
              {r.idadeMedia} anos.
              {maisEscolhido && ` O plano mais escolhido é o ${maisEscolhido.nome} (${plural(maisEscolhido.socios, 'sócio', 'sócios')}).`}
              {r.ativos > 0 && ` Com os planos atuais, a receita mensal prevista é de ${euros(r.receita)}.`}
              {r.novos > 0 && ` Em ${MESES[Number(hoje.slice(5, 7)) - 1].toLowerCase()} entraram ${plural(r.novos, 'sócio novo', 'sócios novos')}.`}
            </p>
          )}

          {r.planos.length > 0 && (
            <table className="relatorio-tabela relatorio-planos">
              <thead>
                <tr><th>Plano</th><th className="num">Sócios ativos</th><th className="num">Receita mensal</th></tr>
              </thead>
              <tbody>
                {r.planos.map((p) => (
                  <tr key={p.nome}><td>{p.nome}</td><td className="num">{p.socios}</td><td className="num">{euros(p.receita)}</td></tr>
                ))}
              </tbody>
              <tfoot>
                <tr><td>Total</td><td className="num">{r.ativos}</td><td className="num">{euros(r.receita)}</td></tr>
              </tfoot>
            </table>
          )}
        </section>

        {r.total > 0 && (
          <section>
            <h2>Lista de sócios</h2>
            <table className="relatorio-tabela">
              <thead>
                <tr><th className="num">#</th><th>Nome</th><th>Sexo</th><th>NIF</th><th className="num">Idade</th><th>Plano</th></tr>
              </thead>
              <tbody>
                {lista.map((s, i) => (
                  <tr key={s.id}>
                    <td className="num muted">{i + 1}</td>
                    <td>
                      {s.nome}
                      {s.estado === 'INATIVO' && filtros.estado !== 'INATIVO' && <span className="relatorio-tag">inativo</span>}
                    </td>
                    <td>{s.sexo === 'M' ? 'M' : s.sexo === 'F' ? 'F' : '—'}</td>
                    <td className="mono">{s.nif}</td>
                    <td className="num">{idade(s.dataNascimento)}</td>
                    <td>{planoPorId[s.planoId]?.nome ?? '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        )}

        <footer className="relatorio-rodape">
          Ativo Fitness · Relatório gerado a {dataPt(hoje)} · Contém dados pessoais: não partilhar fora da gestão do ginásio.
        </footer>
      </article>
    </>
  )
}

