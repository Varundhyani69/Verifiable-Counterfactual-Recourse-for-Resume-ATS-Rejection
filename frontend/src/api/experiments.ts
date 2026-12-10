import { apiRequest } from './client'
import type { ExperimentRunCreate, ExperimentRunResponse } from '../types/experiment'

export interface ExperimentListFilters {
  baseline_method?: string
  start_date?: string
  end_date?: string
  threshold?: number
  model_name?: string
  page?: number
  page_size?: number
}

export interface ExperimentRunSummary {
  id: string
  baseline_method: string
  original_score: number
  final_score: number
  decision_flipped: boolean
  created_at: string
  threshold?: number
  total_edit_cost?: number
  model_configuration?: Record<string, unknown> | null
  token_usage?: Record<string, number> | null
  estimated_cost_usd?: number | null
  duration_ms?: number | null
  status?: string
  grounding_metrics?: {
    evidence_grounding_rate?: number
    unsupported_claim_rate?: number
    original_fact_preservation_rate?: number
  }
}

export interface ExperimentListResponse {
  items: ExperimentRunSummary[]
  total: number
  page: number
  page_size: number
  message?: string | null
}

export interface ExperimentReportResponse {
  run: ExperimentRunResponse
  all_edits: Array<{
    id: string
    edit_type: string
    original_text: string
    proposed_text: string
    verification_status: string
    edit_cost: number
  }>
}

export async function createExperiment(payload: ExperimentRunCreate): Promise<ExperimentRunResponse> {
  return apiRequest<ExperimentRunResponse>('/api/experiments', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function getExperiment(id: string): Promise<ExperimentRunResponse> {
  return apiRequest<ExperimentRunResponse>(`/api/experiments/${id}`)
}

export async function listExperiments(filters: ExperimentListFilters = {}): Promise<ExperimentListResponse> {
  const params = new URLSearchParams()
  if (filters.page !== undefined) params.set('page', String(filters.page))
  if (filters.page_size !== undefined) params.set('page_size', String(filters.page_size))
  if (filters.baseline_method && filters.baseline_method !== 'all') {
    params.set('baseline_method', filters.baseline_method)
  }
  if (filters.start_date) params.set('start_date', filters.start_date)
  if (filters.end_date) params.set('end_date', filters.end_date)
  if (filters.threshold !== undefined) params.set('threshold', String(filters.threshold))
  if (filters.model_name) params.set('model_name', filters.model_name)

  const qs = params.toString()
  return apiRequest<ExperimentListResponse>(`/api/experiments${qs ? `?${qs}` : ''}`)
}

export async function getExperimentReport(id: string): Promise<ExperimentReportResponse> {
  return apiRequest<ExperimentReportResponse>(`/api/experiments/${id}/report`)
}

export async function runBaselineComparisons(payload: {
  resume_id?: string
  job_description_id?: string
  threshold?: number
} = {}): Promise<{ created_count: number; runs: ExperimentRunResponse[] }> {
  return apiRequest<{ created_count: number; runs: ExperimentRunResponse[] }>(
    '/api/experiments/run-baselines',
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
  )
}
