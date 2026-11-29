// Fim de sessao por inatividade: sem atividade na app durante 1 hora (incluindo
// fechar o browser e voltar mais tarde), o utilizador tem de entrar de novo.
// O maximo absoluto (12 h desde o login) e garantido pelo Cognito: ver
// RefreshTokenValidity no template.yaml.
//
// A hora da ultima atividade fica no localStorage: partilhada entre separadores
// e sobrevive a fechar o browser. Se o localStorage nao estiver disponivel,
// nao ha controlo de inatividade (fica so o limite do Cognito).

const CHAVE = 'gym.ultimaAtividade'
export const INATIVIDADE_MAX_MS = 60 * 60 * 1000 // 1 hora
const EVENTOS = ['pointerdown', 'keydown', 'scroll', 'touchstart', 'mousemove']

export function marcarAtividade() {
  try {
    localStorage.setItem(CHAVE, String(Date.now()))
  } catch {
    /* sem localStorage: sem controlo de inatividade */
  }
}

/** true se a ultima atividade foi ha mais de 1 hora (ou nunca foi registada). */
export function sessaoExpirada() {
  try {
    const t = Number(localStorage.getItem(CHAVE))
    return !t || Date.now() - t > INATIVIDADE_MAX_MS
  } catch {
    return false
  }
}

/**
 * Regista atividade (no maximo de 30 em 30 s) e chama onExpirar quando passa
 * 1 hora sem nada: verificado de minuto a minuto, ao voltar ao separador e
 * antes de contar uma nova atividade (quem volta ao fim de 2 h nao "renova" a
 * sessao so por mexer no rato). Devolve a funcao para parar de vigiar.
 */
export function vigiarAtividade(onExpirar) {
  let ultimaEscrita = 0
  let terminou = false
  const expirar = () => {
    if (terminou) return
    terminou = true
    onExpirar()
  }
  const atividade = () => {
    if (sessaoExpirada()) return expirar()
    if (Date.now() - ultimaEscrita > 30_000) {
      ultimaEscrita = Date.now()
      marcarAtividade()
    }
  }
  const verificar = () => sessaoExpirada() && expirar()
  const aoVoltar = () => document.visibilityState === 'visible' && verificar()

  EVENTOS.forEach((e) => window.addEventListener(e, atividade, { passive: true }))
  document.addEventListener('visibilitychange', aoVoltar)
  const intervalo = setInterval(verificar, 60_000)
  return () => {
    EVENTOS.forEach((e) => window.removeEventListener(e, atividade))
    document.removeEventListener('visibilitychange', aoVoltar)
    clearInterval(intervalo)
  }
}
