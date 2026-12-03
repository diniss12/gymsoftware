// Fecho do mes: para bater certo com a caixa e para a contabilidade.
// Calculado no backend (regras.fecho_mes, GET /resumo/fecho?mes=AAAA-MM).
// Duas perguntas diferentes:
//  - Caixa: o dinheiro que ENTROU no mes (pela data de pagamento), por metodo,
//    seja de que mensalidade for.
//  - Mensalidades: a mensalidade DESSE mes. Quanto ja foi paga e quem falta.

import { useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { api } from '../api.js'
import { useDados } from '../dados.jsx'
import { METODOS, dataPt, descarregarCSV, euros, hojeISO, mesCurto, mesNome, mesSeguinte } from '../util.js'
import { Aguardar, Cabecalho, Erro } from './comum.jsx'

export default function Fecho() {
  return (
    <Aguardar>
      <Painel />
    </Aguardar>
  )
}

function mesAnterior(mes) {
  const y = Number(mes.slice(0, 4))
  const m = Number(mes.slice(5, 7))
  return m === 1 ? `${y - 1}-12` : `${y}-${String(m - 1).padStart(2, '0')}`
}

function Painel() {
  const { socios } = useDados()
  const navigate = useNavigate()
  const atual = hojeISO().slice(0, 7)
  // O mes fica no endereco (/fecho?mes=2026-11): o botao "voltar" e os links guardados funcionam.
  const [params, setParams] = useSearchParams()
  const pedido = params.get('mes')
  const mes = /^\d{4}-\d{2}$/.test(pedido ?? '') && pedido <= atual ? pedido : atual
  const mudarMes = (m) => m && setParams(m === atual ? {} : { mes: m }, { replace: true })

  const [r, setR] = useState(null)
  const [erro, setErro] = useState('')

  useEffect(() => {
    setR(null)
    setErro('')
    api(`/resumo/fecho?mes=${mes}`).then(setR).catch((e) => setErro(e.message))
  }, [mes, socios])

  const nome = mesNome(mes)

  function exportar() {
    descarregarCSV(`caixa-${mes}.csv`, [
      { titulo: 'Data', valor: (p) => dataPt(p.dataPagamento) },
      { titulo: 'Sócio', valor: (p) => p.nome },
      { titulo: 'Mensalidade', valor: (p) => mesNome(p.mes) },
      { titulo: 'Método', valor: (p) => METODOS[p.metodo] ?? p.metodo },
      { titulo: 'Valor (€)', valor: (p) => p.valor / 100 },
    ], r.caixa.pagamentos)
  }

  return (
    <>
      <Cabecalho titulo="Fecho do mês" descricao="O que entrou na caixa e as mensalidades que faltam receber." />

      <div className="seletor-mes">
        <button className="btn" onClick={() => mudarMes(mesAnterior(mes))} aria-label="Mês anterior">‹</button>
        <input type="month" value={mes} max={atual} onChange={(e) => mudarMes(e.target.value)} aria-label="Mês" />
        <button className="btn" onClick={() => mudarMes(mesSeguinte(mes))} disabled={mes >= atual} aria-label="Mês seguinte">›</button>
        {mes !== atual && <button className="btn-texto btn-texto-neutro" onClick={() => mudarMes(atual)}>Este mês</button>}
      </div>

      <Erro>{erro}</Erro>
      {!r && !erro && <p className="muted">A carregar…</p>}
      {r && r.mes === mes && (
        <>
          <div className="tiles">
            <div className="tile">
              <p className="tile-lbl">Entrou em {nome}</p>
              <p className="tile-valor">{euros(r.caixa.total)}</p>
              <p className="tile-nota">{r.caixa.n} pagamento(s)</p>
            </div>
            {r.caixa.metodos.map((m) => (
              <div className="tile" key={m.metodo}>
                <p className="tile-lbl">{METODOS[m.metodo] ?? m.metodo}</p>
                <p className="tile-valor">{euros(m.valor)}</p>
                <p className="tile-nota">{m.n} pagamento(s)</p>
              </div>
            ))}
            {r.cobrado && (
              <div className={`tile${r.mensalidades.porPagar.socios.some((d) => d.emAtraso) ? ' tile-alerta' : ''}`}>
                <p className="tile-lbl">Mensalidades de {nome.split(' ')[0].toLowerCase()} por receber</p>
                <p className="tile-valor">{euros(r.mensalidades.porPagar.valor)}</p>
                <p className="tile-nota">{r.mensalidades.porPagar.n} sócio(s)</p>
              </div>
            )}
          </div>

          <h2 className="subtitulo">Mensalidades de {nome}</h2>
          {!r.cobrado ? (
            <p className="vazio">As mensalidades só são cobradas a partir de {mesNome(r.inicioCobranca).toLowerCase()}.</p>
          ) : (
            <>
              <p className="texto-ajuda">
                Previsto {euros(r.mensalidades.previsto)} ({r.mensalidades.nSocios} sócio(s)) ·
                pago {euros(r.mensalidades.pagas.valor)} ({r.mensalidades.pagas.n}) ·
                prazo até {dataPt(r.prazo)}. Conta o pagamento desta mensalidade seja em que mês for pago.
              </p>
              {r.mensalidades.porPagar.n === 0 ? (
                <p className="vazio">Todas as mensalidades de {nome} estão pagas.</p>
              ) : (
                <div className="tabela-scroll">
                  <table className="tabela tabela-clicavel">
                    <thead>
                      <tr>
                        <th>Por pagar</th>
                        <th>Situação</th>
                        <th className="num">Valor</th>
                      </tr>
                    </thead>
                    <tbody>
                      {r.mensalidades.porPagar.socios.map((d) => (
                        <tr key={d.socioId} onClick={() => navigate(`/socios/${d.socioId}`)}>
                          <td>
                            <Link to={`/socios/${d.socioId}`} onClick={(e) => e.stopPropagation()}>{d.nome}</Link>
                            {d.estado === 'INATIVO' && <span className="etiqueta">Inativo</span>}
                          </td>
                          <td>
                            {d.emAtraso
                              ? <span className="chip chip-atraso">Em atraso</span>
                              : <span className="chip">No prazo</span>}
                          </td>
                          <td className="num">{euros(d.valor)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}

          <div className="subtitulo-acoes">
            <h2 className="subtitulo">Pagamentos recebidos em {nome}</h2>
            {r.caixa.n > 0 && <button className="btn btn-pequeno" onClick={exportar}>Exportar para Excel</button>}
          </div>
          <p className="texto-ajuda">Pela data de pagamento: inclui mensalidades de outros meses pagas em {nome}.</p>
          {r.caixa.n === 0 ? (
            <p className="vazio">Não entrou nenhum pagamento em {nome}.</p>
          ) : (
            <div className="tabela-scroll">
              <table className="tabela tabela-clicavel">
                <thead>
                  <tr>
                    <th>Data</th>
                    <th>Sócio</th>
                    <th>Mensalidade</th>
                    <th>Método</th>
                    <th className="num">Valor</th>
                  </tr>
                </thead>
                <tbody>
                  {r.caixa.pagamentos.map((p) => (
                    <tr key={`${p.socioId}-${p.mes}`} onClick={() => navigate(`/socios/${p.socioId}`)}>
                      <td className="mono">{dataPt(p.dataPagamento)}</td>
                      <td>
                        <Link to={`/socios/${p.socioId}`} onClick={(e) => e.stopPropagation()}>{p.nome}</Link>
                      </td>
                      <td>{mesCurto(p.mes)}</td>
                      <td>{METODOS[p.metodo] ?? p.metodo}</td>
                      <td className="num">{euros(p.valor)}</td>
                    </tr>
                  ))}
                </tbody>
                <tfoot>
                  <tr>
                    <td colSpan={4}>Total</td>
                    <td className="num">{euros(r.caixa.total)}</td>
                  </tr>
                </tfoot>
              </table>
            </div>
          )}
        </>
      )}
    </>
  )
}
