import { apiRequest } from './client'
import type { AnalysisResponse } from '../types/analysis'

export interface ScoringOptions {
  skill_overlap_weight?: number
  sbert_weight?: number
  threshold?: number
}

export async function runAnalysis(
  resumeId: string,
  jobDescriptionId: string,
  scoring?: ScoringOptions,
): Promise<AnalysisResponse> {
  return apiRequest<AnalysisResponse>('/api/analysis', {
    method: 'POST',
    body: JSON.stringify({
      resume_id: resumeId,
      job_description_id: jobDescriptionId,
      scoring_config: {
        skill_overlap_weight: scoring?.skill_overlap_weight ?? 0.5,
        sbert_weight: scoring?.sbert_weight ?? 0.5,
        threshold: scoring?.threshold ?? 0.5,
      },
    }),
  })
}
