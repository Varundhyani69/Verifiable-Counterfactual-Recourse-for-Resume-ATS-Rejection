import React, { useState, useCallback } from 'react'
import { SessionContext, type Session } from './sessionContext'

const STORAGE_KEY = 'ats_session'

function loadSession(): Session {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    return raw ? (JSON.parse(raw) as Session) : {}
  } catch {
    return {}
  }
}

export function SessionProvider({ children }: { children: React.ReactNode }) {
  const [session, setSessionState] = useState<Session>(loadSession)

  const setSession = useCallback((patch: Partial<Session>) => {
    setSessionState(prev => {
      const next = { ...prev, ...patch }
      localStorage.setItem(STORAGE_KEY, JSON.stringify(next))
      return next
    })
  }, [])

  const clearSession = useCallback(() => {
    localStorage.removeItem(STORAGE_KEY)
    setSessionState({})
  }, [])

  return (
    <SessionContext.Provider value={{ session, setSession, clearSession }}>
      {children}
    </SessionContext.Provider>
  )
}
