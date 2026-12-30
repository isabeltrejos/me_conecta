import type {
  CreateOrderPayload,
  CreateOrderResponse,
  CustomerLookupResult,
  DispatchState,
  OrderState,
  Priority,
  ServiceOrder,
  SlotOption,
  Technician,
  TechStatus,
  ZonesResponse,
} from './types'

let operatorPinHeader = ''

export function setOperatorPinHeader(pin: string) {
  operatorPinHeader = pin.trim()
}

export function getOperatorPinHeader(): string {
  return operatorPinHeader
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...((init?.headers as Record<string, string>) ?? {}),
  }
  if (operatorPinHeader) {
    headers['X-Operator-Pin'] = operatorPinHeader
  }
  const res = await fetch(url, { ...init, headers })
  if (!res.ok) {
    let detail = `HTTP ${res.status}`
    try {
      const data = (await res.json()) as { detail?: string }
      if (data.detail) detail = data.detail
    } catch {
      const text = await res.text()
      if (text) detail = `${detail}: ${text}`
    }
    throw new Error(detail)
  }
  return res.json() as Promise<T>
}

export const api = {
  verifyPin: (pin: string) =>
    request<{ ok: boolean }>('/api/auth/verify-pin', {
      method: 'POST',
      body: JSON.stringify({ pin }),
    }),

  getZones: () => request<ZonesResponse>('/api/zones'),
  getDispatchState: () => request<DispatchState>('/api/dispatch/state'),

  // Portal
  lookupCustomer: (query: string) =>
    request<CustomerLookupResult>(`/api/customers/lookup?query=${encodeURIComponent(query)}`),
  getSlotsAvailability: (params: { zone?: string; date?: string; priority?: Priority }) => {
    const qs = new URLSearchParams()
    if (params.zone) qs.set('zone', params.zone)
    if (params.date) qs.set('date', params.date)
    if (params.priority) qs.set('priority', params.priority)
    return request<{ zone: string | null; date: string | null; priority: Priority; slots: SlotOption[] }>(
      `/api/slots/availability?${qs.toString()}`
    )
  },
  createOrder: (payload: CreateOrderPayload) =>
    request<CreateOrderResponse>('/api/orders', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  trackOrder: (trackingCode: string) =>
    request<{ order: ServiceOrder }>(`/api/orders/track/${encodeURIComponent(trackingCode)}`),
  updateOrderPin: (trackingCode: string, lat: number, lng: number) =>
    request<{ order: ServiceOrder }>(`/api/orders/track/${encodeURIComponent(trackingCode)}/pin`, {
      method: 'PATCH',
      body: JSON.stringify({ lat, lng }),
    }),

  // Técnico
  listTechnicians: () => request<{ technicians: Technician[] }>('/api/technicians'),
  listTechOrders: (techId: string) =>
    request<{ technician_id: string; orders: ServiceOrder[] }>(`/api/technicians/${techId}/orders`),
  sendGpsPing: (techId: string, lat: number, lng: number, accuracy_m?: number) =>
    request<{ accepted: boolean; deduplicated: boolean; updated_at: string }>(
      `/api/technicians/${techId}/gps`,
      {
        method: 'POST',
        body: JSON.stringify({ lat, lng, accuracy_m: accuracy_m ?? null }),
      }
    ),
  updateTechStatus: (techId: string, status: TechStatus) =>
    request<{ technician: Technician }>(`/api/technicians/${techId}/status`, {
      method: 'POST',
      body: JSON.stringify({ status }),
    }),
  updateOrderStatus: (
    orderId: string,
    state: OrderState,
    coords?: { lat: number; lng: number; accuracy_m?: number }
  ) =>
    request<{ order: ServiceOrder }>(`/api/orders/${orderId}/status`, {
      method: 'POST',
      body: JSON.stringify({
        state,
        lat: coords?.lat ?? null,
        lng: coords?.lng ?? null,
        accuracy_m: coords?.accuracy_m ?? null,
      }),
    }),
  reportOrderDelay: (orderId: string, extra_min_hint: 30 | 60 | null) =>
    request<{ order: ServiceOrder }>(`/api/orders/${orderId}/delay`, {
      method: 'POST',
      body: JSON.stringify({ extra_min_hint }),
    }),

  // Consola y simulador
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
  manualAssign: (orderId: string, techId: string) =>
    request<{ order: ServiceOrder }>(`/api/orders/${orderId}/assign`, {
      method: 'POST',
      body: JSON.stringify({ tech_id: techId }),
    }),
  cancelOrder: (orderId: string) =>
    request<{ order: ServiceOrder }>(`/api/orders/${orderId}/cancel`, {
      method: 'POST',
    }),
  injectEvent: (payload: {
    event_type: 'URGENT_ORDER_CREATED' | 'TECH_DELAY_REPORTED' | 'ORDER_CANCELLED' | 'NEW_TECH'
    order_id?: string
    tech_id?: string
    extra_min_hint?: number | null
    zone?: string
  }) =>
    request<{ result: unknown }>('/api/simulator/inject-event', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
}
