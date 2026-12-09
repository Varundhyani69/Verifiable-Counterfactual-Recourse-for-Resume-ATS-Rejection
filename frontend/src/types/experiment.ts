export interface GroundingMetrics {
  evidence_grounding_rate: number
  unsupported_claim_rate: number
  original_fact_preservation_rate: number
}

export interface ExperimentRunCreate {
  resume_id: string
  job_description_id: string
  model_configuration: Record<string, unknown>
  baseline_method: string
  original_score: number
  final_score: number
  threshold: number
  decision_flipped: boolean
  total_edit_cost: number
  grounding_metrics: GroundingMetrics
  random_seed?: number | null
  edit_ids?: string[]
}

export interface ExperimentRunResponse {
  id: string
  resume_id: string
  job_description_id: string
  model_configuration: Record<string, unknown>
  baseline_method: string
  original_score: number
  final_score: number
  threshold: number
  decision_flipped: boolean
  total_edit_cost: number
  grounding_metrics: Record<string, number>
  random_seed: number | null
  created_at: string
}

export interface ExperimentRunSummary {
  id: string
  baseline_method: string
  original_score: number
  final_score: number
  decision_flipped: boolean
  created_at: string
}

export interface PaginatedExperimentsResponse {
  items: ExperimentRunSummary[]
  total: number
  page: number
  page_size: number
}

export interface ProposedEditSummary {
  id: string
  edit_type: string
  original_text: string
  proposed_text: string
  verification_status: string
  edit_cost: number
}

export interface ExperimentReportResponse {
  run: ExperimentRunResponse
  all_edits: ProposedEditSummary[]
}

export interface ExperimentFilters {
  baseline_method?: string
  start_date?: string
  end_date?: string
  threshold?: string
  model_name?: string
  page?: number
  page_size?: number
}
