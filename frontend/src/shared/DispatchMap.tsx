import { useEffect, useRef } from 'react'
import * as maplibregl from 'maplibre-gl'
import type { DepotInfo, ServiceOrder, Technician } from './types'

const TECH_COLORS = ['#38bdf8', '#34d399', '#fbbf24', '#c084fc', '#fb7185', '#a3e635']
const OPENFREEMAP_STYLE = 'https://tiles.openfreemap.org/styles/liberty'

interface DispatchMapProps {
  depot: DepotInfo
  zonesGeoJson: GeoJSON.FeatureCollection | null
  technicians: Technician[]
  orders: ServiceOrder[]
}

export function DispatchMap({ depot, zonesGeoJson, technicians, orders }: DispatchMapProps) {
  const containerRef = useRef<HTMLDivElement | null>(null)
  const mapRef = useRef<maplibregl.Map | null>(null)
  const markersRef = useRef<maplibregl.Marker[]>([])

  useEffect(() => {
    if (!containerRef.current || mapRef.current) return

    const map = new maplibregl.Map({
      container: containerRef.current,
      style: OPENFREEMAP_STYLE,
      center: [depot.lng, depot.lat],
      zoom: 12.2,
    })

    map.addControl(new maplibregl.NavigationControl(), 'top-right')
    mapRef.current = map

    return () => {
      markersRef.current.forEach((m) => m.remove())
      markersRef.current = []
      map.remove()
      mapRef.current = null
    }
  }, [depot.lat, depot.lng])

  // Renderizar polígonos de zonas y líneas de rutas
  useEffect(() => {
    const map = mapRef.current
    if (!map) return

    const renderLayers = () => {
      if (zonesGeoJson) {
        if (!map.getSource('zones-source')) {
          map.addSource('zones-source', { type: 'geojson', data: zonesGeoJson })
          map.addLayer({
            id: 'zones-fill',
            type: 'fill',
            source: 'zones-source',
            paint: {
              'fill-color': '#0ea5e9',
              'fill-opacity': 0.1,
            },
          })
          map.addLayer({
            id: 'zones-line',
            type: 'line',
            source: 'zones-source',
            paint: {
              'line-color': '#0284c7',
              'line-width': 1.5,
              'line-dasharray': [3, 2],
            },
          })
        } else {
          ;(map.getSource('zones-source') as maplibregl.GeoJSONSource).setData(zonesGeoJson)
        }
      }

      // Construir líneas de ruta por técnico
      const routeFeatures: GeoJSON.Feature[] = technicians.map((tech, idx) => {
        const techOrders = orders
          .filter((o) => o.assigned_tech_id === tech.id && o.state !== 'cancelled')
          .sort((a, b) => (a.sequence_index ?? 999) - (b.sequence_index ?? 999))

        const coords: [number, number][] = [
          [tech.current_lng, tech.current_lat],
          ...techOrders.map((o): [number, number] => [o.lng, o.lat]),
        ]
        return {
          type: 'Feature',
          properties: {
            color: TECH_COLORS[idx % TECH_COLORS.length],
            tech_name: tech.name,
          },
          geometry: {
            type: 'LineString',
            coordinates: coords,
          },
        }
      })

      const routesGeoJson: GeoJSON.FeatureCollection = {
        type: 'FeatureCollection',
        features: routeFeatures,
      }

      if (!map.getSource('routes-source')) {
        map.addSource('routes-source', { type: 'geojson', data: routesGeoJson })
        map.addLayer({
          id: 'routes-line',
          type: 'line',
          source: 'routes-source',
          paint: {
            'line-color': ['get', 'color'],
            'line-width': 3,
            'line-opacity': 0.85,
          },
        })
      } else {
        ;(map.getSource('routes-source') as maplibregl.GeoJSONSource).setData(routesGeoJson)
      }
    }

    if (map.isStyleLoaded()) {
      renderLayers()
    } else {
      map.once('load', renderLayers)
    }
  }, [zonesGeoJson, technicians, orders])

  // Renderizar marcadores de sede, técnicos y órdenes
  useEffect(() => {
    const map = mapRef.current
    if (!map) return

    markersRef.current.forEach((m) => m.remove())
    markersRef.current = []

    const depotEl = document.createElement('div')
    depotEl.className =
      'flex h-7 w-7 items-center justify-center rounded-full border-2 border-white bg-indigo-600 text-[11px] font-bold text-white shadow-lg'
    depotEl.textContent = 'HQ'
    const depotMarker = new maplibregl.Marker({ element: depotEl })
      .setLngLat([depot.lng, depot.lat])
      .setPopup(new maplibregl.Popup({ offset: 14 }).setText(depot.name))
      .addTo(map)
    markersRef.current.push(depotMarker)

    const statusBorderColor: Record<string, string> = {
      idle: '#0f172a',
      en_route: '#0ea5e9',
      on_site: '#10b981',
      delayed: '#ef4444',
      on_lunch: '#a855f7',
      offline: '#64748b',
    }

    const techColorMap = new Map<string, string>()
    technicians.forEach((tech, idx) => {
      const color = TECH_COLORS[idx % TECH_COLORS.length]
      techColorMap.set(tech.id, color)

      const el = document.createElement('div')
      el.className =
        'flex h-7 w-7 items-center justify-center rounded-full border-[3px] text-[11px] font-bold text-slate-950 shadow-lg'
      el.style.backgroundColor = color
      el.style.borderColor = statusBorderColor[tech.status] ?? '#0f172a'
      el.textContent = tech.vehicle_type === 'camioneta' ? 'C' : 'M'

      const techPopupEl = document.createElement('div')
      techPopupEl.className = 'text-slate-900 text-xs'
      const techTitle = document.createElement('strong')
      techTitle.textContent = tech.name
      techPopupEl.appendChild(techTitle)
      techPopupEl.appendChild(document.createElement('br'))
      techPopupEl.appendChild(
        document.createTextNode(`${tech.vehicle_type} · ${tech.home_zone} · ${tech.status}`)
      )

      const marker = new maplibregl.Marker({ element: el })
        .setLngLat([tech.current_lng, tech.current_lat])
        .setPopup(new maplibregl.Popup({ offset: 14 }).setDOMContent(techPopupEl))
        .addTo(map)
      markersRef.current.push(marker)
    })

    orders.forEach((o) => {
      const color = o.needs_attention
        ? '#ef4444'
        : o.assigned_tech_id
          ? (techColorMap.get(o.assigned_tech_id) ?? '#38bdf8')
          : '#94a3b8'

      const el = document.createElement('div')
      el.className =
        'flex h-6 w-6 items-center justify-center rounded-full border-2 border-white text-[10px] font-bold text-slate-950 shadow'
      el.style.backgroundColor = color
      el.textContent = o.sequence_index !== null ? String(o.sequence_index + 1) : '!'

      const orderPopupEl = document.createElement('div')
      orderPopupEl.className = 'text-slate-900 text-xs'
      const orderTitle = document.createElement('strong')
      orderTitle.textContent = o.tracking_code
      orderPopupEl.appendChild(orderTitle)
      orderPopupEl.appendChild(document.createTextNode(` (${o.priority})`))
      orderPopupEl.appendChild(document.createElement('br'))
      orderPopupEl.appendChild(document.createTextNode(o.address_raw))
      orderPopupEl.appendChild(document.createElement('br'))
      orderPopupEl.appendChild(
        document.createTextNode(`Estado: ${o.state}${o.is_frozen ? ' · CONGELADA' : ''}`)
      )

      const marker = new maplibregl.Marker({ element: el })
        .setLngLat([o.lng, o.lat])
        .setPopup(new maplibregl.Popup({ offset: 12 }).setDOMContent(orderPopupEl))
        .addTo(map)
      markersRef.current.push(marker)
    })
  }, [depot, technicians, orders])

  return <div ref={containerRef} className="h-full w-full rounded-xl overflow-hidden" />
}
