import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { diff_match_patch } from 'diff-match-patch'
import { useSession } from '../session'
import { getResume } from '../api/resumes'
import { acceptRecourse } from '../api/recourse'
import { queryKeys } from '../queryKeys'
import { LoadingSpinner } from '../components/LoadingSpinner'
import { ErrorBanner } from '../components/ErrorBanner'
import styles from './ComparisonScreen.module.css'

interface SentenceSegment {
  op: -1 | 0 | 1
  text: string
}

function computeSentenceDiff(baseline: string, revised: string): SentenceSegment[] {
  const splitSentences = (input: string) =>
    input
      .split(/(?<=[.!?])\s+/)
      .map(s => s.trim())
      .filter(Boolean)

  const baseSentences = splitSentences(baseline)
  const revSentences = splitSentences(revised)

  const lineToToken = new Map<string, string>()
  const tokenToLine: string[] = []

  const encode = (sentences: string[]) =>
    sentences
      .map(s => {
        let tok = lineToToken.get(s)
        if (!tok) {
          tok = String.fromCharCode(0xe000 + tokenToLine.length)
          lineToToken.set(s, tok)
          tokenToLine.push(s)
        }
        return tok
      })
      .join('')

  const dmp = new diff_match_patch()
  const diffs = dmp.diff_main(encode(baseSentences), encode(revSentences), false)

  const segments: SentenceSegment[] = []
  for (const [op, chars] of diffs) {
    const texts: string[] = []
    for (const ch of chars) {
      const idx = ch.charCodeAt(0) - 0xe000
      if (idx >= 0 && idx < tokenToLine.length) {
        texts.push(tokenToLine[idx])
      }
    }
    if (texts.length > 0) {
      segments.push({ op, text: texts.join(' ') })
    }
  }
  return segments
}

export function ComparisonScreen() {
  const { session, setSession } = useSession()
  const [downloadError, setDownloadError] = useState<string | null>(null)
  const [downloadingFormat, setDownloadingFormat] = useState<'txt' | 'pdf' | null>(null)

  const resumeQuery = useQuery({
    queryKey: queryKeys.resume(session.resumeId ?? ''),
    queryFn: () => getResume(session.resumeId!),
    enabled: !!session.resumeId && !session.baselineText,
  })

  const generateMutation = useMutation({
    mutationFn: () => {
      if (!session.resumeVersionId) {
        throw new Error('Missing baseline resume version. Please run analysis first.')
      }
      const editIds = (session.recourseResult?.accepted_edits ?? []).map(e => e.edit_id)
      return acceptRecourse(session.resumeVersionId, {
        accepted_edit_ids: editIds,
        job_description_id: session.jobDescriptionId,
        baseline_method: 'proposed',
        skill_overlap_weight: session.analysisResult?.score_breakdown.weights['skill_overlap'] ?? 0.5,
        sbert_weight: session.analysisResult?.score_breakdown.weights['sbert'] ?? 0.5,
        threshold: session.analysisResult?.score_breakdown.threshold ?? 0.5,
      })
    },
    onSuccess: data => {
      setSession({ acceptResult: data })
    },
  })

  const baselineText = session.baselineText ?? resumeQuery.data?.extracted_text ?? ''
  const acceptResult = session.acceptResult

  async function handleDownload(format: 'txt' | 'pdf') {
    if (!acceptResult) return
    setDownloadError(null)
    setDownloadingFormat(format)
    try {
      const url = acceptResult.download_urls[format]
      const res = await fetch(url)
      if (!res.ok) {
        let message = `Download failed with status ${res.status}`
        try {
          const json = (await res.json()) as { error?: { message?: string } }
          if (json.error?.message) message = json.error.message
        } catch {
          // ignore non-JSON error body
        }
        throw new Error(message)
      }
      const blob = await res.blob()
      const objectUrl = URL.createObjectURL(blob)
      const anchor = document.createElement('a')
      anchor.href = objectUrl
      anchor.download = `resume_v${acceptResult.version_number}.${format}`
      document.body.appendChild(anchor)
      anchor.click()
      anchor.remove()
      URL.revokeObjectURL(objectUrl)
    } catch (err) {
      setDownloadError(err instanceof Error ? err.message : 'Download failed')
    } finally {
      setDownloadingFormat(null)
    }
  }

  if (resumeQuery.isLoading) return <LoadingSpinner />
  if (resumeQuery.isError) {
    return (
      <ErrorBanner
        message={(resumeQuery.error as Error).message}
        onRetry={() => resumeQuery.refetch()}
      />
    )
  }

  if (!acceptResult) {
    return (
      <div className={styles.container}>
        <h1>Final Resume Comparison</h1>
        <p>No finalized resume version has been generated yet for this session.</p>
        {generateMutation.isError && (
          <ErrorBanner message={(generateMutation.error as Error).message} />
        )}
        {generateMutation.isPending && <LoadingSpinner />}
        <button
          type="button"
          className={styles.downloadBtn}
          style={{ marginTop: '1rem' }}
          onClick={() => generateMutation.mutate()}
          disabled={generateMutation.isPending || !session.resumeVersionId}
        >
          Generate Revised Resume
        </button>
      </div>
    )
  }

  const revisedText = acceptResult.content
  const segments = computeSentenceDiff(baselineText, revisedText)
  const baselineScore = session.analysisResult?.score_breakdown.total_score
  const revisedScore = acceptResult.ats_score

  return (
    <div className={styles.container}>
      <div className={styles.headerRow}>
        <h1>Final Resume Comparison</h1>
        <span>Version #{acceptResult.version_number}</span>
      </div>

      <div className={styles.summaryGrid}>
        <div className={styles.summaryCard}>
          <div className={styles.summaryLabel}>Baseline Score</div>
          <div className={styles.summaryValue}>
            {baselineScore !== undefined ? `${Math.round(baselineScore * 100)}%` : 'N/A'}
          </div>
        </div>
        <div className={styles.summaryCard}>
          <div className={styles.summaryLabel}>Revised Score</div>
          <div className={styles.summaryValue}>
            {revisedScore !== null ? `${Math.round(revisedScore * 100)}%` : 'N/A'}
          </div>
        </div>
        <div className={styles.summaryCard}>
          <div className={styles.summaryLabel}>Final Decision</div>
          <div className={styles.summaryValue}>
            {(acceptResult.decision ?? 'N/A').toUpperCase()}
          </div>
        </div>
      </div>

      <div className={styles.diffGrid}>
        <div className={styles.pane} data-testid="baseline-pane">
          <h2 className={styles.paneTitle}>Original Resume (Baseline)</h2>
          <div className={styles.resumeBody}>
            {segments
              .filter(seg => seg.op !== 1)
              .map((seg, idx) =>
                seg.op === -1 ? (
                  <del key={idx} className={styles.diffDeleted}>
                    {seg.text}{' '}
                  </del>
                ) : (
                  <span key={idx}>{seg.text} </span>
                ),
              )}
          </div>
        </div>

        <div className={styles.pane} data-testid="revised-pane">
          <h2 className={styles.paneTitle}>Revised Resume (v{acceptResult.version_number})</h2>
          <div className={styles.resumeBody}>
            {segments
              .filter(seg => seg.op !== -1)
              .map((seg, idx) =>
                seg.op === 1 ? (
                  <ins key={idx} className={styles.diffAdded} style={{ textDecoration: 'none' }}>
                    {seg.text}{' '}
                  </ins>
                ) : (
                  <span key={idx}>{seg.text} </span>
                ),
              )}
          </div>
        </div>
      </div>

      {downloadError && <ErrorBanner message={downloadError} />}

      <div className={styles.actions}>
        <button
          type="button"
          className={styles.downloadBtn}
          onClick={() => handleDownload('txt')}
          disabled={downloadingFormat !== null}
        >
          {downloadingFormat === 'txt' ? 'Downloading TXT...' : 'Download .txt'}
        </button>
        <button
          type="button"
          className={styles.downloadBtnSecondary}
          onClick={() => handleDownload('pdf')}
          disabled={downloadingFormat !== null}
        >
          {downloadingFormat === 'pdf' ? 'Downloading PDF...' : 'Download PDF'}
        </button>
      </div>
    </div>
  )
}
