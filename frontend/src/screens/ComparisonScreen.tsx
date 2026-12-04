import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import DiffMatchPatch, { DIFF_DELETE, DIFF_INSERT } from 'diff-match-patch'
import { useSession } from '../sessionContext'
import { downloadResumeVersion, getResume } from '../api/resumes'
import { LoadingSpinner } from '../components/LoadingSpinner'
import { ErrorBanner } from '../components/ErrorBanner'
import styles from './ComparisonScreen.module.css'

interface TextEdit {
  original_text?: string
  proposed_text?: string
  edit_type?: string
}

function applyEditsToText(original: string, edits: TextEdit[]): string {
  let updated = original
  for (const edit of edits) {
    const proposed = (edit.proposed_text ?? '').replace(/^\[Highlighted\]\s*/, '')
    if (edit.edit_type === 'reorganize_sections' || proposed.startsWith("Move '")) {
      continue
    }
    if (edit.original_text && updated.includes(edit.original_text)) {
      updated = updated.replace(edit.original_text, proposed)
    } else if (proposed && !updated.includes(proposed)) {
      updated = `${updated}\n${proposed}`
    }
  }
  return updated
}

export function ComparisonScreen() {
  const { session } = useSession()
  const [copied, setCopied] = useState(false)
  const [showDiff, setShowDiff] = useState(true)
  const [downloadError, setDownloadError] = useState<string | null>(null)

  const resumeQuery = useQuery({
    queryKey: ['resume', session.resumeId ?? ''],
    queryFn: () => getResume(session.resumeId!),
    enabled: Boolean(session.resumeId),
  })

  const recourse = session.recourseResult
  const analysis = session.analysisResult
  const acceptedVersion = session.acceptedVersion

  const edits = useMemo(() => {
    const raw =
      recourse?.accepted_edits && recourse.accepted_edits.length > 0
        ? recourse.accepted_edits
        : (recourse?.partial_result?.edits ?? [])
    return raw.filter(
      e => !('verification_status' in e) || e.verification_status !== 'Unsupported',
    )
  }, [recourse])

  const originalText = resumeQuery.data?.extracted_text ?? ''
  const revisedText = useMemo(() => {
    if (acceptedVersion?.content) return acceptedVersion.content
    return originalText ? applyEditsToText(originalText, edits) : ''
  }, [acceptedVersion, originalText, edits])

  const diffs = useMemo(() => {
    if (!originalText || !revisedText) return []
    const dmp = new DiffMatchPatch()
    const raw = dmp.diff_main(originalText, revisedText)
    dmp.diff_cleanupSemantic(raw)
    return raw
  }, [originalText, revisedText])

  if (!recourse && !analysis && !acceptedVersion) {
    return (
      <div className={styles.emptyCard}>
        <h2>No Comparison Session Active</h2>
        <p style={{ color: 'var(--text-muted)', maxWidth: 460 }}>
          Complete a resume analysis and counterfactual recourse run to inspect the side-by-side
          before/after comparison and export your revised resume.
        </p>
        <Link to="/input" className={styles.primaryBtn} style={{ textDecoration: 'none' }}>
          Start New Analysis
        </Link>
      </div>
    )
  }

  const baseScore = analysis?.score_breakdown.total_score ?? 0
  const projectedScore =
    acceptedVersion?.ats_score ??
    recourse?.projected_score ??
    Math.min(1, baseScore + edits.reduce((sum, e) => sum + (e.score_contribution ?? 0), 0))
  const threshold = analysis?.score_breakdown.threshold ?? 0.5
  const projectedPass = projectedScore >= threshold
  const basePct = Math.round(baseScore * 100)
  const projectedPct = Math.round(projectedScore * 100)
  const deltaPct = projectedPct - basePct
  const totalCost = edits.reduce((sum, e) => sum + (e.edit_cost ?? 0), 0)

  async function handleCopy() {
    if (!revisedText) return
    await navigator.clipboard.writeText(revisedText)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }

  async function handleDownload(format: 'txt' | 'pdf') {
    setDownloadError(null)
    try {
      let blob: Blob
      if (acceptedVersion?.resume_version_id) {
        blob = await downloadResumeVersion(acceptedVersion.resume_version_id, format)
      } else {
        if (format === 'pdf') {
          throw new Error('Server-persisted version required for PDF export.')
        }
        blob = new Blob([revisedText], { type: 'text/plain;charset=utf-8' })
      }
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `revised_resume_v${acceptedVersion?.version_number ?? 2}.${format}`
      a.click()
      URL.revokeObjectURL(url)
    } catch (err) {
      setDownloadError((err as Error).message)
    }
  }

  return (
    <div className={styles.page}>
      <div className={styles.topBar}>
        <div>
          <h1>Before &amp; After Comparison</h1>
          <p className={styles.subtitle}>
            Review your counterfactual revised resume alongside the original baseline.
          </p>
        </div>
        <div className={styles.actions}>
          <Link to="/recommendations" className={styles.secondaryBtn}>
            ← Back to Edits
          </Link>
          <button
            type="button"
            className={styles.secondaryBtn}
            onClick={() => setShowDiff(v => !v)}
          >
            {showDiff ? 'Hide Inline Diff' : 'Show Inline Diff'}
          </button>
          <button type="button" className={styles.secondaryBtn} onClick={handleCopy}>
            {copied ? 'Copied!' : 'Copy Revised Text'}
          </button>
          <button type="button" className={styles.secondaryBtn} onClick={() => handleDownload('txt')}>
            Download .txt
          </button>
          <button type="button" className={styles.primaryBtn} onClick={() => handleDownload('pdf')}>
            Download .pdf
          </button>
        </div>
      </div>

      {downloadError && <ErrorBanner message={downloadError} />}

      <div className={styles.kpiGrid}>
        <div className={styles.kpiCard}>
          <div className={styles.kpiValue}>{basePct}%</div>
          <div className={styles.kpiLabel}>Baseline ATS Score</div>
        </div>
        <div className={styles.kpiCard}>
          <div
            className={styles.kpiValue}
            style={{ color: projectedPass ? 'var(--success)' : 'var(--warning)' }}
          >
            {projectedPct}%{' '}
            <span style={{ fontSize: '0.85rem', fontWeight: 700, color: 'var(--success)' }}>
              ({deltaPct >= 0 ? '+' : ''}
              {deltaPct}%)
            </span>
          </div>
          <div className={styles.kpiLabel}>Counterfactual Score</div>
        </div>
        <div className={styles.kpiCard}>
          <div className={styles.kpiValue}>{edits.length}</div>
          <div className={styles.kpiLabel}>Applied Edits</div>
        </div>
        <div className={styles.kpiCard}>
          <div className={styles.kpiValue}>{totalCost.toFixed(2)}</div>
          <div className={styles.kpiLabel}>Total Edit Cost</div>
        </div>
      </div>

      {resumeQuery.isLoading ? (
        <LoadingSpinner />
      ) : (
        <>
          {showDiff && diffs.length > 0 && (
            <section className={styles.pane}>
              <div className={styles.paneHeader}>
                <h3>Highlighted Changes (Diff)</h3>
                <span className={styles.paneBadgeAfter}>
                  v{acceptedVersion?.version_number ?? 2}
                </span>
              </div>
              <pre className={styles.preText}>
                {diffs.map(([op, text], idx) => {
                  if (op === DIFF_INSERT) {
                    return (
                      <ins key={idx} className={styles.diffAdd}>
                        {text}
                      </ins>
                    )
                  }
                  if (op === DIFF_DELETE) {
                    return (
                      <del key={idx} className={styles.diffDel}>
                        {text}
                      </del>
                    )
                  }
                  return <span key={idx}>{text}</span>
                })}
              </pre>
            </section>
          )}

          <div className={styles.compareGrid}>
            <section className={styles.pane}>
              <div className={styles.paneHeader}>
                <h3>Original Resume (v1)</h3>
                <span className={styles.paneBadgeBefore}>
                  {analysis?.decision.toUpperCase() ?? 'BASELINE'}
                </span>
              </div>
              <pre className={styles.preText}>{originalText || 'Original resume text unavailable.'}</pre>
            </section>

            <section className={styles.pane}>
              <div className={styles.paneHeader}>
                <h3>Counterfactual Revised Resume</h3>
                <span className={styles.paneBadgeAfter}>
                  {projectedPass ? 'PASS' : 'IMPROVED'}
                </span>
              </div>
              <pre className={styles.preText}>{revisedText || 'No edits applied.'}</pre>
            </section>
          </div>
        </>
      )}
    </div>
  )
}
