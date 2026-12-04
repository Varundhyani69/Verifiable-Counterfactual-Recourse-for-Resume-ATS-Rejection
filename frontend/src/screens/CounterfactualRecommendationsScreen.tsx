import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useMutation } from '@tanstack/react-query'
import { useSession } from '../sessionContext'
import { acceptRecourse } from '../api/recourse'
import { ExplanationCard } from '../components/ExplanationCard'
import { ErrorBanner } from '../components/ErrorBanner'
import type { ExplanationCardResponse, ProposedEditResponse } from '../types/recourse'
import styles from './CounterfactualRecommendationsScreen.module.css'

type AnyEdit = ExplanationCardResponse | ProposedEditResponse

function normalizeEdit(edit: AnyEdit, fallbackPrefix = 'edit', idx = 0): ExplanationCardResponse {
  const resolvedId =
    ('edit_id' in edit && edit.edit_id) ||
    ('id' in edit && edit.id) ||
    `${fallbackPrefix}-${idx}`
  return {
    ...edit,
    edit_id: resolvedId,
  }
}

export function CounterfactualRecommendationsScreen() {
  const navigate = useNavigate()
  const { session, setSession } = useSession()
  const recourseResult = session.recourseResult

  const isInfeasible = recourseResult?.status === 'infeasible'
  const rawAccepted = recourseResult?.accepted_edits ?? []
  const rawPartial = recourseResult?.partial_result?.edits ?? []
  const [acceptedEdits, setAcceptedEdits] = useState<ExplanationCardResponse[]>(() =>
    rawAccepted.map((e, i) => normalizeEdit(e, 'edit', i)),
  )
  const [partialEdits, setPartialEdits] = useState<ExplanationCardResponse[]>(() =>
    rawPartial.map((e, i) => normalizeEdit(e, 'partial', i)),
  )

  const threshold = session.scoringConfig?.threshold ?? session.analysisResult?.score_breakdown.threshold ?? 0.5
  const skillOverlapWeight =
    session.scoringConfig?.skillOverlapWeight ??
    session.analysisResult?.score_breakdown.weights?.skill_overlap ??
    0.5
  const sbertWeight =
    session.scoringConfig?.sbertWeight ??
    session.analysisResult?.score_breakdown.weights?.sbert ??
    0.5
  const baseScore = session.analysisResult?.score_breakdown.total_score ?? 0

  const activeEdits = isInfeasible && acceptedEdits.length === 0 ? partialEdits : acceptedEdits

  const acceptMutation = useMutation({
    mutationFn: async () => {
      if (!session.resumeVersionId) {
        return null
      }
      const editIds = activeEdits
        .filter(e => e.verification_status !== 'Unsupported')
        .map(e => e.edit_id)
      return acceptRecourse(
        session.resumeVersionId,
        editIds,
        session.jobDescriptionId,
        threshold,
        skillOverlapWeight,
        sbertWeight,
      )
    },
    onSuccess: data => {
      const appliedEdits = activeEdits.filter(e => e.verification_status !== 'Unsupported')
      const appliedCost = appliedEdits.reduce((sum, e) => sum + (e.edit_cost ?? 0), 0)
      const updatedRecourse = recourseResult
        ? {
            ...recourseResult,
            accepted_edits: appliedEdits,
            total_edit_cost: appliedCost,
          }
        : undefined
      setSession({
        ...(data ? { acceptedVersion: data } : {}),
        ...(updatedRecourse ? { recourseResult: updatedRecourse } : {}),
      })
      navigate('/comparison')
    },
    onError: () => {
      navigate('/comparison')
    },
  })

  if (!recourseResult) {
    return <ErrorBanner message="No recourse result found. Please go back to Analysis." />
  }

  const totalEditCost =
    isInfeasible && acceptedEdits.length === 0 && recourseResult.partial_result
      ? recourseResult.partial_result.total_edit_cost
      : acceptedEdits.reduce((s, e) => s + (e.edit_cost ?? 0), 0)

  const projectedScore =
    isInfeasible && acceptedEdits.length === 0 && recourseResult.partial_result
      ? recourseResult.partial_result.projected_score
      : recourseResult.projected_score !== undefined &&
          recourseResult.projected_score !== null &&
          acceptedEdits.length === (recourseResult.accepted_edits?.length ?? 0)
        ? recourseResult.projected_score
        : Math.min(
            1,
            Math.max(0, baseScore + acceptedEdits.reduce((s, e) => s + (e.score_contribution ?? 0), 0)),
          )

  const projectedDecision = projectedScore >= threshold ? 'pass' : 'fail'
  const supported = activeEdits.filter(
    e => e.verification_status === 'Supported' || e.verification_status === 'Partially Supported',
  ).length
  const groundingRate = activeEdits.length > 0 ? supported / activeEdits.length : 0

  function handleConfirm(editId: string) {
    const updater = (prev: ExplanationCardResponse[]) =>
      prev.map(e =>
        e.edit_id === editId || e.id === editId
          ? { ...e, verification_status: 'Supported', can_confirm: false, can_reject: false }
          : e,
      )
    setAcceptedEdits(updater)
    setPartialEdits(updater)
  }

  function handleReject(editId: string) {
    const remover = (prev: ExplanationCardResponse[]) =>
      prev.filter(e => e.edit_id !== editId && e.id !== editId)
    setAcceptedEdits(remover)
    setPartialEdits(remover)
  }

  return (
    <div className={styles.page}>
      <div className={styles.topBar}>
        <div>
          <h1>Counterfactual Recommendations</h1>
          <p className={styles.subtitle}>
            Minimal, evidence-grounded edits selected by the optimizer without inventing unverified claims.
          </p>
        </div>
        <div style={{ display: 'flex', gap: '0.6rem', flexWrap: 'wrap', alignItems: 'center' }}>
          <Link to="/analysis" className={styles.secondaryBtn}>
            ← Back to Analysis
          </Link>
          <button
            type="button"
            className={styles.acceptBtn}
            onClick={() => acceptMutation.mutate()}
            disabled={acceptMutation.isPending}
          >
            {acceptMutation.isPending ? 'Generating Resume...' : 'Accept & Generate Resume'}
          </button>
        </div>
      </div>

      {recourseResult.summary && (
        <div className={styles.summaryBanner}>{recourseResult.summary}</div>
      )}

      {isInfeasible && (
        <ErrorBanner
          message={`Truth-constrained threshold notice (${recourseResult.reason ?? 'infeasible'}): ${recourseResult.detail ?? ''} Applying the partial verified improvements below keeps all claims honest without fabricating missing qualifications.`}
        />
      )}

      <div className={styles.metricsPanel}>
        <div className={styles.metricItem}>
          <div className={styles.metricValue}>{totalEditCost.toFixed(2)}</div>
          <div className={styles.metricLabel}>Total Edit Cost</div>
        </div>
        <div className={styles.metricItem}>
          <div className={styles.metricValue}>{Math.round(projectedScore * 100)}%</div>
          <div className={styles.metricLabel}>Projected Score</div>
        </div>
        <div className={styles.metricItem}>
          <div
            className={styles.metricValue}
            style={{ color: projectedDecision === 'pass' ? 'var(--success)' : 'var(--danger)' }}
          >
            {projectedDecision.toUpperCase()}
          </div>
          <div className={styles.metricLabel}>Projected Decision</div>
        </div>
        <div className={styles.metricItem}>
          <div className={styles.metricValue}>{Math.round(groundingRate * 100)}%</div>
          <div className={styles.metricLabel}>Grounding Rate</div>
        </div>
      </div>

      {acceptedEdits.length === 0 && !isInfeasible && (
        <p>No accepted edits to display.</p>
      )}

      {acceptedEdits.length > 0 && (
        <div className={styles.cardsList}>
          {acceptedEdits.map(edit => (
            <ExplanationCard
              key={edit.edit_id}
              edit={edit}
              onConfirm={handleConfirm}
              onReject={handleReject}
            />
          ))}
        </div>
      )}

      {isInfeasible && partialEdits.length > 0 && (
        <div className={styles.partialSection}>
          <h2>Partial Verified Edits ({partialEdits.length})</h2>
          <div className={styles.cardsList}>
            {partialEdits.map(edit => (
              <ExplanationCard
                key={edit.edit_id}
                edit={edit}
                onConfirm={handleConfirm}
                onReject={handleReject}
              />
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
