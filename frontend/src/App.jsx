import { useEffect, useState } from 'react'
import { BrowserRouter, Navigate, NavLink, Route, Routes } from 'react-router-dom'
import { fetchMFAPreference, getCurrentUser, signOut } from 'aws-amplify/auth'
import Login, { ConfigurarMFA } from './Login.jsx'
import { marcarAtividade, sessaoExpirada, vigiarAtividade } from './sessao.js'
import { DadosProvider } from './dados.jsx'
import Socios from './pages/Socios.jsx'
import SocioFicha from './pages/SocioFicha.jsx'
import SocioForm from './pages/SocioForm.jsx'
import RelatorioSocios from './pages/RelatorioSocios.jsx'
import Estatisticas from './pages/Estatisticas.jsx'
import Planos from './pages/Planos.jsx'
import Inicio from './pages/Inicio.jsx'
import Fecho from './pages/Fecho.jsx'
import Assistente from './Assistente.jsx'
import logo from './assets/logo.png'

export default function App() {
  // undefined = ainda a verificar sessao; null = sem sessao
  const [user, setUser] = useState(undefined)
  const [temMfa, setTemMfa] = useState(false)
  const [aviso, setAviso] = useState('') // mostrado no ecra de login (ex.: sessao expirada)

  const terminarPorInatividade = async () => {
    try {
      await signOut() // invalida tambem o refresh token no Cognito
    } catch {
      /* sem rede: a sessao local e apagada na mesma */
    }
    setAviso('A sessão terminou por inatividade. Entra de novo.')
    setUser(null)
  }

  // Sessao valida + MFA configurado. Sem MFA, a app obriga a configura-lo
  // antes de mostrar qualquer dado (o pool tem MFA "OPTIONAL": ver template).
  const verificar = async () => {
    try {
      const u = await getCurrentUser()
      // Sessao guardada no browser mas sem atividade ha mais de 1 hora: pede login.
      if (sessaoExpirada()) return terminarPorInatividade()
      const { enabled } = await fetchMFAPreference()
      setTemMfa(Boolean(enabled?.includes('TOTP')))
      setUser(u)
    } catch {
      setUser(null)
    }
  }

  useEffect(() => {
    verificar()
  }, [])

  // Com sessao iniciada, vigia a inatividade (1 hora: ver sessao.js).
  useEffect(() => {
    if (!user) return
    return vigiarAtividade(terminarPorInatividade)
  }, [user])

  if (user === undefined) return <div className="a-carregar">A carregar…</div>
  if (user === null) {
    const entrar = () => {
      marcarAtividade() // o login acabado de fazer conta como atividade
      setAviso('')
      verificar()
    }
    return <Login onEntrar={entrar} aviso={aviso} />
  }

  const sair = async () => {
    await signOut()
    setUser(null)
  }

  if (!temMfa) {
    return <ConfigurarMFA email={user.signInDetails?.loginId ?? user.username} onFeito={() => setTemMfa(true)} onSair={sair} />
  }

  return (
    <BrowserRouter>
      <DadosProvider>
        <header className="nav">
          <div className="wrap">
            <NavLink to="/" className="nav-logo" aria-label="Início">
              <img src={logo} alt="Ativo Fitness" />
            </NavLink>
            <nav>
              <NavLink to="/" end>Início</NavLink>
              <NavLink to="/socios">Sócios</NavLink>
              <NavLink to="/fecho">Fecho do mês</NavLink>
              <NavLink to="/estatisticas">Estatísticas</NavLink>
              <NavLink to="/planos">Planos</NavLink>
            </nav>
            <button className="nav-sair" onClick={sair}>Sair</button>
          </div>
        </header>
        <main className="wrap conteudo">
          <Routes>
            <Route path="/" element={<Inicio />} />
            <Route path="/socios" element={<Socios />} />
            <Route path="/socios/novo" element={<SocioForm />} />
            <Route path="/socios/relatorio" element={<RelatorioSocios />} />
            <Route path="/socios/:id" element={<SocioFicha />} />
            <Route path="/socios/:id/editar" element={<SocioForm />} />
            <Route path="/fecho" element={<Fecho />} />
            <Route path="/estatisticas" element={<Estatisticas />} />
            <Route path="/planos" element={<Planos />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </main>
        <Assistente />
      </DadosProvider>
    </BrowserRouter>
  )
}
