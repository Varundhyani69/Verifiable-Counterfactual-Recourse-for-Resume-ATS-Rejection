import React from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { useSession } from '../sessionContext'
import styles from './AppShell.module.css'

const WORKFLOW_STEPS = [
  { path: '/input', label: 'Resume & JD', num: 1 },
  { path: '/evidence', label: 'Evidence Review', num: 2 },
  { path: '/analysis', label: 'ATS Analysis', num: 3 },
  { path: '/recommendations', label: 'Recommendations', num: 4 },
  { path: '/comparison', label: 'Compare & Export', num: 5 },
]

export function AppShell({ children }: { children: React.ReactNode }) {
  const location = useLocation()
  const navigate = useNavigate()
  const { session, clearSession } = useSession()

  const isResearch = location.pathname === '/research'
  const currentIdx = WORKFLOW_STEPS.findIndex(s => s.path === location.pathname)

  function isStepUnlocked(path: string): boolean {
    if (path === '/input') return true
    if (path === '/evidence') return Boolean(session.resumeId && session.jobDescriptionId)
    if (path === '/analysis') return Boolean(session.analysisResult)
    if (path === '/recommendations') return Boolean(session.recourseResult)
    if (path === '/comparison') return Boolean(session.recourseResult)
    return false
  }

  function handleReset() {
    clearSession()
    navigate('/input')
  }

  return (
    <div className={styles.shell}>
      <header className={styles.header}>
        <div className={styles.headerInner}>
          <Link to="/input" className={styles.brand}>
            <span className={styles.brandIcon}>VR</span>
            <span>
              <span className={styles.brandTitle}>Verifiable ATS Recourse</span>
              <span className={styles.brandSub}>Truth-Constrained Counterfactual Engine</span>
            </span>
          </Link>

          <nav className={styles.navActions} aria-label="Main navigation">
            <Link
              to="/input"
              className={`${styles.navLink} ${!isResearch ? styles.navLinkActive : ''}`}
            >
              Recourse Workflow
            </Link>
            <Link
              to="/research"
              className={`${styles.navLink} ${isResearch ? styles.navLinkActive : ''}`}
            >
              Research Dashboard
            </Link>
            {(session.resumeId || session.analysisResult) && (
              <button type="button" className={styles.resetBtn} onClick={handleReset}>
                New Session
              </button>
            )}
          </nav>
        </div>

        {!isResearch && (
          <div className={styles.stepperWrap}>
            <div className={styles.stepper} aria-label="Workflow progress">
              {WORKFLOW_STEPS.map((step, idx) => {
                const active = location.pathname === step.path
                const unlocked = isStepUnlocked(step.path)
                const done = currentIdx > idx || (unlocked && !active && idx < 4 && currentIdx > idx)
                return (
                  <React.Fragment key={step.path}>
                    {idx > 0 && <span className={styles.stepConnector} aria-hidden="true" />}
                    <Link
                      to={unlocked ? step.path : '#'}
                      className={`${styles.stepItem} ${active ? styles.stepActive : ''} ${
                        done ? styles.stepDone : ''
                      } ${!unlocked ? styles.stepDisabled : ''}`}
                      aria-current={active ? 'step' : undefined}
                    >
                      <span className={styles.stepNum}>{done ? '✓' : step.num}</span>
                      <span>{step.label}</span>
                    </Link>
                  </React.Fragment>
                )
              })}
            </div>
          </div>
        )}
      </header>

      <main className={styles.main}>{children}</main>

      <footer className={styles.footer}>
        Research proxy for truth-constrained counterfactual resume recourse — simulated ATS scoring does not predict employer hiring decisions.
      </footer>
    </div>
  )
}
