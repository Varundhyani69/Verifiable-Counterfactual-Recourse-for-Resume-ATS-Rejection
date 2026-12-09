import { apiRequest } from './client'
import type {
  ExperimentFilters,
  ExperimentReportResponse,
  ExperimentRunCreate,
  ExperimentRunResponse,
  PaginatedExperimentsResponse,
} from '../types/experiment'

export async function createExperiment(payload: ExperimentRunCreate): Promise<ExperimentRunResponse> {
  return apiRequest<ExperimentRunResponse>('/api/experiments', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function getExperiment(id: string): Promise<ExperimentRunResponse> {
  return apiRequest<ExperimentRunResponse>(`/api/experiments/${id}`)
}

export async function listExperiments(
  filters: ExperimentFilters = {},
): Promise<PaginatedExperimentsResponse> {
  const params = new URLSearchParams()
  if (filters.baseline_method) params.set('baseline_method', filters.baseline_method)
  if (filters.start_date) params.set('start_date', filters.start_date)
  if (filters.end_date) params.set('end_date', filters.end_date)
  if (filters.threshold) params.set('threshold', filters.threshold)
  if (filters.model_name) params.set('model_name', filters.model_name)
  if (filters.page) params.set('page', String(filters.page))
  if (filters.page_size) params.set('page_size', String(filters.page_size))
  const qs = params.toString()
  return apiRequest<PaginatedExperimentsResponse>(`/api/experiments${qs ? `?${qs}` : ''}`)
}

export async function getExperimentReport(id: string): Promise<ExperimentReportResponse> {
  return apiRequest<ExperimentReportResponse>(`/api/experiments/${id}/report`)
}
