import type { DispatchState, ZonesResponse } from './types'

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  })
  if (!res.ok) {
    const text = await res.text()
    throw new Error(`HTTP ${res.status}: ${text}`)
  }
  return res.json() as Promise<T>
}

export const api = {
  getZones: () => request<ZonesResponse>('/api/zones'),
  getDispatchState: () => request<DispatchState>('/api/dispatch/state'),
  seedSimulator: (numTechs = 4, numOrders = 14, seed = 42) =>
    request<{ result: { state: DispatchState; matrix_sources: Record<string, string> } }>(
      '/api/simulator/seed',
      {
        method: 'POST',
        body: JSON.stringify({ num_techs: numTechs, num_orders: numOrders, seed, auto_plan: true }),
      }
    ),
  planDay: () =>
    request<{ state: DispatchState; matrix_sources: Record<string, string> }>(
      '/api/dispatch/plan-day',
      { method: 'POST' }
    ),
  reoptimize: () =>
    request<{ state: DispatchState; matrix_sources: Record<string, string> }>(
      '/api/dispatch/reoptimize',
      { method: 'POST' }
    ),
}
