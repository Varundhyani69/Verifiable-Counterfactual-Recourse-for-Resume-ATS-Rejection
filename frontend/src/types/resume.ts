export interface ResumeDocumentResponse {
  id: string
  candidate_id: string
  filename: string | null
  document_type: string
  extracted_text: string
  source_spans: Array<Record<string, number | string>>
  created_at: string
}

export interface JobRequirementItem {
  id: string
  requirement_text: string
  requirement_type: string
  importance: 'required' | 'preferred' | string
  extraction_type: string
  normalized_skills: string[]
  source_span: Record<string, number>
}

export interface JobDescriptionResponse {
  id: string
  raw_text: string
  requirements: JobRequirementItem[]
  warning: string | null
  created_at: string
}
