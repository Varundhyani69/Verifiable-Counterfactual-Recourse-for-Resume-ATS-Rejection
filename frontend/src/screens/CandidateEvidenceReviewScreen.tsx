import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { useSession } from '../sessionContext'
import { getEvidence, patchFact } from '../api/candidates'
import { getJobDescription } from '../api/job_descriptions'
import { runAnalysis } from '../api/analysis'
import { queryKeys } from '../queryKeys'
import { LoadingSpinner } from '../components/LoadingSpinner'
import { ErrorBanner } from '../components/ErrorBanner'
import {
  buildEvidenceBankSummary,
  getFactGuidance,
  type FactGuidance,
} from '../utils/evidenceGuidance'
import type { CandidateFactResponse } from '../types/candidate'
import type { JobRequirementItem } from '../types/resume'
import styles from './CandidateEvidenceReviewScreen.module.css'

const VERIFICATION_OPTIONS = [
  'Supported',
  'Partially Supported',
  'Unsupported',
  'Needs Confirmation',
]

const BULK_STATUS_OPTIONS: Array<{ status: string; label: string; hint: string }> = [
  { status: 'Supported', label: 'Support All', hint: 'Verify and use for edits' },
  { status: 'Partially Supported', label: 'Partially Support All', hint: 'Usable with confirmation' },
  { status: 'Unsupported', label: 'Unsupported All', hint: 'Exclude all from edits' },
  { status: 'Needs Confirmation', label: 'Needs Confirmation (All)', hint: 'Reset to unreviewed' },
]

const CLAIM_TYPES = [
  'all',
  'skill',
  'responsibility',
  'experience',
  'achievement',
  'project',
  'certification',
] as const

function claimTypeBadgeClass(claimType: string): string {
  const map: Record<string, string> = {
    skill: styles.badgeSkill,
    project: styles.badgeProject,
    responsibility: styles.badgeResponsibility,
    certification: styles.badgeCertification,
    experience: styles.badgeExperience,
    achievement: styles.badgeAchievement,
  }
  return map[claimType] ?? ''
}

function statusBadgeClass(status: string): string {
  if (status === 'Supported') return styles.statusSupported
  if (status === 'Partially Supported') return styles.statusPartially
  if (status === 'Unsupported') return styles.statusUnsupported
  return styles.statusNeeds
}

function impactBadgeClass(tone: FactGuidance['impactTone']): string {
  if (tone === 'high') return styles.impactHigh
  if (tone === 'ready') return styles.impactReady
  if (tone === 'caution') return styles.impactCaution
  if (tone === 'excluded') return styles.impactExcluded
  return styles.impactNeutral
}

function FactCard({
  fact,
  candidateId,
  requirements,
}: {
  fact: CandidateFactResponse
  candidateId: string
  requirements: JobRequirementItem[]
}) {
  const queryClient = useQueryClient()
  const [showOriginal, setShowOriginal] = useState(false)
  const [editText, setEditText] = useState(fact.claim_text)
  const [editStatus, setEditStatus] = useState(fact.verification_status)
  const [savedFlag, setSavedFlag] = useState(false)

  const guidance = getFactGuidance(fact, requirements)

  const patchMutation = useMutation({
    mutationFn: (override?: { claim_text?: string; verification_status?: string }) =>
      patchFact(candidateId, fact.id, {
        claim_text: override?.claim_text ?? editText,
        verification_status: override?.verification_status ?? editStatus,
      }),
    onSuccess: updated => {
      setEditStatus(updated.verification_status)
      setEditText(updated.claim_text)
      setSavedFlag(true)
      setTimeout(() => setSavedFlag(false), 2000)
      void queryClient.invalidateQueries({ queryKey: queryKeys.evidence(candidateId) })
    },
  })

  return (
    <div className={styles.card}>
      <div className={styles.cardTop}>
        <div className={styles.badgeGroup}>
          <span className={`${styles.badge} ${claimTypeBadgeClass(fact.claim_type)}`}>
            {fact.claim_type}
          </span>
          <span className={`${styles.badge} ${statusBadgeClass(fact.verification_status)}`}>
            {fact.verification_status}
          </span>
          <span className={`${styles.badge} ${impactBadgeClass(guidance.impactTone)}`}>
            {guidance.impactLabel}
          </span>
        </div>
        <button
          type="button"
          className={styles.toggleBtn}
          onClick={() => setShowOriginal(s => !s)}
        >
          {showOriginal ? 'Hide original' : 'Show original'}
        </button>
      </div>

      <p className={styles.claimText}>{fact.claim_text}</p>

      <div className={styles.guidanceNote} data-testid={`guidance-${fact.id}`}>
        <div className={styles.guidanceLine}>
          <strong>Why it matters:</strong> {guidance.explanation}
        </div>
        <div className={styles.guidanceLine}>
          <strong>What to do:</strong> {guidance.recommendation}
        </div>
        <div className={styles.quickActions}>
          {fact.verification_status !== 'Supported' && (
            <button
              type="button"
              className={styles.quickConfirmBtn}
              disabled={patchMutation.isPending}
              onClick={() =>
                patchMutation.mutate({
                  claim_text: editText,
                  verification_status: 'Supported',
                })
              }
            >
              Confirm Supported
            </button>
          )}
          {fact.verification_status !== 'Unsupported' && (
            <button
              type="button"
              className={styles.quickRejectBtn}
              disabled={patchMutation.isPending}
              onClick={() =>
                patchMutation.mutate({
                  claim_text: editText,
                  verification_status: 'Unsupported',
                })
              }
            >
              Mark Unsupported
            </button>
          )}
        </div>
      </div>

      {showOriginal && (
        <div className={styles.originalText}>
          <strong>Original:</strong> {fact.original_claim_text}
        </div>
      )}

      <div className={styles.editForm}>
        <input
          id={`claim-${fact.id}`}
          name="claim_text"
          type="text"
          aria-label="Edit claim text"
          value={editText}
          onChange={e => setEditText(e.target.value)}
        />
        <select
          id={`status-${fact.id}`}
          name="verification_status"
          aria-label="Verification status"
          value={editStatus}
          onChange={e => setEditStatus(e.target.value)}
        >
          {VERIFICATION_OPTIONS.map(opt => (
            <option key={opt} value={opt}>{opt}</option>
          ))}
        </select>
        <button
          type="button"
          className={styles.saveBtn}
          onClick={() => patchMutation.mutate(undefined)}
          disabled={patchMutation.isPending}
        >
          Save
        </button>
        {savedFlag && <span className={styles.savedTag}>Saved</span>}
      </div>

      {patchMutation.isError && (
        <ErrorBanner message={(patchMutation.error as Error).message} />
      )}
    </div>
  )
}

export function CandidateEvidenceReviewScreen() {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { session, setSession } = useSession()
  const candidateId = session.candidateId
  const [typeFilter, setTypeFilter] = useState<(typeof CLAIM_TYPES)[number]>('all')
  const [bulkMenuOpen, setBulkMenuOpen] = useState(false)
  const [bulkMessage, setBulkMessage] = useState<string | null>(null)
  const bulkWrapRef = useRef<HTMLDivElement | null>(null)

  useEffect(() => {
    if (!bulkMenuOpen) return
    function handleOutside(e: MouseEvent) {
      if (bulkWrapRef.current && !bulkWrapRef.current.contains(e.target as Node)) {
        setBulkMenuOpen(false)
      }
    }
    document.addEventListener('mousedown', handleOutside)
    return () => document.removeEventListener('mousedown', handleOutside)
  }, [bulkMenuOpen])

  const evidenceQuery = useQuery({
    queryKey: queryKeys.evidence(candidateId ?? ''),
    queryFn: () => getEvidence(candidateId!),
    enabled: !!candidateId,
  })

  const jdQuery = useQuery({
    queryKey: ['job-description', session.jobDescriptionId ?? ''],
    queryFn: () => getJobDescription(session.jobDescriptionId!),
    enabled: Boolean(session.jobDescriptionId),
    retry: false,
  })

  const bulkMutation = useMutation({
    mutationFn: async ({
      targetStatus,
      targetFacts,
    }: {
      targetStatus: string
      targetFacts: CandidateFactResponse[]
    }) => {
      if (!candidateId) return 0
      const toUpdate = targetFacts.filter(f => f.verification_status !== targetStatus)
      for (const fact of toUpdate) {
        await patchFact(candidateId, fact.id, { verification_status: targetStatus })
      }
      return toUpdate.length
    },
    onSuccess: (updatedCount, variables) => {
      setBulkMenuOpen(false)
      setBulkMessage(
        updatedCount > 0
          ? `Updated ${updatedCount} fact${updatedCount > 1 ? 's' : ''} to ${variables.targetStatus}.`
          : `All ${variables.targetFacts.length} facts are already ${variables.targetStatus}.`,
      )
      setTimeout(() => setBulkMessage(null), 3000)
      if (candidateId) {
        void queryClient.invalidateQueries({ queryKey: queryKeys.evidence(candidateId) })
      }
    },
  })

  const analysisMutation = useMutation({
    mutationFn: () =>
      runAnalysis(session.resumeId!, session.jobDescriptionId!, {
        threshold: session.scoringConfig?.threshold ?? 0.5,
        skill_overlap_weight: session.scoringConfig?.skillOverlapWeight ?? 0.5,
        sbert_weight: session.scoringConfig?.sbertWeight ?? 0.5,
      }),
    onSuccess: data => {
      setSession({
        resumeVersionId: data.resume_version_id,
        analysisResult: data,
        recourseId: undefined,
        recourseResult: undefined,
        acceptedVersion: undefined,
      })
      navigate('/analysis')
    },
  })

  if (!candidateId) {
    return (
      <ErrorBanner message="Session is missing candidate information. Please start over from the input screen." />
    )
  }

  if (evidenceQuery.isLoading) return <LoadingSpinner />
  if (evidenceQuery.isError) {
    return (
      <ErrorBanner
        message={(evidenceQuery.error as Error).message}
        onRetry={() => evidenceQuery.refetch()}
      />
    )
  }

  const facts = evidenceQuery.data?.facts ?? []
  const requirements = jdQuery.data?.requirements ?? []
  const summaryGuidance = buildEvidenceBankSummary(facts, requirements)
  const filteredFacts =
    typeFilter === 'all' ? facts : facts.filter(f => f.claim_type === typeFilter)
  const supportedCount = facts.filter(f => f.verification_status === 'Supported').length
  const partiallyCount = facts.filter(f => f.verification_status === 'Partially Supported').length
  const needsCount = facts.filter(f => f.verification_status === 'Needs Confirmation').length
  const unsupportedCount = facts.filter(f => f.verification_status === 'Unsupported').length

  return (
    <div className={styles.page}>
      <div className={styles.topBar}>
        <div>
          <h1>Candidate Evidence Review</h1>
          <p className={styles.subtitle}>
            Review and edit the facts extracted from your resume. Only non-Unsupported facts can anchor recourse edits.
          </p>
        </div>
        <div className={styles.topActions}>
          <Link to="/input" className={styles.backLink}>
            ← Back to Input
          </Link>
          <button
            type="button"
            className={styles.continueBtn}
            onClick={() => analysisMutation.mutate()}
            disabled={analysisMutation.isPending}
          >
            {analysisMutation.isPending ? 'Scoring Resume...' : 'Continue to Analysis'}
          </button>
        </div>
      </div>

      {facts.length > 0 && (
        <div className={styles.summaryStrip}>
          <span className={styles.summaryPill}>{facts.length} Extracted Facts</span>
          <span className={`${styles.badge} ${styles.statusSupported}`}>{supportedCount} Supported</span>
          {partiallyCount > 0 && (
            <span className={`${styles.badge} ${styles.statusPartially}`}>{partiallyCount} Partially Supported</span>
          )}
          <span className={`${styles.badge} ${styles.statusNeeds}`}>{needsCount} Needs Confirmation</span>
          {unsupportedCount > 0 && (
            <span className={`${styles.badge} ${styles.statusUnsupported}`}>{unsupportedCount} Unsupported</span>
          )}

          <div className={styles.filterPills} role="group" aria-label="Filter facts by claim type">
            {CLAIM_TYPES.map(ct => (
              <button
                key={ct}
                type="button"
                className={`${styles.filterPill} ${typeFilter === ct ? styles.filterPillActive : ''}`}
                onClick={() => setTypeFilter(ct)}
              >
                {ct === 'all' ? 'All' : ct}
              </button>
            ))}
          </div>

          {filteredFacts.length > 0 && (
            <div className={styles.bulkControl} ref={bulkWrapRef}>
              <div className={styles.splitBtnGroup}>
                <button
                  type="button"
                  className={styles.splitMainBtn}
                  disabled={bulkMutation.isPending}
                  onClick={() =>
                    bulkMutation.mutate({
                      targetStatus: 'Supported',
                      targetFacts: filteredFacts,
                    })
                  }
                >
                  {bulkMutation.isPending
                    ? 'Updating...'
                    : `Support All (${filteredFacts.length})`}
                </button>
                <button
                  type="button"
                  className={styles.splitToggleBtn}
                  aria-label="More bulk status options"
                  aria-expanded={bulkMenuOpen}
                  aria-haspopup="menu"
                  disabled={bulkMutation.isPending}
                  onClick={() => setBulkMenuOpen(o => !o)}
                >
                  ▾
                </button>
              </div>
              {bulkMenuOpen && (
                <div className={styles.splitMenu} role="menu" aria-label="Bulk status options">
                  {BULK_STATUS_OPTIONS.map(opt => (
                    <button
                      key={opt.status}
                      type="button"
                      role="menuitem"
                      aria-label={opt.label}
                      className={styles.splitMenuItem}
                      onClick={() =>
                        bulkMutation.mutate({
                          targetStatus: opt.status,
                          targetFacts: filteredFacts,
                        })
                      }
                    >
                      <span className={styles.splitMenuLabel}>{opt.label}</span>
                      <span className={styles.splitMenuHint}>{opt.hint}</span>
                    </button>
                  ))}
                </div>
              )}
              {bulkMessage && <span className={styles.savedTag}>{bulkMessage}</span>}
            </div>
          )}
        </div>
      )}

      {bulkMutation.isError && (
        <ErrorBanner message={(bulkMutation.error as Error).message} />
      )}

      {facts.length > 0 && (
        <section className={styles.guidanceCard} aria-label="Evidence review guide">
          <div className={styles.guidanceHeader}>
            <h2>{summaryGuidance.headline}</h2>
            {summaryGuidance.highPriorityCount > 0 && (
              <span className={`${styles.badge} ${styles.impactHigh}`}>
                {summaryGuidance.highPriorityCount} JD Match{summaryGuidance.highPriorityCount > 1 ? 'es' : ''} To Confirm
              </span>
            )}
          </div>
          <ul className={styles.guidanceList}>
            {summaryGuidance.actionSteps.map((step, idx) => (
              <li key={idx}>{step}</li>
            ))}
          </ul>
          <div className={styles.legendRow}>
            <span>
              <strong>Supported:</strong> Anchors strong edits
            </span>
            <span>
              <strong>Partially Supported:</strong> Usable, asks confirmation
            </span>
            <span>
              <strong>Needs Confirmation:</strong> Auto-extracted, review recommended
            </span>
            <span>
              <strong>Unsupported:</strong> Never used for edits
            </span>
          </div>
          {(summaryGuidance.coveredJdSkills.length > 0 ||
            summaryGuidance.needsConfirmJdSkills.length > 0 ||
            summaryGuidance.missingJdSkills.length > 0) && (
            <div className={styles.jdCoverage}>
              {summaryGuidance.coveredJdSkills.length > 0 && (
                <span className={`${styles.badge} ${styles.statusSupported}`}>
                  Confirmed JD: {summaryGuidance.coveredJdSkills.join(', ')}
                </span>
              )}
              {summaryGuidance.needsConfirmJdSkills.length > 0 && (
                <span className={`${styles.badge} ${styles.statusNeeds}`}>
                  Confirm in Resume: {summaryGuidance.needsConfirmJdSkills.join(', ')}
                </span>
              )}
              {summaryGuidance.missingJdSkills.length > 0 && (
                <span className={`${styles.badge} ${styles.impactExcluded}`}>
                  Missing from Resume: {summaryGuidance.missingJdSkills.join(', ')}
                </span>
              )}
            </div>
          )}
        </section>
      )}

      {facts.length === 0 && <p>No facts extracted from this resume.</p>}
      {facts.length > 0 && filteredFacts.length === 0 && (
        <p style={{ color: 'var(--text-muted)' }}>No facts match the selected &ldquo;{typeFilter}&rdquo; filter.</p>
      )}

      <div className={styles.factsList}>
        {filteredFacts.map(fact => (
          <FactCard
            key={`${fact.id}:${fact.verification_status}`}
            fact={fact}
            candidateId={candidateId}
            requirements={requirements}
          />
        ))}
      </div>

      {analysisMutation.isError && (
        <ErrorBanner message={(analysisMutation.error as Error).message} />
      )}

      {analysisMutation.isPending && <LoadingSpinner />}
    </div>
  )
}
