import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { SessionContext } from '../../session'
import { ComparisonScreen } from '../ComparisonScreen'
import { server } from '../../mocks/server'
import type { AcceptRecourseResponse } from '../../types/recourse'

beforeAll(() => server.listen())
afterEach(() => server.resetHandlers())
afterAll(() => server.close())

const mockAcceptResult: AcceptRecourseResponse = {
  resume_version_id: 'dddddddd-dddd-dddd-dddd-ddddddddddd2',
  version_number: 2,
  content: 'Developed Python-based software solutions.',
  ats_score: 0.87,
  decision: 'pass',
  experiment_run_id: 'ffffffff-ffff-ffff-ffff-ffffffffffff',
  download_urls: {
    txt: '/api/resumes/versions/dddddddd-dddd-dddd-dddd-ddddddddddd2/download?format=txt',
    pdf: '/api/resumes/versions/dddddddd-dddd-dddd-dddd-ddddddddddd2/download?format=pdf',
  },
}

describe('ComparisonScreen', () => {
  it('renders side-by-side diff and download controls', () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <SessionContext.Provider
            value={{
              session: {
                resumeId: 'r1',
                jobDescriptionId: 'jd1',
                baselineText: 'Developed software solutions.',
                acceptResult: mockAcceptResult,
              },
              setSession: () => {},
              clearSession: () => {},
            }}
          >
            <ComparisonScreen />
          </SessionContext.Provider>
        </MemoryRouter>
      </QueryClientProvider>,
    )

    expect(screen.getByTestId('baseline-pane')).toBeInTheDocument()
    expect(screen.getByTestId('revised-pane')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /download \.txt/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /download pdf/i })).toBeInTheDocument()
    expect(screen.getByText('87%')).toBeInTheDocument()
    expect(screen.getByText('PASS')).toBeInTheDocument()
  })
})
