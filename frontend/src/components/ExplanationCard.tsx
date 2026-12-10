import { useMutation } from '@tanstack/react-query'
import { updateEditStatus } from '../api/recourse'
import type { ExplanationCardResponse } from '../types/recourse'
import styles from './ExplanationCard.module.css'

interface Props {
  edit: ExplanationCardResponse
  onConfirm: (editId: string) => void
  onReject: (editId: string) => void
  selected?: boolean
  selectionDisabled?: boolean
  onToggleSelect?: (editId: string) => void
}

function statusBadgeClass(status: string): string {
  if (status === 'Supported') return styles.badgeSupported
  if (status === 'Partially Supported') return styles.badgePartial
  if (status === 'Unsupported') return styles.badgeUnsupported
  return styles.badgeNeeds
}

function formatEditType(raw: string): string {
  const labels: Record<string, string> = {
    normalize_terminology: 'Normalize Terminology',
    rephrase: 'Clarify & Rephrase',
    surface_qualification: 'Surface Qualification',
    reorder: 'Reorder Bullets',
    reorganize_sections: 'Reorganize Sections',
    remove_redundancy: 'Remove Redundancy',
  }
  return labels[raw] ?? raw
}

export function ExplanationCard({
  edit,
  onConfirm,
  onReject,
  selected = true,
  selectionDisabled = false,
  onToggleSelect,
}: Props) {
  const editId = edit.edit_id || (edit as unknown as { id?: string }).id || ''
  const isNeedsConfirmation = edit.verification_status === 'Needs Confirmation'

  const confirmMutation = useMutation({
    mutationFn: () => updateEditStatus(editId, 'confirm'),
    onSuccess: () => onConfirm(editId),
  })

  const rejectMutation = useMutation({
    mutationFn: () => updateEditStatus(editId, 'reject'),
    onSuccess: () => onReject(editId),
  })

  const isActing = confirmMutation.isPending || rejectMutation.isPending

  const evidenceFactIds = edit.evidence_fact_ids || []
  const evidenceItems = evidenceFactIds.map((id, i) => ({
    id,
    text: edit.evidence_claim_texts?.[i] ?? id,
  }))

  const requirementIds = edit.job_requirement_ids || []
  const requirementItems = requirementIds.map((id, i) => ({
    id,
    text: edit.requirement_texts?.[i] ?? id,
  }))

  const scoreContrib = edit.score_contribution ?? 0
  const editCost = edit.edit_cost ?? 0
  const proseDesc = edit.prose_description || 'Proposed edit to improve ATS score alignment.'
  const atsReason = edit.ats_improvement_reason || 'Improves matching requirement keywords and semantic relevance.'

  return (
    <div
      className={`${styles.card} ${isNeedsConfirmation ? styles.cardNeedsConfirmation : ''}`}
      data-testid="explanation-card"
    >
      <div className={styles.cardHeader}>
        <div className={styles.badgeGroup}>
          {onToggleSelect && (
            <input
              type="checkbox"
              checked={selected}
              disabled={selectionDisabled}
              onChange={() => onToggleSelect(editId)}
              aria-label={`Select edit ${editId}`}
              title={
                selectionDisabled
                  ? 'Confirm or resolve verification status before selecting'
                  : 'Include edit in revised resume'
              }
            />
          )}
          <span className={`${styles.badge} ${statusBadgeClass(edit.verification_status)}`}>
            {edit.verification_status}
          </span>
          <span className={styles.badge}>{formatEditType(edit.edit_type)}</span>
          {edit.entailment_score !== undefined && (
            <span className={styles.entailChip} title={edit.verification_rationale ?? ''}>
              NLI Entailment: {Math.round(edit.entailment_score * 100)}%
            </span>
          )}
        </div>
        <div className={styles.metrics}>
          <span className={styles.metricChip}>+{scoreContrib.toFixed(2)} points</span>
          <span className={styles.metricCostChip}>Cost: {editCost.toFixed(2)}</span>
        </div>
      </div>

      <p className={styles.prose}>{proseDesc}</p>

      <div className={styles.diffBox}>
        <div className={styles.diffBefore}>
          <div className={styles.label}>Original</div>
          <span>{edit.original_text}</span>
        </div>
        <div className={styles.diffAfter}>
          <div className={styles.label}>Proposed</div>
          <span>{edit.proposed_text}</span>
        </div>
      </div>

      <div>
        <div className={styles.label}>Why this helps</div>
        <p style={{ fontSize: '0.9rem' }}>{atsReason}</p>
      </div>

      {evidenceItems.length > 0 && (
        <div>
          <div className={styles.label}>Evidence</div>
          <ul className={styles.list}>
            {evidenceItems.map(item => (
              <li key={item.id}>{item.text}</li>
            ))}
          </ul>
        </div>
      )}

      {requirementItems.length > 0 && (
        <div>
          <div className={styles.label}>Job Requirements</div>
          <ul className={styles.list}>
            {requirementItems.map(item => (
              <li key={item.id}>{item.text}</li>
            ))}
          </ul>
        </div>
      )}

      {edit.verification_rationale && (
        <p style={{ fontSize: '0.82rem', color: 'var(--text-muted)', marginTop: '0.35rem' }}>
          <strong>Verification:</strong> {edit.verification_rationale}
          {edit.new_entities && edit.new_entities.length > 0 && (
            <span> · Unseen entities: {edit.new_entities.join(', ')}</span>
          )}
        </p>
      )}

      {isNeedsConfirmation && (
        <div className={styles.actions}>
          <button
            type="button"
            className={styles.confirmBtn}
            onClick={() => confirmMutation.mutate()}
            disabled={isActing}
            aria-label="Confirm"
          >
            Confirm
          </button>
          <button
            type="button"
            className={styles.rejectBtn}
            onClick={() => rejectMutation.mutate()}
            disabled={isActing}
            aria-label="Reject"
          >
            Reject
          </button>
        </div>
      )}
    </div>
  )
}
