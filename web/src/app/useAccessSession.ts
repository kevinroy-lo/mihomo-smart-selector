import { shallowRef } from 'vue'
import { setAPIToken } from '../shared/api/api'

const TOKEN_KEY = 'mss-api-token'

function readStoredToken(): string {
  try {
    return globalThis.localStorage?.getItem(TOKEN_KEY) ?? ''
  } catch {
    return ''
  }
}

export function useAccessSession() {
  const stored = readStoredToken()
  const access = shallowRef(stored.length === 0)
  const token = shallowRef(stored)
  if (stored) setAPIToken(stored)
  function applyToken() {
    const value = token.value.trim()
    token.value = value
    setAPIToken(value)
    try {
      globalThis.localStorage?.setItem(TOKEN_KEY, value)
    } catch {
      /* Storage can be disabled; the token still works for this tab. */
    }
    access.value = false
  }
  function signOut() {
    token.value = ''
    setAPIToken('')
    try {
      globalThis.localStorage?.removeItem(TOKEN_KEY)
    } catch {
      /* Storage can be disabled. */
    }
    access.value = true
  }
  return { access, token, applyToken, signOut }
}
