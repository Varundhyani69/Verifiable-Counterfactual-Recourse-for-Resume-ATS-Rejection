import React, { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useSession } from '../sessionContext'
import { uploadResumeFile, submitManualResume } from '../api/resumes'
import { createJobDescription } from '../api/job_descriptions'
import { fetchLlmStatus } from '../api/recourse'
import { LoadingSpinner } from '../components/LoadingSpinner'
import { ErrorBanner } from '../components/ErrorBanner'
import {
  generateNewSample,
  loadSampleHistory,
  saveSampleHistory,
  type SamplePreset,
} from '../utils/sampleGenerator'
import styles from './ResumeJDInputScreen.module.css'

const MAX_FILE_BYTES = 10 * 1024 * 1024 // 10 MB
const MAX_RESUME_CHARS = 50_000
const MAX_JD_CHARS = 10_000

type Mode = 'upload' | 'text'
type SampleSlot = 'new' | 'old'

export function ResumeJDInputScreen() {
  const navigate = useNavigate()
  const { setSession, session } = useSession()

  const [mode, setMode] = useState<Mode>('upload')
  const [selectedFile, setSelectedFile] = useState<File | null>(null)
  const [isDragging, setIsDragging] = useState(false)
  const [fileError, setFileError] = useState<string | null>(null)
  const [initialHistory] = useState(() => loadSampleHistory())
  const [oldSample, setOldSample] = useState<SamplePreset>(initialHistory.oldSample)
  const [currentSample, setCurrentSample] = useState<SamplePreset | null>(
    initialHistory.currentSample,
  )
  const [generationCount, setGenerationCount] = useState<number>(initialHistory.generationCount)
  const [resumeText, setResumeText] = useState('')
  const [jdText, setJdText] = useState('')
  const [activeSample, setActiveSample] = useState<SampleSlot | null>(null)
  const [sampleNotice, setSampleNotice] = useState<string | null>(null)
  const noticeTimerRef = useRef<number | null>(null)
  const [showConfig, setShowConfig] = useState(false)
  const [thresholdPct, setThresholdPct] = useState(
    Math.round((session.scoringConfig?.threshold ?? 0.5) * 100),
  )
  const [skillWeightPct, setSkillWeightPct] = useState(
    Math.round((session.scoringConfig?.skillOverlapWeight ?? 0.5) * 100),
  )

  const llmStatusQuery = useQuery({
    queryKey: ['llm-status'],
    queryFn: fetchLlmStatus,
    retry: false,
    staleTime: 60_000,
  })

  const resumeMutation = useMutation({
    mutationFn: async () => {
      const candidateId = crypto.randomUUID()
      if (mode === 'upload') {
        if (!selectedFile) throw new Error('Please choose a PDF, DOCX, or TXT resume file.')
        return uploadResumeFile(selectedFile, candidateId)
      } else {
        return submitManualResume(resumeText, candidateId)
      }
    },
  })

  const jdMutation = useMutation({
    mutationFn: (text: string) => createJobDescription(text),
  })

  const isLoading = resumeMutation.isPending || jdMutation.isPending

  function acceptFile(file: File | null) {
    setFileError(null)
    if (file) {
      const lower = file.name.toLowerCase()
      if (!lower.endsWith('.pdf') && !lower.endsWith('.docx') && !lower.endsWith('.txt')) {
        setFileError('Only .pdf, .docx, and .txt resume files are supported.')
        setSelectedFile(null)
        return false
      }
      if (file.size > MAX_FILE_BYTES) {
        setFileError('File size must not exceed 10 MB.')
        setSelectedFile(null)
        return false
      }
    }
    setSelectedFile(file)
    return true
  }

  function handleFileChange(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0] ?? null
    if (!acceptFile(file)) {
      e.target.value = ''
    }
  }

  function handleDrop(e: React.DragEvent<HTMLDivElement>) {
    e.preventDefault()
    setIsDragging(false)
    const file = e.dataTransfer.files?.[0] ?? null
    acceptFile(file)
  }

  useEffect(() => {
    return () => {
      if (noticeTimerRef.current !== null) {
        window.clearTimeout(noticeTimerRef.current)
      }
    }
  }, [])

  function showSampleToast(message: string) {
    setSampleNotice(message)
    if (noticeTimerRef.current !== null) {
      window.clearTimeout(noticeTimerRef.current)
    }
    noticeTimerRef.current = window.setTimeout(() => setSampleNotice(null), 4000)
  }

  function handleGenerateNewSample() {
    const savedOld = currentSample ?? oldSample
    const exclude = [savedOld.id, ...(currentSample ? [currentSample.id] : [])]
    const nextSample = generateNewSample(generationCount, exclude)
    const nextCount = generationCount + 1

    setMode('text')
    setResumeText(nextSample.resume)
    setJdText(nextSample.jd)
    setFileError(null)
    setOldSample(savedOld)
    setCurrentSample(nextSample)
    setGenerationCount(nextCount)
    setActiveSample('new')
    saveSampleHistory({
      oldSample: savedOld,
      currentSample: nextSample,
      generationCount: nextCount,
    })
    showSampleToast(
      `Generated ${nextSample.shortLabel} (${nextSample.roleLabel}). Previous sample "${savedOld.shortLabel}" saved in Old Sample.`,
    )
  }

  function handleLoadOldSample() {
    setMode('text')
    setResumeText(oldSample.resume)
    setJdText(oldSample.jd)
    setFileError(null)
    setCurrentSample(oldSample)
    setActiveSample('old')
    saveSampleHistory({
      oldSample,
      currentSample: oldSample,
      generationCount,
    })
    showSampleToast(`Loaded saved Old Sample: ${oldSample.shortLabel} (${oldSample.roleLabel}).`)
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    try {
      const skillW = skillWeightPct / 100
      const sbertW = Number((1 - skillW).toFixed(2))
      const resume = await resumeMutation.mutateAsync()
      const jd = await jdMutation.mutateAsync(jdText)
      setSession({
        resumeId: resume.id,
        candidateId: resume.candidate_id,
        jobDescriptionId: jd.id,
        resumeVersionId: undefined,
        recourseId: undefined,
        analysisResult: undefined,
        recourseResult: undefined,
        acceptedVersion: undefined,
        scoringConfig: {
          threshold: thresholdPct / 100,
          skillOverlapWeight: skillW,
          sbertWeight: sbertW,
        },
      })
      navigate('/evidence')
    } catch {
      // errors surfaced via mutation state
    }
  }

  const resumeError = resumeMutation.error as Error | null
  const jdError = jdMutation.error as Error | null

  return (
    <div className={styles.page}>
      <div className={styles.hero}>
        <div>
          <h1>Upload Your Resume</h1>
            <p className={styles.subtitle}>
              Provide your resume and target job description. We extract verifiable candidate facts
              and find the smallest truthful edits needed to clear the simulated ATS threshold.
            </p>
            {llmStatusQuery.data && (
              <p style={{ fontSize: '0.8rem', color: 'var(--text-muted)', marginTop: '0.35rem' }}>
                <strong>AI Mode:</strong>{' '}
                {llmStatusQuery.data.available
                  ? `OpenAI Enhanced (${llmStatusQuery.data.model ?? 'configured'}) — `
                  : 'Local AI Mode (SBERT + spaCy + NLI) — '}
                {llmStatusQuery.data.disclosure}
              </p>
            )}
        </div>
        <div className={styles.heroActions}>
          <button
            type="button"
            className={styles.configToggleBtn}
            onClick={() => setShowConfig(v => !v)}
          >
            {showConfig ? 'Hide ATS Settings' : `ATS Settings (${thresholdPct}% threshold)`}
          </button>
          <div className={styles.sampleGroup} role="group" aria-label="Sample resume presets">
            <button
              type="button"
              className={`${styles.sampleBtn} ${activeSample === 'new' ? styles.sampleBtnActive : ''}`}
              onClick={handleGenerateNewSample}
            >
              New Sample Data
            </button>
            <button
              type="button"
              className={`${styles.sampleBtnSecondary} ${activeSample === 'old' ? styles.sampleBtnSecondaryActive : ''}`}
              onClick={handleLoadOldSample}
              title={`Load saved previous sample: ${oldSample.shortLabel} (${oldSample.roleLabel})`}
            >
              Old Sample ({oldSample.shortLabel})
            </button>
          </div>
        </div>
      </div>

      {showConfig && (
        <section className={styles.configCard} aria-label="ATS screening configuration">
          <div className={styles.configItem}>
            <div className={styles.configHeader}>
              <label htmlFor="threshold-slider">Pass Screening Threshold</label>
              <span className={styles.configValue}>{thresholdPct}%</span>
            </div>
            <input
              id="threshold-slider"
              type="range"
              min={30}
              max={75}
              step={5}
              value={thresholdPct}
              onChange={e => setThresholdPct(Number(e.target.value))}
            />
            <span className={styles.configHint}>
              Minimum weighted ATS score needed to flip rejection to pass.
            </span>
          </div>

          <div className={styles.configItem}>
            <div className={styles.configHeader}>
              <label htmlFor="weight-slider">Skill Overlap vs. SBERT Semantic Weight</label>
              <span className={styles.configValue}>
                {skillWeightPct}% / {100 - skillWeightPct}%
              </span>
            </div>
            <input
              id="weight-slider"
              type="range"
              min={20}
              max={80}
              step={10}
              value={skillWeightPct}
              onChange={e => setSkillWeightPct(Number(e.target.value))}
            />
            <span className={styles.configHint}>
              Balance between exact canonical token overlap and Sentence-BERT cosine similarity.
            </span>
          </div>
        </section>
      )}

      {sampleNotice && (
        <div className={styles.toastSuccess} role="status">
          <span>✓</span>
          <span>{sampleNotice}</span>
        </div>
      )}

      <form onSubmit={handleSubmit}>
        <div className={styles.grid}>
          <section className={styles.card}>
            <div className={styles.cardHeader}>
              <h2 className={styles.cardTitle}>1. Candidate Resume</h2>
              <div className={styles.tabs}>
                <button
                  type="button"
                  className={`${styles.tab} ${mode === 'upload' ? styles.tabActive : ''}`}
                  onClick={() => setMode('upload')}
                >
                  Upload File
                </button>
                <button
                  type="button"
                  className={`${styles.tab} ${mode === 'text' ? styles.tabActive : ''}`}
                  onClick={() => setMode('text')}
                >
                  Enter Text
                </button>
              </div>
            </div>

            {mode === 'upload' ? (
              <div className={styles.field}>
                <label htmlFor="resume-file">Resume file (.pdf, .docx, .txt)</label>
                <div
                  className={`${styles.dropzone} ${isDragging ? styles.dropzoneActive : ''}`}
                  onDragOver={e => {
                    e.preventDefault()
                    setIsDragging(true)
                  }}
                  onDragLeave={() => setIsDragging(false)}
                  onDrop={handleDrop}
                >
                  <input
                    id="resume-file"
                    type="file"
                    accept=".pdf,.docx,.txt"
                    className={styles.fileInput}
                    onChange={handleFileChange}
                  />
                  <span className={styles.dropzoneHint}>
                    Drag &amp; drop or browse — supports PDF (with OCR fallback), Word (.docx), and plain text (.txt) files (max 10 megabytes)
                  </span>
                  {selectedFile && (
                    <span className={styles.filePill}>
                      Selected: {selectedFile.name} ({(selectedFile.size / 1024).toFixed(1)} KB)
                    </span>
                  )}
                </div>
                {fileError && <ErrorBanner message={fileError} />}
              </div>
            ) : (
              <div className={styles.field}>
                <label htmlFor="resume-text">Resume Text</label>
                <textarea
                  id="resume-text"
                  className={styles.textarea}
                  rows={12}
                  maxLength={MAX_RESUME_CHARS}
                  value={resumeText}
                  onChange={e => setResumeText(e.target.value)}
                  placeholder="Paste your resume text here..."
                />
                <div className={styles.counter}>
                  {resumeText.length} / {MAX_RESUME_CHARS.toLocaleString()}
                </div>
              </div>
            )}
          </section>

          <section className={styles.card}>
            <div className={styles.cardHeader}>
              <h2 className={styles.cardTitle}>2. Target Job Description</h2>
            </div>

            <div className={styles.field}>
              <label htmlFor="jd-text">Job Description</label>
              <textarea
                id="jd-text"
                className={styles.textarea}
                rows={12}
                maxLength={MAX_JD_CHARS}
                value={jdText}
                onChange={e => setJdText(e.target.value)}
                placeholder="Paste the job description here..."
              />
              <div className={styles.counter}>
                {jdText.length} / {MAX_JD_CHARS.toLocaleString()}
              </div>
            </div>
          </section>
        </div>

        {resumeError && <ErrorBanner message={resumeError.message} />}
        {jdError && <ErrorBanner message={jdError.message} />}

        {isLoading && <LoadingSpinner />}

        <div className={styles.footerBar}>
          <span className={styles.footerHint}>
            Step 1 of 5 · Extracts verifiable facts via spaCy NER without inventing claims
          </span>
          <button type="submit" className={styles.submitBtn} disabled={isLoading}>
            {isLoading ? 'Extracting Facts...' : 'Submit'}
          </button>
        </div>
      </form>
    </div>
  )
}
