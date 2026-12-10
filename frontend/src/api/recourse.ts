import { apiRequest } from './client'
import type {
  RecourseGenerateResponse,
  RecourseAcceptResponse,
  VerifyResponse,
  EditStatusUpdateResponse,
} from '../types/recourse'

export async function generateRecourse(
  resumeVersionId: string,
  jobDescriptionId: string,
  threshold = 0.5,
  skillOverlapWeight = 0.5,
  sbertWeight = 0.5,
): Promise<RecourseGenerateResponse> {
  return apiRequest<RecourseGenerateResponse>('/api/recourse/generate', {
    method: 'POST',
    body: JSON.stringify({
      resume_version_id: resumeVersionId,
      job_description_id: jobDescriptionId,
      optimization_config: {
        levenshtein_weight: 0.25,
        changed_statements_weight: 0.25,
        semantic_change_weight: 0.25,
        moved_sections_weight: 0.25,
        threshold,
        skill_overlap_weight: skillOverlapWeight,
        sbert_weight: sbertWeight,
      },
    }),
  })
}

export interface LlmStatusResponse {
  enabled: boolean
  provider: string
  model: string | null
  available: boolean
  configuration_error: string | null
  disclosure: string
}

export async function fetchLlmStatus(): Promise<LlmStatusResponse> {
  return apiRequest<LlmStatusResponse>('/api/llm/status')
}

export async function verifyRecourse(
  resumeVersionId: string,
  recourseRunId?: string,
): Promise<VerifyResponse> {
  const query = recourseRunId ? `?recourse_run_id=${encodeURIComponent(recourseRunId)}` : ''
  return apiRequest<VerifyResponse>(`/api/recourse/${resumeVersionId}/verify${query}`, {
    method: 'POST',
  })
}

export async function updateEditStatus(
  editId: string,
  action: 'confirm' | 'reject',
): Promise<EditStatusUpdateResponse> {
  return apiRequest<EditStatusUpdateResponse>(`/api/recourse/edits/${editId}/status`, {
    method: 'PATCH',
    body: JSON.stringify({ action }),
  })
}

export async function acceptRecourse(
  resumeVersionId: string,
  editIds: string[],
  jobDescriptionId?: string,
  threshold = 0.5,
  skillOverlapWeight = 0.5,
  sbertWeight = 0.5,
  recourseRunId?: string,
  allowPartiallySupported = false,
): Promise<RecourseAcceptResponse> {
  return apiRequest<RecourseAcceptResponse>(`/api/recourse/${resumeVersionId}/accept`, {
    method: 'POST',
    body: JSON.stringify({
      edit_ids: editIds,
      recourse_run_id: recourseRunId ?? null,
      allow_partially_supported: allowPartiallySupported,
      job_description_id: jobDescriptionId ?? null,
      threshold,
      skill_overlap_weight: skillOverlapWeight,
      sbert_weight: sbertWeight,
      log_experiment: Boolean(jobDescriptionId),
    }),
  })
}
