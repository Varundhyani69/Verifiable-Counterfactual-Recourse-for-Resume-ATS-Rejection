import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
  Legend,
} from 'recharts'
import {
  listExperiments,
  getExperimentReport,
  runBaselineComparisons,
  type ExperimentRunSummary,
} from '../api/experiments'
import { LoadingSpinner } from '../components/LoadingSpinner'
import { ErrorBanner } from '../components/ErrorBanner'
import styles from './ResearchDashboard.module.css'

const METHODS = ['all', 'proposed', 'heuristic_baseline', 'generic_llm', 'original_resume'] as const

export function ResearchDashboard() {
  const queryClient = useQueryClient()
  const [methodFilter, setMethodFilter] = useState<(typeof METHODS)[number]>('all')
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null)
  const [baselineNote, setBaselineNote] = useState<string | null>(null)

  const baselinesMutation = useMutation({
    mutationFn: () => runBaselineComparisons({}),
    onSuccess: res => {
      setBaselineNote(
        res.created_count > 0
          ? `Generated ${res.created_count} baseline comparison run${res.created_count > 1 ? 's' : ''}.`
          : 'All baseline comparisons are already up to date.',
      )
      setTimeout(() => setBaselineNote(null), 4000)
      void queryClient.invalidateQueries({ queryKey: ['experiments'] })
    },
  })

  const experimentsQuery = useQuery({
    queryKey: ['experiments', methodFilter],
    queryFn: () =>
      listExperiments({
        page: 1,
        page_size: 50,
        baseline_method: methodFilter,
      }),
  })

  const reportQuery = useQuery({
    queryKey: ['experiment-report', selectedRunId ?? ''],
    queryFn: () => getExperimentReport(selectedRunId!),
    enabled: Boolean(selectedRunId),
  })

  const items: ExperimentRunSummary[] = experimentsQuery.data?.items ?? []
  const total = items.length
  const flipRate =
    total > 0 ? items.filter(r => r.decision_flipped).length / total : 0
  const meanCost =
    total > 0 ? items.reduce((s, r) => s + (r.total_edit_cost ?? 0), 0) / total : 0
  const meanGrounding =
    total > 0
      ? items.reduce((s, r) => s + (r.grounding_metrics?.evidence_grounding_rate ?? 0), 0) / total
      : 0

  const chartData = items.slice(0, 12).map((r, i) => ({
    name: `#${i + 1} (${r.baseline_method})`,
    Original: Math.round(r.original_score * 100),
    Final: Math.round(r.final_score * 100),
  }))

  const methodComparison = (['proposed', 'heuristic_baseline', 'generic_llm', 'original_resume'] as const)
    .map(method => {
      const subset = items.filter(r => r.baseline_method === method)
      if (subset.length === 0) return null
      const flip = subset.filter(r => r.decision_flipped).length / subset.length
      const cost =
        subset.reduce((s, r) => s + (r.total_edit_cost ?? 0), 0) / subset.length
      const grounding =
        subset.reduce(
          (s, r) => s + (r.grounding_metrics?.evidence_grounding_rate ?? 0),
          0,
        ) / subset.length
      return { method, count: subset.length, flip, cost, grounding }
    })
    .filter((entry): entry is NonNullable<typeof entry> => entry !== null)

  function methodBadgeClass(method: string): string {
    if (method === 'proposed') return styles.methodProposed
    if (method === 'generic_llm' || method === 'heuristic_baseline') return styles.methodGeneric
    return styles.methodOriginal
  }

  return (
    <div className={styles.page}>
      <div className={styles.topBar}>
        <div>
          <h1>Research Dashboard</h1>
          <p className={styles.subtitle}>
            Evaluate decision flip rate, minimal edit cost, and evidence grounding across baseline methods.
          </p>
        </div>

        <div className={styles.topControls}>
          <div className={styles.filterGroup} role="group" aria-label="Filter by baseline method">
            {METHODS.map(m => (
              <button
                key={m}
                type="button"
                className={`${styles.filterBtn} ${methodFilter === m ? styles.filterBtnActive : ''}`}
                onClick={() => setMethodFilter(m)}
              >
                {m === 'all' ? 'All Methods' : m}
              </button>
            ))}
          </div>
          <button
            type="button"
            className={styles.baselineBtn}
            disabled={baselinesMutation.isPending}
            onClick={() => baselinesMutation.mutate()}
          >
            {baselinesMutation.isPending ? 'Running Baselines...' : 'Run Baseline Comparisons'}
          </button>
        </div>
      </div>

      {baselineNote && (
        <div className={styles.noteBanner}>{baselineNote}</div>
      )}
      {baselinesMutation.isError && (
        <ErrorBanner message={(baselinesMutation.error as Error).message} />
      )}

      {experimentsQuery.isLoading && <LoadingSpinner />}
      {experimentsQuery.isError && (
        <ErrorBanner
          message={(experimentsQuery.error as Error).message}
          onRetry={() => experimentsQuery.refetch()}
        />
      )}

      <div className={styles.kpiGrid}>
        <div className={`${styles.kpiCard} ${styles.kpiPrimary}`}>
          <div className={styles.kpiValue}>{experimentsQuery.data?.total ?? 0}</div>
          <div className={styles.kpiLabel}>Total Experiment Runs</div>
          <div className={styles.kpiSub}>Evaluated across active filter</div>
        </div>
        <div className={`${styles.kpiCard} ${styles.kpiSuccess}`}>
          <div className={styles.kpiValue}>{Math.round(flipRate * 100)}%</div>
          <div className={styles.kpiLabel}>Decision Flip Rate</div>
          <div className={styles.kpiSub}>Cleared screening threshold</div>
        </div>
        <div className={`${styles.kpiCard} ${styles.kpiWarning}`}>
          <div className={styles.kpiValue}>{meanCost.toFixed(2)}</div>
          <div className={styles.kpiLabel}>Mean Edit Cost</div>
          <div className={styles.kpiSub}>Lower indicates smaller edits</div>
        </div>
        <div className={`${styles.kpiCard} ${styles.kpiPrimary}`}>
          <div className={styles.kpiValue}>{Math.round(meanGrounding * 100)}%</div>
          <div className={styles.kpiLabel}>Mean Grounding Rate</div>
          <div className={styles.kpiSub}>Supported by resume evidence</div>
        </div>
      </div>

      {methodFilter === 'all' && methodComparison.length > 1 && (
        <section className={styles.compareGrid} aria-label="Baseline method comparison">
          {methodComparison.map(row => (
            <div key={row.method} className={styles.compareCard}>
              <div className={styles.compareHeader}>
                <span className={`${styles.methodBadge} ${methodBadgeClass(row.method)}`}>
                  {row.method}
                </span>
                <span className={styles.compareCount}>{row.count} runs</span>
              </div>
              <div className={styles.compareStats}>
                <div>
                  <span className={styles.compareStatVal}>{Math.round(row.flip * 100)}%</span>
                  <span className={styles.compareStatLbl}>Flip Rate</span>
                </div>
                <div>
                  <span className={styles.compareStatVal}>{row.cost.toFixed(2)}</span>
                  <span className={styles.compareStatLbl}>Avg Cost</span>
                </div>
                <div>
                  <span className={styles.compareStatVal}>{Math.round(row.grounding * 100)}%</span>
                  <span className={styles.compareStatLbl}>Grounding</span>
                </div>
              </div>
            </div>
          ))}
        </section>
      )}

      {items.length === 0 && !experimentsQuery.isLoading ? (
        <div className={styles.emptyCard}>
          <div className={styles.emptyIcon} aria-hidden="true">∿</div>
          {methodFilter !== 'all' ? (
            <>
              <h3>No &ldquo;{methodFilter}&rdquo; Experiment Runs Yet</h3>
              <p className={styles.emptyDesc}>
                Generate <strong>{methodFilter}</strong> benchmarks from your logged sessions to
                compare flip rates, edit cost, and grounding against the proposed engine.
              </p>
              <div className={styles.emptyActions}>
                <button
                  type="button"
                  className={styles.baselinePrimaryBtn}
                  disabled={baselinesMutation.isPending}
                  onClick={() => baselinesMutation.mutate()}
                >
                  {baselinesMutation.isPending ? 'Running Baselines...' : 'Run Baseline Comparisons'}
                </button>
                <button
                  type="button"
                  className={styles.secondaryActionBtn}
                  onClick={() => setMethodFilter('all')}
                >
                  Show All Methods
                </button>
              </div>
            </>
          ) : (
            <>
              <h3>No Experiment Runs Logged Yet</h3>
              <p className={styles.emptyDesc}>
                Complete a recourse session (&ldquo;Accept &amp; Generate Resume&rdquo;) or run{' '}
                <code>python research_cli.py run ...</code> to populate comparative evaluation metrics here.
              </p>
            </>
          )}
        </div>
      ) : (
        <>
          <section className={styles.chartCard}>
            <h2 className={styles.chartTitle}>Original vs. Final ATS Score (%)</h2>
            <div style={{ width: '100%', height: 280 }}>
              <ResponsiveContainer>
                <BarChart data={chartData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <XAxis dataKey="name" tick={{ fontSize: 12, fill: '#64748b' }} />
                  <YAxis domain={[0, 100]} tick={{ fontSize: 12, fill: '#64748b' }} />
                  <Tooltip
                    contentStyle={{
                      borderRadius: 10,
                      borderColor: '#e2e8f0',
                      boxShadow: '0 8px 20px rgba(15,23,42,0.08)',
                    }}
                  />
                  <Legend />
                  <Bar dataKey="Original" fill="#94a3b8" radius={[5, 5, 0, 0]} />
                  <Bar dataKey="Final" fill="#4f46e5" radius={[5, 5, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </section>

          <div className={styles.tableWrap}>
            <table className={styles.table}>
              <thead>
                <tr>
                  <th>Method</th>
                  <th>Original</th>
                  <th>Final</th>
                  <th>Cost</th>
                  <th>Grounding</th>
                  <th>Flipped</th>
                  <th>Tokens / Cost</th>
                  <th>Created</th>
                  <th>Report</th>
                </tr>
              </thead>
              <tbody>
                {items.map(run => {
                  const origPct = Math.round(run.original_score * 100)
                  const finalPct = Math.round(run.final_score * 100)
                  const deltaPct = finalPct - origPct
                  const groundingPct = Math.round(
                    (run.grounding_metrics?.evidence_grounding_rate ?? 0) * 100,
                  )
                  const isSelected = selectedRunId === run.id
                  const totalTokens = run.token_usage?.total_tokens
                  return (
                    <tr key={run.id} className={isSelected ? styles.rowActive : ''}>
                      <td>
                        <span className={`${styles.methodBadge} ${methodBadgeClass(run.baseline_method)}`}>
                          {run.baseline_method}
                        </span>
                      </td>
                      <td>{origPct}%</td>
                      <td>
                        <strong>{finalPct}%</strong>
                        {deltaPct !== 0 && (
                          <span className={styles.deltaTag}>
                            {deltaPct > 0 ? `+${deltaPct}%` : `${deltaPct}%`}
                          </span>
                        )}
                      </td>
                      <td>{(run.total_edit_cost ?? 0).toFixed(2)}</td>
                      <td>{groundingPct}%</td>
                      <td>
                        <span
                          className={`${styles.badge} ${
                            run.decision_flipped ? styles.badgePass : styles.badgeFail
                          }`}
                        >
                          {run.decision_flipped ? 'Yes' : 'No'}
                        </span>
                      </td>
                      <td>
                        {totalTokens !== undefined
                          ? `${totalTokens} tok${run.estimated_cost_usd != null ? ` ($${run.estimated_cost_usd.toFixed(4)})` : ''}`
                          : run.duration_ms != null
                            ? `${Math.round(run.duration_ms)} ms`
                            : 'Local'}
                      </td>
                      <td>{new Date(run.created_at).toLocaleString()}</td>
                      <td>
                        <button
                          type="button"
                          className={`${styles.inspectBtn} ${isSelected ? styles.inspectBtnActive : ''}`}
                          onClick={() => setSelectedRunId(isSelected ? null : run.id)}
                        >
                          {isSelected ? 'Close' : 'Inspect'}
                        </button>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>

          {selectedRunId && (
            <section className={styles.chartCard}>
              <div className={styles.topBar}>
                <h2 className={styles.chartTitle}>Run Report: {selectedRunId}</h2>
                <button
                  type="button"
                  className={styles.filterBtn}
                  onClick={() => setSelectedRunId(null)}
                >
                  Close
                </button>
              </div>
              {reportQuery.isLoading && <LoadingSpinner />}
              {reportQuery.data && (
                <div style={{ marginTop: '0.75rem', fontSize: '0.88rem', display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
                  <p>
                    <strong>Edit Cost:</strong> {reportQuery.data.run.total_edit_cost.toFixed(3)} ·{' '}
                    <strong>Grounding Rate:</strong>{' '}
                    {Math.round(
                      (reportQuery.data.run.grounding_metrics.evidence_grounding_rate ?? 0) * 100,
                    )}
                    % · <strong>Unsupported Rate:</strong>{' '}
                    {Math.round(
                      (reportQuery.data.run.grounding_metrics.unsupported_claim_rate ?? 0) * 100,
                    )}
                    % · <strong>Edits Recorded:</strong> {reportQuery.data.all_edits.length}
                  </p>
                  {reportQuery.data.all_edits.length > 0 && (
                    <div className={styles.tableWrap}>
                      <table className={styles.table}>
                        <thead>
                          <tr>
                            <th>Edit Type</th>
                            <th>Status</th>
                            <th>Original</th>
                            <th>Proposed</th>
                            <th>Cost</th>
                          </tr>
                        </thead>
                        <tbody>
                          {reportQuery.data.all_edits.map(ed => (
                            <tr key={ed.id}>
                              <td><code>{ed.edit_type}</code></td>
                              <td>{ed.verification_status}</td>
                              <td>{ed.original_text}</td>
                              <td>{ed.proposed_text}</td>
                              <td>{ed.edit_cost.toFixed(2)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              )}
            </section>
          )}
        </>
      )}
    </div>
  )
}
