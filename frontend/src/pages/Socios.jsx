import { useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useDados } from '../dados.jsx'
import { SEXOS, dataPt, descarregarCSV, filtrarSocios, hojeISO, idade } from '../util.js'
import { Aguardar, Cabecalho } from './comum.jsx'

export default function Socios() {
  return (
    <Aguardar>
      <Lista />
    </Aguardar>
  )
}

function Lista() {
  const { socios, planos, planoPorId } = useDados()
  const navigate = useNavigate()
  const [pesquisa, setPesquisa] = useState('')
  const [estado, setEstado] = useState('ATIVO')
  const [plano, setPlano] = useState('')

  // Pesquisa feita no browser: com ~300 socios e instantanea e nao gasta pedidos.
  const visiveis = useMemo(() => filtrarSocios(socios, { pesquisa, estado, plano }), [socios, pesquisa, estado, plano])

  return (
    <>
      <Cabecalho titulo="Sócios" descricao={`${visiveis.length} de ${socios.length} sócios`}>
        <button
          className="btn"
          onClick={() => navigate('/socios/relatorio', { state: { pesquisa, estado, plano } })}
          disabled={visiveis.length === 0}
          title="Relatório com resumo e lista de sócios (com os filtros atuais), para imprimir ou guardar em PDF"
        >
          Relatório PDF
        </button>
        <button
          className="btn"
          onClick={() => exportar(visiveis, planoPorId)}
          disabled={visiveis.length === 0}
          title="Descarrega os sócios mostrados (com os filtros atuais) num ficheiro que abre no Excel"
        >
          Exportar para Excel
        </button>
        <Link to="/socios/novo" className="btn btn-primario">Novo sócio</Link>
      </Cabecalho>

      <div className="filtros">
        <input
          type="search"
          placeholder="Procurar por nome ou NIF…"
          value={pesquisa}
          onChange={(e) => setPesquisa(e.target.value)}
          autoFocus
        />
        <select value={estado} onChange={(e) => setEstado(e.target.value)} aria-label="Estado">
          <option value="ATIVO">Ativos</option>
          <option value="INATIVO">Inativos</option>
          <option value="">Todos</option>
        </select>
        <select value={plano} onChange={(e) => setPlano(e.target.value)} aria-label="Plano">
          <option value="">Todos os planos</option>
          {planos.map((p) => (
            <option key={p.id} value={p.id}>{p.nome}</option>
          ))}
        </select>
      </div>

      {visiveis.length === 0 ? (
        <p className="vazio">
          {socios.length === 0 ? 'Ainda não há sócios. Começa por inscrever o primeiro.' : 'Nenhum sócio corresponde à pesquisa.'}
        </p>
      ) : (
        <div className="tabela-scroll">
          <table className="tabela tabela-clicavel">
            <thead>
              <tr>
                <th>Nome</th>
                <th>NIF</th>
                <th>Plano</th>
                <th>Localidade</th>
                <th className="num">Idade</th>
                <th>Sócio desde</th>
              </tr>
            </thead>
            <tbody>
              {visiveis.map((s) => (
                <tr key={s.id} className={s.estado === 'INATIVO' ? 'linha-inativa' : undefined} onClick={() => navigate(`/socios/${s.id}`)}>
                  <td>
                    <Link to={`/socios/${s.id}`} onClick={(e) => e.stopPropagation()}>{s.nome}</Link>
                    {s.estado === 'INATIVO' && <span className="etiqueta">Inativo</span>}
                  </td>
                  <td className="mono">{s.nif}</td>
                  <td>{planoPorId[s.planoId]?.nome ?? '—'}</td>
                  <td>{s.localidade || '—'}</td>
                  <td className="num">{idade(s.dataNascimento)}</td>
                  <td>{dataPt(s.dataEntrada)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  )
}

/** Exporta os socios mostrados (respeita pesquisa e filtros) com todos os dados da ficha. */
function exportar(lista, planoPorId) {
  const plano = (s) => planoPorId[s.planoId]
  descarregarCSV(`socios-${hojeISO()}.csv`, [
    { titulo: 'Nome', valor: (s) => s.nome },
    { titulo: 'NIF', valor: (s) => s.nif },
    { titulo: 'Sexo', valor: (s) => SEXOS[s.sexo] ?? '' },
    { titulo: 'Data de nascimento', valor: (s) => dataPt(s.dataNascimento) },
    { titulo: 'Idade', valor: (s) => idade(s.dataNascimento) },
    { titulo: 'Morada', valor: (s) => s.morada },
    { titulo: 'Localidade', valor: (s) => s.localidade },
    { titulo: 'Plano', valor: (s) => plano(s)?.nome ?? '' },
    { titulo: 'Preço mensal (€)', valor: (s) => (plano(s) ? plano(s).precoMensal / 100 : '') },
    { titulo: 'Estado', valor: (s) => (s.estado === 'ATIVO' ? 'Ativo' : 'Inativo') },
    { titulo: 'Sócio desde', valor: (s) => dataPt(s.dataEntrada) },
    { titulo: 'Data de saída', valor: (s) => (s.dataSaida ? dataPt(s.dataSaida) : '') },
    { titulo: 'Notas', valor: (s) => s.notas },
  ], lista)
}
