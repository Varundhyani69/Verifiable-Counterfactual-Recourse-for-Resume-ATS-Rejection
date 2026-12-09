import { useState } from 'react'
import { useQueries, useQuery } from '@tanstack/react-query'
import {
  BarChart,
  Bar,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { getExperiment, listExperiments } from '../api/experiments'
import { queryKeys } from '../queryKeys'
import { LoadingSpinner } from '../components/LoadingSpinner'
import { ErrorBanner } from '../components/ErrorBanner'
import type { ExperimentFilters, ExperimentRunResponse } from '../types/experiment'
import styles from './ResearchDashboard.module.css'

const BASELINE_METHODS = ['original_resume', 'generic_llm', 'proposed'] as const

const METRICS_DEF = [
  { key: 'flip_rate', label: 'Flip Rate' },
  { key: 'mean_edit_cost', label: 'Mean Edit Cost' },
  { key: 'mean_grounding_rate', label: 'Mean Grounding Rate' },
  { key: 'mean_unsupported_rate', label: 'Mean Unsupported Rate' },
  { key: 'mean_fact_preservation', label: 'Mean Fact Preservation' },
] as const

function mean(values: number[]): number {
  if (values.length === 0) return 0
  return values.reduce((acc, v) => acc + v, 0) / values.length
}

export function ResearchDashboard() {
  const [draftFilters, setDraftFilters] = useState<ExperimentFilters>({
    baseline_method: '',
    start_date: '',
    end_date: '',
    threshold: '',
    model_name: '',
  })
  const [appliedFilters, setAppliedFilters] = useState<ExperimentFilters>({
    page: 1,
    page_size: 20,
  })

  const listQuery = useQuery({
    queryKey: queryKeys.experiments(appliedFilters),
    queryFn: () => listExperiments(appliedFilters),
    staleTime: 60_000,
  })

  const items = listQuery.data?.items ?? []

  const detailQueries = useQueries({
    queries: items.map(item => ({
      queryKey: queryKeys.experiment(item.id),
      queryFn: () => getExperiment(item.id),
      staleTime: 60_000,
    })),
  })

  const loadedDetails: ExperimentRunResponse[] = detailQueries
    .map(q => q.data)
    .filter((d): d is ExperimentRunResponse => d !== undefined)

  function handleApplyFilters(e: React.FormEvent) {
    e.preventDefault()
    setAppliedFilters({
      ...draftFilters,
      page: 1,
      page_size: 20,
    })
  }

  function handleResetFilters() {
    const empty: ExperimentFilters = {
      baseline_method: '',
      start_date: '',
      end_date: '',
      threshold: '',
      model_name: '',
    }
    setDraftFilters(empty)
    setAppliedFilters({ page: 1, page_size: 20 })
  }

  const totalCount = listQuery.data?.total ?? 0
  const flipCount = items.filter(r => r.decision_flipped).length
  const flipRate = items.length > 0 ? flipCount / items.length : 0
  const meanEditCost = mean(loadedDetails.map(d => d.total_edit_cost))
  const meanGrounding = mean(
    loadedDetails.map(d => d.grounding_metrics['evidence_grounding_rate'] ?? 0),
  )
  const meanUnsupported = mean(
    loadedDetails.map(d => d.grounding_metrics['unsupported_claim_rate'] ?? 0),
  )
  const meanPreservation = mean(
    loadedDetails.map(d => d.grounding_metrics['original_fact_preservation_rate'] ?? 0),
  )

  const chartData = METRICS_DEF.map(metric => {
    const row: Record<string, string | number> = { metric: metric.label }
    for (const method of BASELINE_METHODS) {
      const methodItems = items.filter(i => i.baseline_method === method)
      const methodDetails = loadedDetails.filter(d => d.baseline_method === method)
      if (metric.key === 'flip_rate') {
        row[method] =
          methodItems.length > 0
            ? Number((methodItems.filter(i => i.decision_flipped).length / methodItems.length).toFixed(3))
            : 0
      } else if (metric.key === 'mean_edit_cost') {
        row[method] = Number(mean(methodDetails.map(d => d.total_edit_cost)).toFixed(3))
      } else if (metric.key === 'mean_grounding_rate') {
        row[method] = Number(
          mean(methodDetails.map(d => d.grounding_metrics['evidence_grounding_rate'] ?? 0)).toFixed(3),
        )
      } else if (metric.key === 'mean_unsupported_rate') {
        row[method] = Number(
          mean(methodDetails.map(d => d.grounding_metrics['unsupported_claim_rate'] ?? 0)).toFixed(3),
        )
      } else {
        row[method] = Number(
          mean(methodDetails.map(d => d.grounding_metrics['original_fact_preservation_rate'] ?? 0)).toFixed(3),
        )
      }
    }
    return row
  })

  const page = appliedFilters.page ?? 1
  const pageSize = appliedFilters.page_size ?? 20
  const totalPages = Math.max(1, Math.ceil(totalCount / pageSize))

  return (
    <div className={styles.container}>
      <h1>Research Evaluation Dashboard</h1>

      <form className={styles.filterBar} onSubmit={handleApplyFilters}>
        <label className={styles.filterField}>
          Baseline Method
          <select
            aria-label="Baseline Method"
            value={draftFilters.baseline_method ?? ''}
            onChange={e =>
              setDraftFilters(prev => ({ ...prev, baseline_method: e.target.value }))
            }
          >
            <option value="">All Methods</option>
            <option value="original_resume">original_resume</option>
            <option value="generic_llm">generic_llm</option>
            <option value="proposed">proposed</option>
          </select>
        </label>

        <label className={styles.filterField}>
          Start Date
          <input
            type="date"
            aria-label="Start Date"
            value={draftFilters.start_date ?? ''}
            onChange={e =>
              setDraftFilters(prev => ({ ...prev, start_date: e.target.value }))
            }
          />
        </label>

        <label className={styles.filterField}>
          End Date
          <input
            type="date"
            aria-label="End Date"
            value={draftFilters.end_date ?? ''}
            onChange={e =>
              setDraftFilters(prev => ({ ...prev, end_date: e.target.value }))
            }
          />
        </label>

        <label className={styles.filterField}>
          Threshold
          <input
            type="number"
            step="0.05"
            min="0"
            max="1"
            aria-label="Threshold"
            placeholder="e.g. 0.5"
            value={draftFilters.threshold ?? ''}
            onChange={e =>
              setDraftFilters(prev => ({ ...prev, threshold: e.target.value }))
            }
          />
        </label>

        <label className={styles.filterField}>
          SBERT Model Name
          <input
            type="text"
            aria-label="Model Name"
            placeholder="all-MiniLM-L6-v2"
            value={draftFilters.model_name ?? ''}
            onChange={e =>
              setDraftFilters(prev => ({ ...prev, model_name: e.target.value }))
            }
          />
        </label>

        <div className={styles.filterActions}>
          <button type="submit" className={styles.primaryBtn}>
            Apply Filters
          </button>
          <button
            type="button"
            className={styles.secondaryBtn}
            onClick={handleResetFilters}
          >
            Reset
          </button>
        </div>
      </form>

      {listQuery.isLoading && <LoadingSpinner />}
      {listQuery.isError && (
        <ErrorBanner
          message={(listQuery.error as Error).message}
          onRetry={() => listQuery.refetch()}
        />
      )}

      {!listQuery.isLoading && !listQuery.isError && items.length === 0 && (
        <div className={styles.emptyState}>
          No experiment runs match the current filters.
        </div>
      )}

      {!listQuery.isLoading && !listQuery.isError && items.length > 0 && (
        <>
          <div className={styles.metricsGrid}>
            <div className={styles.metricCard}>
              <div className={styles.metricValue}>{totalCount}</div>
              <div className={styles.metricLabel}>Total Runs</div>
            </div>
            <div className={styles.metricCard}>
              <div className={styles.metricValue}>{Math.round(flipRate * 100)}%</div>
              <div className={styles.metricLabel}>Flip Rate</div>
            </div>
            <div className={styles.metricCard}>
              <div className={styles.metricValue}>{meanEditCost.toFixed(2)}</div>
              <div className={styles.metricLabel}>Mean Edit Cost</div>
            </div>
            <div className={styles.metricCard}>
              <div className={styles.metricValue}>{Math.round(meanGrounding * 100)}%</div>
              <div className={styles.metricLabel}>Mean Grounding Rate</div>
            </div>
            <div className={styles.metricCard}>
              <div className={styles.metricValue}>{Math.round(meanUnsupported * 100)}%</div>
              <div className={styles.metricLabel}>Mean Unsupported Rate</div>
            </div>
            <div className={styles.metricCard}>
              <div className={styles.metricValue}>{Math.round(meanPreservation * 100)}%</div>
              <div className={styles.metricLabel}>Mean Fact Preservation</div>
            </div>
          </div>

          <div className={styles.chartBox}>
            <h2>Method Comparison</h2>
            <div style={{ width: '100%', height: 320 }}>
              <ResponsiveContainer>
                <BarChart data={chartData}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="metric" />
                  <YAxis domain={[0, 1]} />
                  <Tooltip />
                  <Legend />
                  <Bar dataKey="original_resume" fill="#94a3b8" name="original_resume" />
                  <Bar dataKey="generic_llm" fill="#f59e0b" name="generic_llm" />
                  <Bar dataKey="proposed" fill="#4f46e5" name="proposed" />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className={styles.tableWrapper}>
            <table className={styles.table}>
              <thead>
                <tr>
                  <th>Run ID</th>
                  <th>Baseline Method</th>
                  <th>Original Score</th>
                  <th>Final Score</th>
                  <th>Decision Flipped</th>
                  <th>Created At</th>
                  <th>Report</th>
                </tr>
              </thead>
              <tbody>
                {items.map(run => (
                  <tr key={run.id}>
                    <td>{run.id.slice(0, 8)}...</td>
                    <td>{run.baseline_method}</td>
                    <td>{run.original_score.toFixed(3)}</td>
                    <td>{run.final_score.toFixed(3)}</td>
                    <td>{run.decision_flipped ? 'Yes' : 'No'}</td>
                    <td>{new Date(run.created_at).toLocaleString()}</td>
                    <td>
                      <a
                        href={`/api/experiments/${run.id}/report`}
                        target="_blank"
                        rel="noreferrer"
                      >
                        View JSON Report
                      </a>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className={styles.pagination}>
            <span>
              Page {page} of {totalPages} ({totalCount} total runs)
            </span>
            <div style={{ display: 'flex', gap: '0.5rem' }}>
              <button
                type="button"
                className={styles.secondaryBtn}
                disabled={page <= 1}
                onClick={() =>
                  setAppliedFilters(prev => ({ ...prev, page: Math.max(1, page - 1) }))
                }
              >
                Previous
              </button>
              <button
                type="button"
                className={styles.secondaryBtn}
                disabled={page >= totalPages}
                onClick={() =>
                  setAppliedFilters(prev => ({ ...prev, page: Math.min(totalPages, page + 1) }))
                }
              >
                Next
              </button>
            </div>
          </div>
        </>
      )}
    </div>
  )
}
