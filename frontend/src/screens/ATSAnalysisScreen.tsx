import { Link, useNavigate } from 'react-router-dom'
import { useMutation } from '@tanstack/react-query'
import { useSession } from '../sessionContext'
import { generateRecourse, verifyRecourse } from '../api/recourse'
import { LoadingSpinner } from '../components/LoadingSpinner'
import { ErrorBanner } from '../components/ErrorBanner'
import styles from './ATSAnalysisScreen.module.css'

export function ATSAnalysisScreen() {
  const navigate = useNavigate()
  const { session, setSession } = useSession()
  const result = session.analysisResult

  const threshold = session.scoringConfig?.threshold ?? result?.score_breakdown.threshold ?? 0.5
  const skillOverlapWeight =
    session.scoringConfig?.skillOverlapWeight ??
    result?.score_breakdown.weights?.skill_overlap ??
    0.5
  const sbertWeight =
    session.scoringConfig?.sbertWeight ??
    result?.score_breakdown.weights?.sbert ??
    0.5

  const recourseMutation = useMutation({
    mutationFn: async () => {
      if (!session.resumeVersionId || !session.jobDescriptionId) {
        throw new Error('Session is missing required IDs. Please go back and re-run the analysis.')
      }
      const generated = await generateRecourse(
        session.resumeVersionId,
        session.jobDescriptionId,
        threshold,
        skillOverlapWeight,
        sbertWeight,
      )
      const editsToVerify =
        generated.accepted_edits && generated.accepted_edits.length > 0
          ? generated.accepted_edits
          : generated.partial_result?.edits
      if (editsToVerify && editsToVerify.length > 0) {
        try {
          const verified = await verifyRecourse(session.resumeVersionId, generated.recourse_id)
          if (verified.verification_reports.length > 0) {
            const byId = new Map(verified.verification_reports.map(r => [r.edit_id, r]))
            const enrich = (edit: (typeof editsToVerify)[number]) => {
              const id = edit.edit_id ?? edit.id
              const report = id ? byId.get(id) : undefined
              if (!report) return edit
              return {
                ...edit,
                verification_status: report.assigned_status,
                can_confirm: report.assigned_status === 'Needs Confirmation',
                can_reject: report.assigned_status === 'Needs Confirmation',
                entailment_score: report.entailment_score,
                verification_rationale: report.rationale,
                new_entities: report.new_entities,
                model_available: report.model_available,
                model_error: report.model_error,
                advisory_notes: report.advisory_notes,
              }
            }
            if (generated.accepted_edits) {
              generated.accepted_edits = generated.accepted_edits.map(enrich)
            }
            if (generated.partial_result?.edits) {
              generated.partial_result.edits = generated.partial_result.edits.map(enrich)
            }
          }
        } catch {
          // Verification failure should not block viewing generated recommendations
        }
      }
      return generated
    },
    onSuccess: data => {
      setSession({
        recourseId: data.recourse_id,
        recourseResult: data,
        acceptedVersion: undefined,
      })
      navigate('/recommendations')
    },
  })

  if (!result) {
    return (
      <ErrorBanner message="No analysis result found. Please go back to Evidence Review." />
    )
  }

  const sb = result.score_breakdown
  const pct = Math.round(sb.total_score * 100)
  const thresholdPct = Math.round(sb.threshold * 100)
  const isPassing = result.decision === 'pass'

  const radius = 60
  const circumference = 2 * Math.PI * radius
  const dashOffset = circumference * (1 - Math.min(1, Math.max(0, sb.total_score)))

  return (
    <div className={styles.page}>
      <div className={styles.header}>
        <h1>ATS Analysis Result</h1>
        <span className={`${styles.decisionBadge} ${isPassing ? styles.decisionPass : styles.decisionFail}`}>
          {result.decision.toUpperCase()}
        </span>
      </div>

      <section className={styles.heroCard}>
        <div className={styles.gaugeWrap}>
          <svg width="152" height="152" className={styles.gaugeSvg} aria-hidden="true">
            <circle cx="76" cy="76" r={radius} className={styles.gaugeTrack} />
            <circle
              cx="76"
              cy="76"
              r={radius}
              className={`${styles.gaugeFill} ${isPassing ? styles.gaugePass : styles.gaugeFail}`}
              strokeDasharray={circumference}
              strokeDashoffset={dashOffset}
            />
          </svg>
          <div className={`${styles.scoreCircle} ${isPassing ? styles.scorePass : styles.scoreFail}`}>
            {pct}%
          </div>
        </div>

        <div className={styles.heroDetails}>
          <h2>
            {isPassing
              ? 'Resume clears the simulated ATS threshold'
              : `Resume is ${Math.max(1, thresholdPct - pct)}% below the ${thresholdPct}% screening threshold`}
          </h2>
          <p>
            {sb.score_summary ||
              'The simulated ATS combines exact/normalized skill token overlap with Sentence-BERT semantic similarity between your resume and the target job description.'}
          </p>
        </div>
      </section>

      <section className={styles.metricsCard}>
        <div className={styles.metricRow}>
          <span className={styles.metricLabel}>Skill Overlap</span>
          <div className={styles.progressBar}>
            <div
              className={styles.progressFill}
              style={{ width: `${Math.round(sb.skill_overlap_score * 100)}%` }}
            />
          </div>
          <span className={styles.metricValue}>{Math.round(sb.skill_overlap_score * 100)}%</span>
        </div>

        <div className={styles.metricRow}>
          <span className={styles.metricLabel}>Semantic Similarity</span>
          <div className={styles.progressBar}>
            <div
              className={styles.progressFill}
              style={{ width: `${Math.round(sb.semantic_similarity_score * 100)}%` }}
            />
          </div>
          <span className={styles.metricValue}>{Math.round(sb.semantic_similarity_score * 100)}%</span>
        </div>

        <div className={styles.metaRow}>
          <span>
            <strong>Weights:</strong> Skill Overlap {Math.round((sb.weights['skill_overlap'] ?? 0) * 100)}%,
            SBERT {Math.round((sb.weights['sbert'] ?? 0) * 100)}%
          </span>
          <span><strong>Threshold:</strong> {thresholdPct}%</span>
        </div>

        {((sb.matched_skills && sb.matched_skills.length > 0) ||
          (sb.missing_skills && sb.missing_skills.length > 0)) && (
          <div className={styles.skillsDiagnostic}>
            {sb.matched_skills && sb.matched_skills.length > 0 && (
              <div className={styles.skillGroup}>
                <span className={styles.skillGroupTitle}>
                  Matched JD Terms ({sb.matched_skills.length})
                </span>
                <div className={styles.skillPills}>
                  {sb.matched_skills.slice(0, 14).map(skill => (
                    <span key={skill} className={styles.skillPillMatched}>
                      ✓ {skill}
                    </span>
                  ))}
                </div>
              </div>
            )}
            {sb.missing_skills && sb.missing_skills.length > 0 && (
              <div className={styles.skillGroup}>
                <span className={styles.skillGroupTitle}>
                  Missing JD Terms ({sb.missing_skills.length})
                </span>
                <div className={styles.skillPills}>
                  {sb.missing_skills.slice(0, 14).map(skill => (
                    <span key={skill} className={styles.skillPillMissing}>
                      {skill}
                    </span>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </section>

      <p className={styles.disclosure}>{result.disclosure}</p>

      {recourseMutation.isError && (
        <ErrorBanner message={(recourseMutation.error as Error).message} />
      )}
      {recourseMutation.isPending && <LoadingSpinner />}

      <div className={styles.actions}>
        <Link to="/evidence" className={styles.backLink}>
          ← Back to Evidence
        </Link>
        <button
          type="button"
          className={styles.generateBtn}
          onClick={() => recourseMutation.mutate()}
          disabled={recourseMutation.isPending}
        >
          {recourseMutation.isPending ? 'Optimizing & Verifying Edits...' : 'Generate Recommendations'}
        </button>
      </div>
    </div>
  )
}
