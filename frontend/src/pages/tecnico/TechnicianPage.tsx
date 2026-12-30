import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  CheckCircle2,
  Clock,
  Coffee,
  Lock,
  MapPin,
  Navigation,
  Radio,
  Sun,
  TriangleAlert,
} from 'lucide-react'
import { api, setOperatorPinHeader } from '../../shared/api'
import type { ServiceOrder, Technician } from '../../shared/types'
import { connectReconnectingWs } from '../../shared/ws'

function distanceMeters(lat1: number, lng1: number, lat2: number, lng2: number): number {
  const r = 6371000
  const toRad = (deg: number) => (deg * Math.PI) / 180
  const dLat = toRad(lat2 - lat1)
  const dLng = toRad(lng2 - lng1)
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLng / 2) ** 2
  return 2 * r * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a))
}

interface WakeLockSentinelLike {
  release: () => Promise<void>
}

export function TechnicianPage() {
  const [techs, setTechs] = useState<Technician[]>([])
  const [selectedTechId, setSelectedTechId] = useState<string>('')
  const [pinInput, setPinInput] = useState('')
  const [unlocked, setUnlocked] = useState(false)
  const [orders, setOrders] = useState<ServiceOrder[]>([])
  const [wsConnected, setWsConnected] = useState(false)
  const [gpsStatus, setGpsStatus] = useState<string>('Inactivo')
  const [wakeLockActive, setWakeLockActive] = useState(false)
  const [delayOpenFor, setDelayOpenFor] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  const lastSentRef = useRef<{ ts: number; lat: number; lng: number } | null>(null)
  const wakeLockRef = useRef<WakeLockSentinelLike | null>(null)

  const selectedTech = techs.find((t) => t.id === selectedTechId) ?? null
  const hasActiveOrder = orders.some((o) =>
    o.state === 'en_route' || o.state === 'on_site' || o.state === 'delayed'
  )

  const loadTechs = useCallback(async () => {
    try {
      const res = await api.listTechnicians()
      setTechs(res.technicians)
      if (!selectedTechId && res.technicians[0]) {
        setSelectedTechId(res.technicians[0].id)
      }
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Error cargando técnicos')
    }
  }, [selectedTechId])

  const loadOrders = useCallback(async (techId: string) => {
    try {
      const res = await api.listTechOrders(techId)
      setOrders(res.orders)
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Error cargando agenda')
    }
  }, [])

  useEffect(() => {
    void loadTechs()
  }, [loadTechs])

  useEffect(() => {
    if (!unlocked || !selectedTechId) return
    void loadOrders(selectedTechId)
    const disconnect = connectReconnectingWs(
      `/ws/technician/${selectedTechId}`,
      (msg) => {
        if (msg.type === 'ROUTE_UPDATED') {
          const payload = msg.payload as { orders?: ServiceOrder[] }
          if (Array.isArray(payload.orders)) {
            setOrders(payload.orders)
          }
          void loadTechs()
        }
      },
      setWsConnected
    )
    return disconnect
  }, [unlocked, selectedTechId, loadOrders, loadTechs])

  // Screen Wake Lock cuando el técnico está en ruta/sitio
  useEffect(() => {
    const nav = navigator as Navigator & {
      wakeLock?: { request: (type: 'screen') => Promise<WakeLockSentinelLike> }
    }
    if (!unlocked || !hasActiveOrder || !nav.wakeLock) {
      if (wakeLockRef.current) {
        void wakeLockRef.current.release().catch(() => {})
        wakeLockRef.current = null
        setWakeLockActive(false)
      }
      return
    }

    let cancelled = false
    const acquire = async () => {
      try {
        const sentinel = await nav.wakeLock!.request('screen')
        if (cancelled) {
          void sentinel.release().catch(() => {})
          return
        }
        wakeLockRef.current = sentinel
        setWakeLockActive(true)
      } catch {
        setWakeLockActive(false)
      }
    }

    void acquire()
    const onVisibility = () => {
      if (document.visibilityState === 'visible') {
        void acquire()
      }
    }
    document.addEventListener('visibilitychange', onVisibility)

    return () => {
      cancelled = true
      document.removeEventListener('visibilitychange', onVisibility)
      if (wakeLockRef.current) {
        void wakeLockRef.current.release().catch(() => {})
        wakeLockRef.current = null
      }
      setWakeLockActive(false)
    }
  }, [unlocked, hasActiveOrder])

  // WatchPosition + deduplicación básica (mín. 5 s y 6 m, o heartbeat cada 30 s)
  useEffect(() => {
    if (!unlocked || !selectedTechId || !hasActiveOrder) {
      setGpsStatus(hasActiveOrder ? 'Esperando...' : 'En espera (sin orden activa)')
      return
    }
    if (!navigator.geolocation) {
      setGpsStatus('GPS no soportado en este dispositivo')
      return
    }

    setGpsStatus('Transmitiendo GPS...')
    const watchId = navigator.geolocation.watchPosition(
      (pos) => {
        const now = Date.now()
        const lat = Number(pos.coords.latitude.toFixed(6))
        const lng = Number(pos.coords.longitude.toFixed(6))
        const acc = pos.coords.accuracy
        const prev = lastSentRef.current
        if (prev) {
          const elapsedMs = now - prev.ts
          const movedM = distanceMeters(prev.lat, prev.lng, lat, lng)
          // Descarta pings frecuentes o sin movimiento salvo heartbeat cada 30 s
          if (elapsedMs < 5000 || (movedM < 6 && elapsedMs < 30000)) {
            return
          }
        }
        lastSentRef.current = { ts: now, lat, lng }
        api
          .sendGpsPing(selectedTechId, lat, lng, acc)
          .then((res) => {
            setGpsStatus(
              res.deduplicated
                ? `GPS deduplicado (${new Date().toLocaleTimeString()})`
                : `GPS enviado (${new Date().toLocaleTimeString()})`
            )
          })
          .catch(() => setGpsStatus('Error enviando GPS'))
      },
      () => setGpsStatus('Permiso GPS denegado o sin señal'),
      { enableHighAccuracy: true, maximumAge: 5000, timeout: 10000 }
    )

    return () => {
      navigator.geolocation.clearWatch(watchId)
    }
  }, [unlocked, selectedTechId, hasActiveOrder])

  const handleEnter = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!selectedTechId) return
    try {
      await api.verifyPin(pinInput)
      setOperatorPinHeader(pinInput)
      setUnlocked(true)
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'PIN inválido')
    }
  }

  const runOrderTransition = async (orderId: string, state: 'en_route' | 'on_site' | 'completed') => {
    setLoading(true)
    setError(null)
    try {
      let coords: { lat: number; lng: number; accuracy_m?: number } | undefined
      if (state === 'on_site' && navigator.geolocation) {
        coords = await new Promise((resolve) => {
          navigator.geolocation.getCurrentPosition(
            (p) =>
              resolve({
                lat: p.coords.latitude,
                lng: p.coords.longitude,
                accuracy_m: p.coords.accuracy,
              }),
            () => resolve(undefined),
            { enableHighAccuracy: true, timeout: 5000 }
          )
        })
      }
      await api.updateOrderStatus(orderId, state, coords)
      await Promise.all([loadOrders(selectedTechId), loadTechs()])
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se pudo actualizar estado')
    } finally {
      setLoading(false)
    }
  }

  const runDelay = async (orderId: string, extra: 30 | 60 | null) => {
    setLoading(true)
    setError(null)
    try {
      await api.reportOrderDelay(orderId, extra)
      setDelayOpenFor(null)
      await Promise.all([loadOrders(selectedTechId), loadTechs()])
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se pudo reportar retraso')
    } finally {
      setLoading(false)
    }
  }

  const toggleLunch = async () => {
    if (!selectedTech) return
    const next = selectedTech.status === 'on_lunch' ? 'idle' : 'on_lunch'
    setLoading(true)
    try {
      await api.updateTechStatus(selectedTech.id, next)
      await loadTechs()
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se pudo cambiar estado')
    } finally {
      setLoading(false)
    }
  }

  if (!unlocked) {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center bg-slate-950 p-5 text-slate-100">
        <form
          onSubmit={handleEnter}
          className="w-full max-w-sm space-y-4 rounded-2xl border border-slate-800 bg-slate-900 p-6 shadow-xl"
        >
          <div>
            <h1 className="text-xl font-bold text-emerald-400">MeConecta · Técnico PWA</h1>
            <p className="mt-1 text-xs text-slate-400">
              Selecciona tu perfil e ingresa tu PIN de acceso.
            </p>
          </div>
          {error && (
            <div className="rounded-lg border border-rose-800 bg-rose-950/60 px-3 py-2 text-xs text-rose-200">
              {error}
            </div>
          )}
          <div className="space-y-1">
            <label className="text-xs text-slate-400">Técnico</label>
            <select
              value={selectedTechId}
              onChange={(e) => setSelectedTechId(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2.5 text-sm"
            >
              {techs.length === 0 && <option value="">Sin técnicos (siembra en /consola)</option>}
              {techs.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name} ({t.vehicle_type} · {t.home_zone})
                </option>
              ))}
            </select>
          </div>
          <div className="space-y-1">
            <label className="text-xs text-slate-400">PIN de acceso</label>
            <input
              type="password"
              inputMode="numeric"
              required
              placeholder="PIN"
              value={pinInput}
              onChange={(e) => setPinInput(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2.5 text-sm"
            />
          </div>
          <button
            type="submit"
            disabled={!selectedTechId}
            className="w-full rounded-xl bg-emerald-600 py-3 text-sm font-bold hover:bg-emerald-500 disabled:opacity-50"
          >
            Entrar a mi agenda
          </button>
          <div className="text-center">
            <Link to="/consola" className="text-xs text-slate-400 hover:text-sky-300">
              Ir a Torre de Control (/consola)
            </Link>
          </div>
        </form>
      </div>
    )
  }

  return (
    <div className="min-h-screen bg-slate-950 pb-10 text-slate-100">
      <header className="sticky top-0 z-10 border-b border-slate-800 bg-slate-900/95 px-4 py-3 backdrop-blur">
        <div className="mx-auto flex max-w-lg items-center justify-between gap-2">
          <div>
            <h1 className="text-base font-bold text-emerald-400">{selectedTech?.name}</h1>
            <p className="text-[11px] text-slate-400">
              Estado: <strong>{selectedTech?.status}</strong> · {wsConnected ? 'En vivo' : 'Reconectando'}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={toggleLunch}
              disabled={loading || hasActiveOrder}
              className="inline-flex items-center gap-1 rounded-lg bg-slate-800 px-2.5 py-1.5 text-xs font-semibold hover:bg-slate-700 disabled:opacity-40"
            >
              <Coffee className="h-3.5 w-3.5" />
              {selectedTech?.status === 'on_lunch' ? 'Volver' : 'Almuerzo'}
            </button>
            <button
              onClick={() => setUnlocked(false)}
              className="rounded-lg bg-slate-800 px-2.5 py-1.5 text-xs text-slate-300"
            >
              Salir
            </button>
          </div>
        </div>
        <div className="mx-auto mt-2 flex max-w-lg flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
          <span className="inline-flex items-center gap-1">
            <Radio className={`h-3.5 w-3.5 ${hasActiveOrder ? 'text-emerald-400' : 'text-slate-500'}`} />
            {gpsStatus}
          </span>
          <span className="inline-flex items-center gap-1">
            <Sun className={`h-3.5 w-3.5 ${wakeLockActive ? 'text-amber-300' : 'text-slate-600'}`} />
            Wake Lock: {wakeLockActive ? 'Activo' : 'Inactivo'}
          </span>
        </div>
      </header>

      <main className="mx-auto max-w-lg space-y-3 p-4">
        {error && (
          <div className="rounded-lg border border-rose-800 bg-rose-950/60 px-3 py-2 text-xs text-rose-200">
            {error}
          </div>
        )}

        {orders.length === 0 && (
          <div className="rounded-xl border border-slate-800 bg-slate-900 p-6 text-center text-sm text-slate-400">
            No tienes órdenes asignadas en este momento.
          </div>
        )}

        {orders.map((o) => (
          <article
            key={o.id}
            className="space-y-3 rounded-2xl border border-slate-800 bg-slate-900 p-4 shadow"
          >
            <div className="flex items-start justify-between gap-2">
              <div>
                <div className="flex items-center gap-2">
                  <span className="font-mono text-sm font-bold text-sky-400">
                    {o.sequence_index !== null ? `#${o.sequence_index + 1} ` : ''}
                    {o.tracking_code}
                  </span>
                  {o.is_frozen && (
                    <span className="inline-flex items-center gap-0.5 rounded bg-amber-950/70 px-1.5 py-0.5 text-[10px] font-semibold text-amber-300">
                      <Lock className="h-2.5 w-2.5" />
                      Congelada
                    </span>
                  )}
                </div>
                <p className="mt-0.5 text-sm font-semibold">{o.customer_name}</p>
              </div>
              <span className="rounded-full bg-slate-800 px-2.5 py-0.5 text-[10px] font-semibold uppercase text-slate-200">
                {o.state}
              </span>
            </div>

            <div className="space-y-1 text-xs text-slate-300">
              <p className="flex items-start gap-1.5">
                <MapPin className="mt-0.5 h-3.5 w-3.5 shrink-0 text-sky-400" />
                <span>
                  {o.address_raw}
                  {o.address_hint ? ` — ${o.address_hint}` : ''}
                </span>
              </p>
              {o.observations && (
                <p className="rounded-lg bg-slate-950 px-2.5 py-1.5 text-[11px] text-amber-200">
                  Nota: {o.observations}
                </p>
              )}
              <p className="flex items-center gap-1.5 text-[11px] text-slate-400">
                <Clock className="h-3.5 w-3.5" />
                Est. {o.estimated_duration_min} min · {o.zone ?? 'sin zona'} · {o.priority}
              </p>
            </div>

            {o.state !== 'completed' && o.state !== 'cancelled' && (
              <div className="space-y-2 pt-1">
                <div className="grid grid-cols-2 gap-2">
                  {o.state === 'assigned' && (
                    <button
                      onClick={() => void runOrderTransition(o.id, 'en_route')}
                      disabled={loading}
                      className="col-span-2 flex items-center justify-center gap-2 rounded-xl bg-sky-600 py-3 text-sm font-bold hover:bg-sky-500 disabled:opacity-50"
                    >
                      <Navigation className="h-4 w-4" />
                      Iniciar ruta
                    </button>
                  )}
                  {o.state === 'en_route' && (
                    <button
                      onClick={() => void runOrderTransition(o.id, 'on_site')}
                      disabled={loading}
                      className="flex items-center justify-center gap-2 rounded-xl bg-emerald-600 py-3 text-sm font-bold hover:bg-emerald-500 disabled:opacity-50"
                    >
                      <MapPin className="h-4 w-4" />
                      Llegué
                    </button>
                  )}
                  {(o.state === 'on_site' || o.state === 'delayed') && (
                    <button
                      onClick={() => void runOrderTransition(o.id, 'completed')}
                      disabled={loading}
                      className="flex items-center justify-center gap-2 rounded-xl bg-emerald-600 py-3 text-sm font-bold hover:bg-emerald-500 disabled:opacity-50"
                    >
                      <CheckCircle2 className="h-4 w-4" />
                      Completado
                    </button>
                  )}
                  {(o.state === 'en_route' || o.state === 'on_site' || o.state === 'delayed') && (
                    <button
                      onClick={() => setDelayOpenFor((cur) => (cur === o.id ? null : o.id))}
                      disabled={loading}
                      className="flex items-center justify-center gap-2 rounded-xl bg-amber-600 py-3 text-sm font-bold hover:bg-amber-500 disabled:opacity-50"
                    >
                      <TriangleAlert className="h-4 w-4" />
                      Retrasado
                    </button>
                  )}
                </div>

                {delayOpenFor === o.id && (
                  <div className="grid grid-cols-3 gap-2 rounded-xl border border-amber-800/70 bg-amber-950/30 p-2">
                    <button
                      onClick={() => void runDelay(o.id, 30)}
                      className="rounded-lg bg-amber-700 py-2 text-xs font-bold hover:bg-amber-600"
                    >
                      +30 min
                    </button>
                    <button
                      onClick={() => void runDelay(o.id, 60)}
                      className="rounded-lg bg-amber-700 py-2 text-xs font-bold hover:bg-amber-600"
                    >
                      +60 min
                    </button>
                    <button
                      onClick={() => void runDelay(o.id, null)}
                      className="rounded-lg bg-rose-700 py-2 text-xs font-bold hover:bg-rose-600"
                    >
                      Sin ETA
                    </button>
                  </div>
                )}
              </div>
            )}
          </article>
        ))}
      </main>
    </div>
  )
}
