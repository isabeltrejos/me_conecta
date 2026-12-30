import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  AlertTriangle,
  Bell,
  Play,
  RefreshCw,
  Route,
  Truck,
  Wifi,
  WifiOff,
  Wrench,
  Zap,
} from 'lucide-react'
import { api, setOperatorPinHeader } from '../../shared/api'
import { DispatchMap } from '../../shared/DispatchMap'
import type {
  DispatchState,
  LiveAlert,
  NotificationItem,
  ServiceOrder,
  Technician,
  ZonesResponse,
} from '../../shared/types'
import { connectReconnectingWs } from '../../shared/ws'

export function ConsolePage() {
  const [zonesData, setZonesData] = useState<ZonesResponse | null>(null)
  const [state, setState] = useState<DispatchState | null>(null)
  const [alerts, setAlerts] = useState<LiveAlert[]>([])
  const [matrixInfo, setMatrixInfo] = useState<string>('')
  const [wsConnected, setWsConnected] = useState(false)
  const [authRequired, setAuthRequired] = useState(false)
  const [pinInput, setPinInput] = useState('')
  const [pinError, setPinError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [assignTechByOrder, setAssignTechByOrder] = useState<Record<string, string>>({})

  const loadInitial = useCallback(async () => {
    try {
      const [z, s] = await Promise.all([api.getZones(), api.getDispatchState()])
      setZonesData(z)
      setState(s)
      setAuthRequired(false)
      setError(null)
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Error conectando con el backend'
      if (msg.toLowerCase().includes('pin')) {
        setAuthRequired(true)
        setError(null)
      } else {
        setError(msg)
      }
    }
  }, [])

  const refreshState = useCallback(async () => {
    try {
      const s = await api.getDispatchState()
      setState(s)
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Error conectando con el backend')
    }
  }, [])

  useEffect(() => {
    void loadInitial()
  }, [loadInitial])

  useEffect(() => {
    if (authRequired) return
    return connectReconnectingWs(
      '/ws/console',
      (msg) => {
        if (msg.type === 'GPS_PING') {
          const p = msg.payload as { tech_id: string; lat: number; lng: number }
          setState((prev) => {
            if (!prev) return prev
            return {
              ...prev,
              technicians: prev.technicians.map((t) =>
                t.id === p.tech_id ? { ...t, current_lat: p.lat, current_lng: p.lng } : t
              ),
            }
          })
          return
        }

        if (msg.type === 'TECH_UPDATED') {
          const updated = msg.payload as unknown as Technician
          setState((prev) => {
            if (!prev) return prev
            const exists = prev.technicians.some((t) => t.id === updated.id)
            const technicians = exists
              ? prev.technicians.map((t) => (t.id === updated.id ? updated : t))
              : [...prev.technicians, updated]
            return {
              ...prev,
              technicians,
              metrics: {
                ...prev.metrics,
                active_technicians: technicians.filter((t) => t.status !== 'offline').length,
              },
            }
          })
          return
        }

        if (msg.type === 'ORDER_UPDATED') {
          const updated = msg.payload as unknown as ServiceOrder
          setState((prev) => {
            if (!prev) return prev
            const exists = prev.orders.some((o) => o.id === updated.id)
            const orders = exists
              ? prev.orders.map((o) => (o.id === updated.id ? updated : o))
              : [...prev.orders, updated]
            const exceptions = orders.filter((o) => o.needs_attention)
            return {
              ...prev,
              orders,
              exceptions,
              metrics: {
                ...prev.metrics,
                total_orders: orders.length,
                assigned_orders: orders.filter(
                  (o) =>
                    o.state === 'assigned' ||
                    o.state === 'en_route' ||
                    o.state === 'on_site' ||
                    o.state === 'delayed'
                ).length,
                pending_orders: orders.filter((o) => o.state === 'pending').length,
                exceptions_count: exceptions.length,
              },
            }
          })
          return
        }

        if (msg.type === 'NOTIFICATION_LOGGED') {
          const notif = msg.payload as unknown as NotificationItem
          setState((prev) => {
            if (!prev) return prev
            return {
              ...prev,
              notifications: [notif, ...prev.notifications].slice(0, 50),
            }
          })
          return
        }

        if (msg.type === 'ALERT_RAISED') {
          const p = msg.payload as {
            type: string
            timestamp: string
            payload: Record<string, unknown>
          }
          setAlerts((prev) =>
            [
              {
                id: `${Date.now()}-${Math.random()}`,
                type: p.type,
                timestamp: p.timestamp,
                payload: p.payload,
              },
              ...prev,
            ].slice(0, 30)
          )
          return
        }

        if (msg.type === 'REOPTIMIZATION_APPLIED') {
          void refreshState()
        }
      },
      setWsConnected
    )
  }, [authRequired, refreshState])

  const handleUnlockPin = async (e: React.FormEvent) => {
    e.preventDefault()
    setPinError(null)
    try {
      await api.verifyPin(pinInput)
      setOperatorPinHeader(pinInput)
      setPinInput('')
      await loadInitial()
    } catch (err) {
      setPinError(err instanceof Error ? err.message : 'PIN inválido')
    }
  }

  const handleSeed = async () => {
    setLoading(true)
    try {
      const res = await api.seedSimulator(4, 14, Math.floor(Math.random() * 1000))
      setState(res.result.state)
      setMatrixInfo(JSON.stringify(res.result.matrix_sources))
      setAlerts([])
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Error sembrando simulador')
    } finally {
      setLoading(false)
    }
  }

  const handlePlanDay = async () => {
    setLoading(true)
    try {
      const res = await api.planDay()
      setState(res.state)
      setMatrixInfo(JSON.stringify(res.matrix_sources))
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Error ejecutando planificación')
    } finally {
      setLoading(false)
    }
  }

  const handleReoptimize = async () => {
    setLoading(true)
    try {
      const res = await api.reoptimize()
      setState(res.state)
      setMatrixInfo(JSON.stringify(res.matrix_sources))
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Error reoptimizando')
    } finally {
      setLoading(false)
    }
  }

  const handleManualAssign = async (orderId: string) => {
    const techId = assignTechByOrder[orderId] || state?.technicians[0]?.id
    if (!techId) return
    setLoading(true)
    try {
      await api.manualAssign(orderId, techId)
      await refreshState()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se pudo asignar')
    } finally {
      setLoading(false)
    }
  }

  const handleCancelOrder = async (orderId: string) => {
    setLoading(true)
    try {
      await api.cancelOrder(orderId)
      await refreshState()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se pudo cancelar')
    } finally {
      setLoading(false)
    }
  }

  const handleInjectUrgent = async () => {
    setLoading(true)
    try {
      await api.injectEvent({ event_type: 'URGENT_ORDER_CREATED', zone: 'sabaneta' })
      await refreshState()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Error inyectando orden urgente')
    } finally {
      setLoading(false)
    }
  }

  const handleInjectDelay = async () => {
    const candidate = state?.orders.find(
      (o) => o.state === 'assigned' || o.state === 'on_site' || o.state === 'en_route'
    )
    if (!candidate) {
      setError('No hay orden activa o asignada para simular retraso.')
      return
    }
    setLoading(true)
    try {
      await api.injectEvent({
        event_type: 'TECH_DELAY_REPORTED',
        order_id: candidate.id,
        extra_min_hint: null,
      })
      await refreshState()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Error simulando retraso')
    } finally {
      setLoading(false)
    }
  }

  const handleInjectTech = async () => {
    setLoading(true)
    try {
      await api.injectEvent({ event_type: 'NEW_TECH', zone: 'envigado' })
      await refreshState()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Error agregando técnico')
    } finally {
      setLoading(false)
    }
  }

  const depot =
    state?.depot ?? zonesData?.depot ?? { name: 'Sede Base Sabaneta', lat: 6.1515, lng: -75.6166 }

  if (authRequired) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-950 p-5 text-slate-100">
        <form
          onSubmit={handleUnlockPin}
          className="w-full max-w-sm space-y-4 rounded-2xl border border-slate-800 bg-slate-900 p-6 shadow-xl"
        >
          <div>
            <h1 className="text-lg font-bold text-sky-400">MeConecta · Torre de Control</h1>
            <p className="mt-1 text-xs text-slate-400">
              Ingresa el PIN de operador para acceder al monitoreo en vivo.
            </p>
          </div>
          {pinError && (
            <div className="rounded-lg border border-rose-800 bg-rose-950/60 px-3 py-2 text-xs text-rose-200">
              {pinError}
            </div>
          )}
          <input
            type="password"
            inputMode="numeric"
            required
            placeholder="PIN de operador"
            value={pinInput}
            onChange={(e) => setPinInput(e.target.value)}
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2.5 text-sm"
          />
          <button
            type="submit"
            className="w-full rounded-xl bg-sky-600 py-2.5 text-sm font-bold hover:bg-sky-500"
          >
            Desbloquear consola
          </button>
        </form>
      </div>
    )
  }

  return (
    <div className="flex h-screen flex-col bg-slate-950 text-slate-100">
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 px-4 py-2.5">
        <div>
          <div className="flex items-center gap-2">
            <h1 className="text-lg font-bold tracking-tight text-sky-400">
              MeConecta · Torre de Control
            </h1>
            <span
              className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                wsConnected
                  ? 'bg-emerald-950 text-emerald-300'
                  : 'bg-amber-950 text-amber-300'
              }`}
            >
              {wsConnected ? <Wifi className="h-3 w-3" /> : <WifiOff className="h-3 w-3" />}
              {wsConnected ? 'En vivo' : 'Reconectando'}
            </span>
          </div>
          <p className="text-xs text-slate-400">
            Sabaneta & Valle de Aburrá · Valhalla + OR-Tools + MapLibre
            {matrixInfo ? ` · Matriz: ${matrixInfo}` : ''}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Link
            to="/portal"
            className="rounded-lg bg-slate-800 px-2.5 py-1.5 text-xs font-semibold text-slate-200 hover:bg-slate-700"
          >
            /portal
          </Link>
          <Link
            to="/tecnico"
            className="rounded-lg bg-slate-800 px-2.5 py-1.5 text-xs font-semibold text-emerald-300 hover:bg-slate-700"
          >
            /tecnico
          </Link>
          <button
            onClick={handleSeed}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold hover:bg-indigo-500 disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" />
            Sembrar
          </button>
          <button
            onClick={handlePlanDay}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-semibold hover:bg-sky-500 disabled:opacity-50"
          >
            <Route className="h-3.5 w-3.5" />
            Ejecutar planificación del día
          </button>
          <button
            onClick={handleReoptimize}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-lg bg-slate-800 px-3 py-1.5 text-xs font-semibold hover:bg-slate-700 disabled:opacity-50"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Reoptimizar
          </button>
        </div>
      </header>

      {error && (
        <div className="border-b border-rose-800 bg-rose-950/60 px-5 py-2 text-xs text-rose-200">
          {error}
        </div>
      )}

      <div className="grid flex-1 grid-cols-1 overflow-hidden lg:grid-cols-12">
        <main className="h-[45vh] p-3 lg:col-span-8 lg:h-auto">
          <DispatchMap
            depot={depot}
            zonesGeoJson={zonesData?.zones ?? null}
            technicians={state?.technicians ?? []}
            orders={state?.orders ?? []}
          />
        </main>

        <aside className="flex flex-col gap-4 overflow-y-auto border-l border-slate-800 bg-slate-900/60 p-4 lg:col-span-4">
          <section className="grid grid-cols-3 gap-2 text-center">
            <div className="rounded-lg border border-slate-800 bg-slate-900 p-2">
              <div className="text-lg font-bold text-sky-400">
                {state?.metrics.assigned_orders ?? 0}
              </div>
              <div className="text-[11px] text-slate-400">Asignadas</div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-900 p-2">
              <div className="text-lg font-bold text-amber-400">
                {state?.metrics.pending_orders ?? 0}
              </div>
              <div className="text-[11px] text-slate-400">Pendientes</div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-900 p-2">
              <div className="text-lg font-bold text-rose-400">
                {state?.metrics.exceptions_count ?? 0}
              </div>
              <div className="text-[11px] text-slate-400">Excepciones</div>
            </div>
          </section>

          {/* Inyector rápido del simulador */}
          <section className="rounded-lg border border-slate-800 bg-slate-900 p-2.5">
            <h2 className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-indigo-300">
              <Zap className="h-3.5 w-3.5" />
              Eventos de Prueba
            </h2>
            <div className="grid grid-cols-3 gap-1.5">
              <button
                onClick={handleInjectUrgent}
                disabled={loading}
                className="rounded bg-amber-700/80 px-2 py-1 text-[10px] font-semibold hover:bg-amber-600 disabled:opacity-50"
              >
                + Pyme Urgente
              </button>
              <button
                onClick={handleInjectDelay}
                disabled={loading}
                className="rounded bg-rose-700/80 px-2 py-1 text-[10px] font-semibold hover:bg-rose-600 disabled:opacity-50"
              >
                Sim. Retraso
              </button>
              <button
                onClick={handleInjectTech}
                disabled={loading}
                className="rounded bg-emerald-700/80 px-2 py-1 text-[10px] font-semibold hover:bg-emerald-600 disabled:opacity-50"
              >
                + Técnico
              </button>
            </div>
          </section>

          {/* Alertas en vivo */}
          {alerts.length > 0 && (
            <section>
              <h2 className="mb-1.5 text-xs font-semibold uppercase tracking-wider text-amber-400">
                Alertas en vivo ({alerts.length})
              </h2>
              <div className="max-h-36 space-y-1.5 overflow-y-auto">
                {alerts.map((a) => (
                  <div
                    key={a.id}
                    className="rounded-lg border border-amber-900/70 bg-amber-950/30 px-2.5 py-1.5 text-[11px] text-amber-200"
                  >
                    <span className="font-semibold">{a.type}</span>{' '}
                    <span className="text-amber-300/80">
                      {String(a.payload.tracking_code ?? a.payload.order_id ?? '')}
                    </span>
                  </div>
                ))}
              </div>
            </section>
          )}

          <section>
            <h2 className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-400">
              <Truck className="h-3.5 w-3.5 text-sky-400" />
              Técnicos ({state?.technicians.length ?? 0})
            </h2>
            <div className="space-y-2">
              {state?.technicians.map((tech) => {
                const techOrders = (state.orders || [])
                  .filter((o) => o.assigned_tech_id === tech.id && o.state !== 'cancelled')
                  .sort((a, b) => (a.sequence_index ?? 999) - (b.sequence_index ?? 999))
                return (
                  <div
                    key={tech.id}
                    className="rounded-lg border border-slate-800 bg-slate-900 p-2.5 text-xs"
                  >
                    <div className="flex items-center justify-between font-semibold">
                      <span>{tech.name}</span>
                      <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-sky-300">
                        {tech.vehicle_type} · {tech.used_routers}/{tech.max_routers} routers
                      </span>
                    </div>
                    <div className="mt-1 flex flex-wrap gap-2 text-[11px] text-slate-400">
                      <span>Zona: {tech.home_zone}</span>
                      <span>Alturas: {tech.has_heights_cert ? 'Sí' : 'No'}</span>
                      <span>Estado: {tech.status}</span>
                    </div>
                    {techOrders.length > 0 && (
                      <ul className="mt-2 space-y-1 border-t border-slate-800 pt-1.5">
                        {techOrders.map((o) => (
                          <li key={o.id} className="flex items-center justify-between text-[11px]">
                            <span className="truncate pr-2">
                              #{o.sequence_index !== null ? o.sequence_index + 1 : 'A'}{' '}
                              <strong>{o.tracking_code}</strong> · {o.state}
                            </span>
                            <span className="flex shrink-0 items-center gap-1 text-slate-400">
                              {o.is_frozen ? '🔒 ' : ''}
                              {o.scheduled_start_at
                                ? new Date(o.scheduled_start_at).toLocaleTimeString([], {
                                    hour: '2-digit',
                                    minute: '2-digit',
                                  })
                                : '--:--'}
                              {!o.is_frozen && o.state === 'assigned' && (
                                <button
                                  onClick={() => void handleCancelOrder(o.id)}
                                  className="ml-1 text-[10px] text-rose-400 hover:underline"
                                  title="Cancelar orden"
                                >
                                  ×
                                </button>
                              )}
                            </span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                )
              })}
              {(!state || state.technicians.length === 0) && (
                <p className="text-xs text-slate-500">
                  Pulsa &quot;Sembrar&quot; para generar flota y órdenes en Sabaneta.
                </p>
              )}
            </div>
          </section>

          <section>
            <h2 className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-rose-400">
              <AlertTriangle className="h-3.5 w-3.5" />
              Cola de Excepciones ({state?.exceptions.length ?? 0})
            </h2>
            <div className="space-y-2">
              {state?.exceptions.map((o) => (
                <div
                  key={o.id}
                  className="space-y-2 rounded-lg border border-rose-900/70 bg-rose-950/30 p-2.5 text-xs"
                >
                  <div className="flex items-center justify-between font-semibold text-rose-200">
                    <span>
                      {o.tracking_code} · {o.priority}
                    </span>
                    <Wrench className="h-3.5 w-3.5" />
                  </div>
                  <p className="text-[11px] text-rose-300">{o.attention_reason}</p>
                  {o.state === 'pending' && state.technicians.length > 0 && (
                    <div className="flex gap-1.5">
                      <select
                        value={assignTechByOrder[o.id] ?? state.technicians[0]?.id ?? ''}
                        onChange={(e) =>
                          setAssignTechByOrder((prev) => ({ ...prev, [o.id]: e.target.value }))
                        }
                        className="flex-1 rounded border border-rose-800 bg-slate-950 px-2 py-1 text-[11px]"
                      >
                        {state.technicians.map((t) => (
                          <option key={t.id} value={t.id}>
                            {t.name}
                          </option>
                        ))}
                      </select>
                      <button
                        onClick={() => void handleManualAssign(o.id)}
                        disabled={loading}
                        className="rounded bg-rose-700 px-2 py-1 text-[10px] font-bold hover:bg-rose-600"
                      >
                        Asignar
                      </button>
                    </div>
                  )}
                </div>
              ))}
              {state && state.exceptions.length === 0 && (
                <p className="text-xs text-slate-500">Sin excepciones pendientes.</p>
              )}
            </div>
          </section>

          {/* Feed de notificaciones WhatsApp simulado / webhook */}
          <section>
            <h2 className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-emerald-400">
              <Bell className="h-3.5 w-3.5" />
              Notificaciones ({state?.notifications.length ?? 0})
            </h2>
            <div className="max-h-48 space-y-1.5 overflow-y-auto">
              {state?.notifications.map((n) => (
                <div
                  key={n.id}
                  className="rounded-lg border border-slate-800 bg-slate-900 p-2 text-[11px]"
                >
                  <div className="flex items-center justify-between text-slate-400">
                    <span className="font-semibold text-emerald-300">{n.event_type}</span>
                    <span>{n.status ?? 'simulated'}</span>
                  </div>
                  <p className="mt-0.5 text-slate-300">{n.message}</p>
                </div>
              ))}
              {(!state || state.notifications.length === 0) && (
                <p className="text-xs text-slate-500">Sin notificaciones aún.</p>
              )}
            </div>
          </section>
        </aside>
      </div>
    </div>
  )
}
