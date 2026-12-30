import { useEffect, useMemo, useState } from 'react'
import { Link, Route, Routes, useNavigate, useParams } from 'react-router-dom'
import {
  CheckCircle2,
  Clock,
  LocateFixed,
  MapPin,
  Search,
  Send,
  TriangleAlert,
} from 'lucide-react'
import { api } from '../../shared/api'
import { LocationPickerMap } from '../../shared/LocationPickerMap'
import type {
  CreateOrderResponse,
  OrderType,
  Priority,
  PropertyType,
  ServiceOrder,
  SlotOption,
} from '../../shared/types'

const DEFAULT_DEPOT = { lat: 6.1515, lng: -75.6166 }

function localDateIso(): string {
  const now = new Date()
  const y = now.getFullYear()
  const m = String(now.getMonth() + 1).padStart(2, '0')
  const d = String(now.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

function buildIsoWithBogotaOffset(dateStr: string, hour: number): string {
  const hh = String(hour).padStart(2, '0')
  return `${dateStr}T${hh}:00:00-05:00`
}

function OrderCreateView() {
  const navigate = useNavigate()
  const [zonesGeoJson, setZonesGeoJson] = useState<GeoJSON.FeatureCollection | null>(null)

  // Paso 1: Contacto
  const [customerName, setCustomerName] = useState('')
  const [phoneWhatsapp, setPhoneWhatsapp] = useState('')
  const [documentId, setDocumentId] = useState('')

  // Paso 2: Tipo de solicitud
  const [orderType, setOrderType] = useState<OrderType>('installation')
  const [propertyType, setPropertyType] = useState<PropertyType>('casa')
  const [lookupQuery, setLookupQuery] = useState('')
  const [lookupMsg, setLookupMsg] = useState<string | null>(null)

  // Paso 3: Ubicación inteligente
  const [addressRaw, setAddressRaw] = useState('')
  const [addressHint, setAddressHint] = useState('')
  const [pinLat, setPinLat] = useState<number>(DEFAULT_DEPOT.lat)
  const [pinLng, setPinLng] = useState<number>(DEFAULT_DEPOT.lng)
  const [pinAdjusted, setPinAdjusted] = useState(false)
  const [showMap, setShowMap] = useState(true)

  // Paso 4: Franja y disponibilidad
  const [selectedDate, setSelectedDate] = useState(localDateIso())
  const [slots, setSlots] = useState<SlotOption[]>([])
  const [selectedSlotId, setSelectedSlotId] = useState('morning')
  const [isUrgentToday, setIsUrgentToday] = useState(false)

  // Paso 5: Observaciones
  const [observations, setObservations] = useState('')
  const [requiresHeights, setRequiresHeights] = useState(false)
  const [requiresVan, setRequiresVan] = useState(false)
  const [routersNeeded, setRoutersNeeded] = useState(1)

  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [confirmation, setConfirmation] = useState<CreateOrderResponse | null>(null)

  const effectivePriority: Priority = useMemo(() => {
    if (orderType === 'installation' && propertyType === 'local_pyme') {
      return 'vip_pyme'
    }
    return 'standard'
  }, [orderType, propertyType])

  useEffect(() => {
    api
      .getZones()
      .then((res) => setZonesGeoJson(res.zones))
      .catch(() => {})
  }, [])

  useEffect(() => {
    api
      .getSlotsAvailability({ date: selectedDate, priority: effectivePriority })
      .then((res) => {
        setSlots(res.slots)
        if (!res.slots.some((s) => s.id === selectedSlotId) && res.slots[0]) {
          setSelectedSlotId(res.slots[0].id)
        }
      })
      .catch(() => setSlots([]))
  }, [selectedDate, effectivePriority, selectedSlotId])

  const handleLookup = async () => {
    if (lookupQuery.trim().length < 3) return
    setLookupMsg(null)
    try {
      const res = await api.lookupCustomer(lookupQuery.trim())
      if (res.found && res.customer) {
        setCustomerName(res.customer.name)
        setPhoneWhatsapp(res.customer.phone_whatsapp)
        setDocumentId(res.customer.document_id)
        setAddressRaw(res.customer.verified_address_raw)
        setAddressHint(res.customer.verified_address_hint)
        setPinLat(res.customer.verified_lat)
        setPinLng(res.customer.verified_lng)
        setPinAdjusted(true)
        setLookupMsg('Cliente encontrado: ubicación verificada precargada.')
      } else {
        setLookupMsg('No se encontró un cliente con ese documento o WhatsApp.')
      }
    } catch (err) {
      setLookupMsg(err instanceof Error ? err.message : 'Error buscando cliente')
    }
  }

  const handleUseMyLocation = () => {
    if (!navigator.geolocation) {
      setError('Tu navegador no soporta geolocalización.')
      return
    }
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setPinLat(Number(pos.coords.latitude.toFixed(6)))
        setPinLng(Number(pos.coords.longitude.toFixed(6)))
        setPinAdjusted(true)
        setError(null)
      },
      () => setError('No fue posible obtener tu ubicación GPS. Arrastra el pin manualmente.'),
      { enableHighAccuracy: true, timeout: 8000 }
    )
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError(null)
    const slot = slots.find((s) => s.id === selectedSlotId) ?? {
      start_hour: 8,
      end_hour: 12,
    }
    setSubmitting(true)
    try {
      const res = await api.createOrder({
        customer_name: customerName.trim(),
        phone_whatsapp: phoneWhatsapp.trim(),
        document_id: documentId.trim() || undefined,
        order_type: orderType,
        property_type: orderType === 'installation' ? propertyType : undefined,
        priority: effectivePriority,
        requires_heights: requiresHeights,
        requires_van: requiresVan,
        routers_needed: routersNeeded,
        address_raw: addressRaw.trim(),
        address_hint: addressHint.trim(),
        observations: observations.trim() || undefined,
        lat: pinAdjusted ? pinLat : undefined,
        lng: pinAdjusted ? pinLng : undefined,
        pin_adjusted: pinAdjusted,
        time_window_start: buildIsoWithBogotaOffset(selectedDate, slot.start_hour),
        time_window_end: buildIsoWithBogotaOffset(selectedDate, slot.end_hour),
        is_urgent_today: isUrgentToday,
      })
      setConfirmation(res)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se pudo crear la solicitud')
    } finally {
      setSubmitting(false)
    }
  }

  if (confirmation) {
    return (
      <div className="mx-auto max-w-xl rounded-2xl border border-slate-800 bg-slate-900 p-6 text-center shadow-xl">
        <CheckCircle2 className="mx-auto h-12 w-12 text-emerald-400" />
        <h2 className="mt-3 text-xl font-bold text-slate-100">Solicitud registrada</h2>
        <p className="mt-1 text-sm text-slate-400">Tu código de seguimiento es:</p>
        <div className="mx-auto mt-3 inline-block rounded-xl border border-sky-700 bg-sky-950/60 px-5 py-2 text-2xl font-mono font-bold text-sky-300">
          {confirmation.order.tracking_code}
        </div>
        {confirmation.pin_check_required && (
          <div className="mt-4 flex items-start gap-2 rounded-lg border border-amber-700/70 bg-amber-950/40 p-3 text-left text-xs text-amber-200">
            <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" />
            <span>
              Tu ubicación quedó con confianza <strong>media</strong>. Ajusta el pin exacto en el
              mapa de seguimiento para agilizar la llegada del técnico.
            </span>
          </div>
        )}
        {confirmation.detected_hints.length > 0 && (
          <p className="mt-3 text-xs text-slate-400">
            Pistas detectadas automáticamente: {confirmation.detected_hints.join(', ')}
          </p>
        )}
        <div className="mt-6 flex flex-wrap justify-center gap-3">
          <button
            onClick={() => navigate(confirmation.tracking_url)}
            className="rounded-lg bg-sky-600 px-4 py-2 text-sm font-semibold hover:bg-sky-500"
          >
            Ver seguimiento en vivo
          </button>
          <button
            onClick={() => setConfirmation(null)}
            className="rounded-lg bg-slate-800 px-4 py-2 text-sm font-semibold hover:bg-slate-700"
          >
            Nueva solicitud
          </button>
        </div>
      </div>
    )
  }

  return (
    <form
      onSubmit={handleSubmit}
      className="mx-auto max-w-2xl space-y-5 rounded-2xl border border-slate-800 bg-slate-900/80 p-5 shadow-xl sm:p-6"
    >
      {error && (
        <div className="rounded-lg border border-rose-800 bg-rose-950/60 px-3 py-2 text-xs text-rose-200">
          {error}
        </div>
      )}

      {/* Paso 1 */}
      <section className="space-y-2">
        <h2 className="text-sm font-semibold text-sky-400">1. Datos de contacto</h2>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <input
            required
            placeholder="Nombre completo"
            value={customerName}
            onChange={(e) => setCustomerName(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm focus:border-sky-500 focus:outline-none"
          />
          <input
            required
            placeholder="WhatsApp (ej. +573001234567)"
            value={phoneWhatsapp}
            onChange={(e) => setPhoneWhatsapp(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm focus:border-sky-500 focus:outline-none"
          />
        </div>
        <input
          placeholder="Cédula / NIT (opcional)"
          value={documentId}
          onChange={(e) => setDocumentId(e.target.value)}
          className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm focus:border-sky-500 focus:outline-none sm:w-1/2"
        />
      </section>

      {/* Paso 2 */}
      <section className="space-y-2 border-t border-slate-800 pt-4">
        <h2 className="text-sm font-semibold text-sky-400">2. Tipo de solicitud</h2>
        <div className="grid grid-cols-3 gap-2">
          {(
            [
              ['installation', 'Instalación'],
              ['support', 'Soporte / Daño'],
              ['relocation', 'Traslado'],
            ] as const
          ).map(([val, label]) => (
            <button
              key={val}
              type="button"
              onClick={() => setOrderType(val)}
              className={`rounded-lg border px-2 py-2 text-xs font-semibold transition ${
                orderType === val
                  ? 'border-sky-500 bg-sky-600/20 text-sky-300'
                  : 'border-slate-700 bg-slate-950 text-slate-300 hover:bg-slate-800'
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        {orderType === 'installation' && (
          <div className="grid grid-cols-3 gap-2 pt-1">
            {(
              [
                ['casa', 'Casa'],
                ['apartamento', 'Apartamento'],
                ['local_pyme', 'Local / Pyme (VIP)'],
              ] as const
            ).map(([val, label]) => (
              <button
                key={val}
                type="button"
                onClick={() => setPropertyType(val)}
                className={`rounded-lg border px-2 py-1.5 text-[11px] font-medium ${
                  propertyType === val
                    ? 'border-amber-400 bg-amber-500/20 text-amber-200'
                    : 'border-slate-700 bg-slate-950 text-slate-400 hover:bg-slate-800'
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        )}

        {orderType === 'support' && (
          <div className="space-y-1.5 rounded-lg border border-slate-800 bg-slate-950/60 p-3">
            <div className="flex gap-2">
              <input
                placeholder="Buscar cliente por cédula o WhatsApp"
                value={lookupQuery}
                onChange={(e) => setLookupQuery(e.target.value)}
                className="flex-1 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs focus:border-sky-500 focus:outline-none"
              />
              <button
                type="button"
                onClick={handleLookup}
                className="inline-flex items-center gap-1 rounded-lg bg-slate-800 px-3 py-1.5 text-xs font-semibold hover:bg-slate-700"
              >
                <Search className="h-3.5 w-3.5" />
                Buscar
              </button>
            </div>
            {lookupMsg && <p className="text-[11px] text-slate-400">{lookupMsg}</p>}
          </div>
        )}
      </section>

      {/* Paso 3 */}
      <section className="space-y-2 border-t border-slate-800 pt-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-sky-400">3. Ubicación inteligente</h2>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleUseMyLocation}
              className="inline-flex items-center gap-1 rounded-lg bg-emerald-700/80 px-2.5 py-1 text-[11px] font-semibold hover:bg-emerald-600"
            >
              <LocateFixed className="h-3.5 w-3.5" />
              Usar mi ubicación
            </button>
            <button
              type="button"
              onClick={() => setShowMap((v) => !v)}
              className="rounded-lg bg-slate-800 px-2.5 py-1 text-[11px] text-slate-300 hover:bg-slate-700"
            >
              {showMap ? 'Ocultar mapa' : 'Ajustar pin'}
            </button>
          </div>
        </div>
        <input
          required
          placeholder="Dirección formal (ej. Calle 75 Sur # 43A-20, Sabaneta)"
          value={addressRaw}
          onChange={(e) => setAddressRaw(e.target.value)}
          className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm focus:border-sky-500 focus:outline-none"
        />
        <input
          placeholder="Referencia visual (ej. Frente a la panadería, edificio ladrillo rojo)"
          value={addressHint}
          onChange={(e) => setAddressHint(e.target.value)}
          className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm focus:border-sky-500 focus:outline-none"
        />
        {showMap && (
          <div className="space-y-1">
            <LocationPickerMap
              lat={pinLat}
              lng={pinLng}
              zonesGeoJson={zonesGeoJson}
              onChange={(lat, lng) => {
                setPinLat(lat)
                setPinLng(lng)
                setPinAdjusted(true)
              }}
            />
            <p className="flex items-center gap-1 text-[11px] text-slate-400">
              <MapPin className="h-3 w-3 text-sky-400" />
              {pinAdjusted
                ? `Pin verificado: ${pinLat}, ${pinLng} (confianza: verified_gps)`
                : 'Arrastra el pin o pulsa en el mapa para verificar ubicación (si lo omites, se enviará Pin Check).'}
            </p>
          </div>
        )}
      </section>

      {/* Paso 4 */}
      <section className="space-y-2 border-t border-slate-800 pt-4">
        <h2 className="flex items-center gap-1.5 text-sm font-semibold text-sky-400">
          <Clock className="h-4 w-4" />
          4. Franja horaria preferida
        </h2>
        <div className="flex flex-wrap items-center gap-3">
          <input
            type="date"
            value={selectedDate}
            onChange={(e) => setSelectedDate(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs focus:border-sky-500 focus:outline-none"
          />
          <label className="inline-flex items-center gap-1.5 text-xs text-slate-300">
            <input
              type="checkbox"
              checked={isUrgentToday}
              onChange={(e) => setIsUrgentToday(e.target.checked)}
              className="rounded border-slate-600"
            />
            Urgente para hoy (evaluar inserción inmediata)
          </label>
        </div>
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
          {slots.map((slot) => (
            <button
              key={slot.id}
              type="button"
              onClick={() => setSelectedSlotId(slot.id)}
              className={`rounded-lg border p-2.5 text-left text-xs transition ${
                selectedSlotId === slot.id
                  ? 'border-sky-500 bg-sky-600/20 text-sky-100'
                  : 'border-slate-700 bg-slate-950 text-slate-300 hover:bg-slate-800'
              }`}
            >
              <div className="font-semibold">{slot.label}</div>
              <div className="mt-0.5 text-[11px] text-slate-400">
                {slot.available
                  ? `Disponible (~${slot.remaining_capacity_min} min libres)`
                  : 'Cupo ajustado'}
              </div>
            </button>
          ))}
        </div>
      </section>

      {/* Paso 5 */}
      <section className="space-y-2 border-t border-slate-800 pt-4">
        <h2 className="text-sm font-semibold text-sky-400">5. Observaciones opcionales</h2>
        <textarea
          rows={2}
          placeholder="Ej. 3er piso, sin ducto interno, portería pide cédula"
          value={observations}
          onChange={(e) => setObservations(e.target.value)}
          className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm focus:border-sky-500 focus:outline-none"
        />
        <div className="flex flex-wrap items-center gap-4 text-xs text-slate-300">
          <label className="inline-flex items-center gap-1.5">
            <input
              type="checkbox"
              checked={requiresHeights}
              onChange={(e) => setRequiresHeights(e.target.checked)}
            />
            Requiere alturas
          </label>
          <label className="inline-flex items-center gap-1.5">
            <input
              type="checkbox"
              checked={requiresVan}
              onChange={(e) => setRequiresVan(e.target.checked)}
            />
            Requiere camioneta
          </label>
          <label className="inline-flex items-center gap-1.5">
            Routers:
            <input
              type="number"
              min={1}
              max={10}
              value={routersNeeded}
              onChange={(e) => setRoutersNeeded(Number(e.target.value) || 1)}
              className="w-16 rounded border border-slate-700 bg-slate-950 px-2 py-0.5 text-xs"
            />
          </label>
        </div>
      </section>

      <button
        type="submit"
        disabled={submitting}
        className="flex w-full items-center justify-center gap-2 rounded-xl bg-sky-600 px-4 py-3 text-sm font-bold hover:bg-sky-500 disabled:opacity-50"
      >
        <Send className="h-4 w-4" />
        {submitting ? 'Enviando solicitud...' : 'Solicitar servicio'}
      </button>
    </form>
  )
}

function TrackingView() {
  const { trackingCode } = useParams<{ trackingCode: string }>()
  const [order, setOrder] = useState<ServiceOrder | null>(null)
  const [pinLat, setPinLat] = useState(DEFAULT_DEPOT.lat)
  const [pinLng, setPinLng] = useState(DEFAULT_DEPOT.lng)
  const [saving, setSaving] = useState(false)
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!trackingCode) return
    api
      .trackOrder(trackingCode)
      .then((res) => {
        setOrder(res.order)
        setPinLat(res.order.lat)
        setPinLng(res.order.lng)
        setError(null)
      })
      .catch((err) => setError(err instanceof Error ? err.message : 'Orden no encontrada'))
  }, [trackingCode])

  const handleSavePin = async () => {
    if (!trackingCode) return
    setSaving(true)
    setMessage(null)
    try {
      const res = await api.updateOrderPin(trackingCode, pinLat, pinLng)
      setOrder(res.order)
      setMessage('¡Pin verificado y actualizado con éxito!')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Error actualizando pin')
    } finally {
      setSaving(false)
    }
  }

  if (error) {
    return (
      <div className="mx-auto max-w-lg rounded-xl border border-rose-800 bg-rose-950/40 p-5 text-center text-sm text-rose-200">
        {error}
      </div>
    )
  }

  if (!order) {
    return <p className="text-center text-sm text-slate-400">Cargando seguimiento...</p>
  }

  return (
    <div className="mx-auto max-w-xl space-y-4 rounded-2xl border border-slate-800 bg-slate-900 p-5 shadow-xl">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <p className="text-xs text-slate-400">Seguimiento en vivo</p>
          <h2 className="text-xl font-mono font-bold text-sky-400">{order.tracking_code}</h2>
        </div>
        <span className="rounded-full bg-slate-800 px-3 py-1 text-xs font-semibold uppercase text-emerald-300">
          {order.state}
        </span>
      </div>

      <div className="grid grid-cols-2 gap-2 rounded-xl border border-slate-800 bg-slate-950/70 p-3 text-xs">
        <div>
          <span className="text-slate-400">Cliente:</span> {order.customer_name}
        </div>
        <div>
          <span className="text-slate-400">Zona:</span> {order.zone ?? 'por clasificar'}
        </div>
        <div>
          <span className="text-slate-400">Prioridad:</span> {order.priority}
        </div>
        <div>
          <span className="text-slate-400">Confianza GPS:</span> {order.geo_confidence}
        </div>
        <div className="col-span-2">
          <span className="text-slate-400">Dirección:</span> {order.address_raw}{' '}
          {order.address_hint ? `(${order.address_hint})` : ''}
        </div>
        {order.scheduled_start_at && (
          <div className="col-span-2 text-sky-300">
            Hora estimada de inicio:{' '}
            {new Date(order.scheduled_start_at).toLocaleTimeString([], {
              hour: '2-digit',
              minute: '2-digit',
            })}
          </div>
        )}
      </div>

      <div className="space-y-2">
        <p className="text-xs font-semibold text-amber-300">
          {order.geo_confidence === 'verified_gps'
            ? 'Ubicación verificada por GPS (puedes reajustarla si es necesario):'
            : 'Pin Check pendiente: arrastra el pin exactamente sobre tu portería o fachada:'}
        </p>
        <LocationPickerMap
          lat={pinLat}
          lng={pinLng}
          onChange={(lat, lng) => {
            setPinLat(lat)
            setPinLng(lng)
          }}
        />
        <button
          type="button"
          onClick={handleSavePin}
          disabled={saving}
          className="w-full rounded-lg bg-emerald-600 px-4 py-2 text-xs font-bold hover:bg-emerald-500 disabled:opacity-50"
        >
          {saving ? 'Guardando...' : 'Confirmar ubicación exacta'}
        </button>
        {message && <p className="text-center text-xs text-emerald-400">{message}</p>}
      </div>
    </div>
  )
}

export function PortalPage() {
  const [searchCode, setSearchCode] = useState('')
  const navigate = useNavigate()

  return (
    <div className="min-h-screen bg-slate-950 px-4 py-6 text-slate-100">
      <header className="mx-auto mb-6 flex max-w-2xl flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-sky-400">MeConecta · Portal de Servicio</h1>
          <p className="text-xs text-slate-400">
            Solicitud de instalación, soporte o traslado con seguimiento en vivo
          </p>
        </div>
        <div className="flex items-center gap-2">
          <form
            onSubmit={(e) => {
              e.preventDefault()
              if (searchCode.trim()) {
                navigate(`/portal/track/${encodeURIComponent(searchCode.trim())}`)
              }
            }}
            className="flex gap-1"
          >
            <input
              placeholder="MEC-..."
              value={searchCode}
              onChange={(e) => setSearchCode(e.target.value)}
              className="w-28 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-xs focus:border-sky-500 focus:outline-none"
            />
            <button
              type="submit"
              className="rounded-lg bg-slate-800 px-2.5 py-1 text-xs font-semibold hover:bg-slate-700"
            >
              Rastrear
            </button>
          </form>
          <Link to="/consola" className="text-xs text-slate-400 hover:text-sky-300">
            Consola
          </Link>
        </div>
      </header>

      <Routes>
        <Route index element={<OrderCreateView />} />
        <Route path="track/:trackingCode" element={<TrackingView />} />
      </Routes>
    </div>
  )
}
