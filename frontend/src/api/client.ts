const BASE_URL = ''

export class ApiError extends Error {
  constructor(
    public code: string,
    message: string,
  ) {
    super(message)
    this.name = 'ApiError'
  }
}

export async function apiRequest<T>(url: string, options?: RequestInit): Promise<T> {
  const headers: Record<string, string> = {}

  // Only set Content-Type for JSON requests (not multipart/form-data)
  if (!(options?.body instanceof FormData)) {
    headers['Content-Type'] = 'application/json'
  }

  let res: Response
  try {
    res = await fetch(`${BASE_URL}${url}`, {
      ...options,
      headers: { ...headers, ...options?.headers },
    })
  } catch (err) {
    const message = err instanceof Error ? err.message : 'Network error'
    throw new ApiError(
      'NETWORK_ERROR',
      `Unable to reach the backend server: ${message}`,
    )
  }

  const rawText = await res.text()
  let json: { data?: T; error?: { code: string; message: string } } | null = null
  if (rawText) {
    try {
      json = JSON.parse(rawText) as { data?: T; error?: { code: string; message: string } }
    } catch {
      throw new ApiError(
        'INVALID_RESPONSE',
        res.ok
          ? 'Server returned an unexpected non-JSON response.'
          : `Server error (${res.status}): ${rawText.slice(0, 200)}`,
      )
    }
  }

  if (json?.error) {
    throw new ApiError(json.error.code, json.error.message)
  }
  if (!res.ok) {
    throw new ApiError('HTTP_ERROR', `Request failed with status ${res.status}`)
  }
  return (json?.data ?? undefined) as T
}
