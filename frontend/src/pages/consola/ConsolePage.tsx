import { useEffect, useState } from 'react'
import { AlertTriangle, Play, RefreshCw, Route, Truck, Wrench } from 'lucide-react'
import { api } from '../../shared/api'
import { DispatchMap } from '../../shared/DispatchMap'
import type { DispatchState, ZonesResponse } from '../../shared/types'

export function ConsolePage() {
  const [zonesData, setZonesData] = useState<ZonesResponse | null>(null)
  const [state, setState] = useState<DispatchState | null>(null)
  const [matrixInfo, setMatrixInfo] = useState<string>('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const loadInitial = async () => {
    try {
      const [z, s] = await Promise.all([api.getZones(), api.getDispatchState()])
      setZonesData(z)
      setState(s)
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Error conectando con el backend')
    }
  }

  useEffect(() => {
    void loadInitial()
  }, [])

  const handleSeed = async () => {
    setLoading(true)
    try {
      const res = await api.seedSimulator(4, 14, Math.floor(Math.random() * 1000))
      setState(res.result.state)
      setMatrixInfo(JSON.stringify(res.result.matrix_sources))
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

  const depot = state?.depot ?? zonesData?.depot ?? { name: 'Sede Base Sabaneta', lat: 6.1515, lng: -75.6166 }

  return (
    <div className="flex h-screen flex-col bg-slate-950 text-slate-100">
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 px-5 py-3">
        <div>
          <h1 className="text-lg font-bold tracking-tight text-sky-400">
            MeConecta · Torre de Control (Fase 1)
          </h1>
          <p className="text-xs text-slate-400">
            Sabaneta & Valle de Aburrá · Valhalla + OR-Tools + MapLibre GL JS
            {matrixInfo ? ` · Matriz: ${matrixInfo}` : ''}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={handleSeed}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold hover:bg-indigo-500 disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" />
            Sembrar Simulador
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
        <main className="h-[50vh] p-3 lg:col-span-8 lg:h-auto">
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

          <section>
            <h2 className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-400">
              <Truck className="h-3.5 w-3.5 text-sky-400" />
              Técnicos ({state?.technicians.length ?? 0})
            </h2>
            <div className="space-y-2">
              {state?.technicians.map((tech) => {
                const techOrders = (state.orders || [])
                  .filter((o) => o.assigned_tech_id === tech.id)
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
                              <strong>{o.tracking_code}</strong> · {o.zone ?? 'sin zona'}
                            </span>
                            <span className="shrink-0 text-slate-400">
                              {o.is_frozen ? '🔒 ' : ''}
                              {o.scheduled_start_at
                                ? new Date(o.scheduled_start_at).toLocaleTimeString([], {
                                    hour: '2-digit',
                                    minute: '2-digit',
                                  })
                                : '--:--'}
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
                  Pulsa &quot;Sembrar Simulador&quot; para generar flota y órdenes en Sabaneta.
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
                  className="rounded-lg border border-rose-900/70 bg-rose-950/30 p-2.5 text-xs"
                >
                  <div className="flex items-center justify-between font-semibold text-rose-200">
                    <span>
                      {o.tracking_code} · {o.priority}
                    </span>
                    <Wrench className="h-3.5 w-3.5" />
                  </div>
                  <p className="mt-1 text-[11px] text-rose-300">{o.attention_reason}</p>
                </div>
              ))}
              {state && state.exceptions.length === 0 && (
                <p className="text-xs text-slate-500">Sin excepciones pendientes.</p>
              )}
            </div>
          </section>
        </aside>
      </div>
    </div>
  )
}
