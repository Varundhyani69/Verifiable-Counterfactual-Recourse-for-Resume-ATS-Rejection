import { createContext, useContext } from 'react'
import type { AnalysisResponse } from './types/analysis'
import type { RecourseAcceptResponse, RecourseGenerateResponse } from './types/recourse'

export interface SessionScoringConfig {
  threshold: number
  skillOverlapWeight: number
  sbertWeight: number
}

export interface Session {
  resumeId?: string
  candidateId?: string
  jobDescriptionId?: string
  resumeVersionId?: string
  recourseId?: string
  scoringConfig?: SessionScoringConfig
  analysisResult?: AnalysisResponse
  recourseResult?: RecourseGenerateResponse
  acceptedVersion?: RecourseAcceptResponse
}

export interface SessionContextValue {
  session: Session
  setSession: (patch: Partial<Session>) => void
  clearSession: () => void
}

export const SessionContext = createContext<SessionContextValue>({
  session: {},
  setSession: () => {},
  clearSession: () => {},
})

export function useSession() {
  return useContext(SessionContext)
}
