import { render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { http, HttpResponse } from 'msw'
import { ResearchDashboard } from '../ResearchDashboard'
import { server } from '../../mocks/server'

beforeAll(() => server.listen())
afterEach(() => server.resetHandlers())
afterAll(() => server.close())

function renderDashboard() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <ResearchDashboard />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('ResearchDashboard', () => {
  it('renders aggregate metrics and run table', async () => {
    renderDashboard()
    await waitFor(() => {
      expect(screen.getByText('Total Runs')).toBeInTheDocument()
    })
    expect(screen.getByText('proposed')).toBeInTheDocument()
    expect(screen.getByText('View JSON Report')).toBeInTheDocument()
  })

  it('shows empty state when no runs match filters', async () => {
    server.use(
      http.get('/api/experiments', () =>
        HttpResponse.json({
          data: { items: [], total: 0, page: 1, page_size: 20 },
        }),
      ),
    )
    renderDashboard()
    await waitFor(() => {
      expect(
        screen.getByText(/no experiment runs match the current filters/i),
      ).toBeInTheDocument()
    })
  })
})
