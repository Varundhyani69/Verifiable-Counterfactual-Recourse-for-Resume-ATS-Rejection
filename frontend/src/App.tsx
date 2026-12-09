import { Link, Navigate, Route, Routes } from 'react-router-dom'
import { SessionGuard } from './SessionGuard'
import { ResumeJDInputScreen } from './screens/ResumeJDInputScreen'
import { CandidateEvidenceReviewScreen } from './screens/CandidateEvidenceReviewScreen'
import { ATSAnalysisScreen } from './screens/ATSAnalysisScreen'
import { CounterfactualRecommendationsScreen } from './screens/CounterfactualRecommendationsScreen'
import { ComparisonScreen } from './screens/ComparisonScreen'
import { ResearchDashboard } from './screens/ResearchDashboard'

export function App() {
  return (
    <>
      <nav
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          gap: '1rem',
          padding: '0.85rem 1.5rem',
          borderBottom: '1px solid #e5e7eb',
          alignItems: 'center',
          justifyContent: 'center',
          fontSize: '0.95rem',
        }}
      >
        <Link to="/input">1. Input</Link>
        <Link to="/evidence">2. Evidence</Link>
        <Link to="/analysis">3. Analysis</Link>
        <Link to="/recommendations">4. Recommendations</Link>
        <Link to="/comparison">5. Comparison</Link>
        <Link to="/research">Research Dashboard</Link>
      </nav>
      <Routes>
        <Route path="/" element={<Navigate to="/input" replace />} />
        <Route path="/input" element={<ResumeJDInputScreen />} />
        <Route
          path="/evidence"
          element={
            <SessionGuard>
              <CandidateEvidenceReviewScreen />
            </SessionGuard>
          }
        />
        <Route
          path="/analysis"
          element={
            <SessionGuard>
              <ATSAnalysisScreen />
            </SessionGuard>
          }
        />
        <Route
          path="/recommendations"
          element={
            <SessionGuard>
              <CounterfactualRecommendationsScreen />
            </SessionGuard>
          }
        />
        <Route
          path="/comparison"
          element={
            <SessionGuard>
              <ComparisonScreen />
            </SessionGuard>
          }
        />
        <Route path="/research" element={<ResearchDashboard />} />
      </Routes>
    </>
  )
}
