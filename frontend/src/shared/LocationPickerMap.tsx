import { useEffect, useRef } from 'react'
import * as maplibregl from 'maplibre-gl'

const OPENFREEMAP_STYLE = 'https://tiles.openfreemap.org/styles/liberty'

interface LocationPickerMapProps {
  lat: number
  lng: number
  onChange: (lat: number, lng: number) => void
  zonesGeoJson?: GeoJSON.FeatureCollection | null
  heightClassName?: string
}

export function LocationPickerMap({
  lat,
  lng,
  onChange,
  zonesGeoJson = null,
  heightClassName = 'h-64',
}: LocationPickerMapProps) {
  const containerRef = useRef<HTMLDivElement | null>(null)
  const mapRef = useRef<maplibregl.Map | null>(null)
  const markerRef = useRef<maplibregl.Marker | null>(null)
  const onChangeRef = useRef(onChange)
  onChangeRef.current = onChange

  useEffect(() => {
    if (!containerRef.current || mapRef.current) return

    const map = new maplibregl.Map({
      container: containerRef.current,
      style: OPENFREEMAP_STYLE,
      center: [lng, lat],
      zoom: 14,
    })
    map.addControl(new maplibregl.NavigationControl(), 'top-right')

    const marker = new maplibregl.Marker({ draggable: true, color: '#0ea5e9' })
      .setLngLat([lng, lat])
      .addTo(map)

    marker.on('dragend', () => {
      const pos = marker.getLngLat()
      onChangeRef.current(Number(pos.lat.toFixed(6)), Number(pos.lng.toFixed(6)))
    })

    map.on('click', (e: maplibregl.MapMouseEvent) => {
      marker.setLngLat([e.lngLat.lng, e.lngLat.lat])
      onChangeRef.current(Number(e.lngLat.lat.toFixed(6)), Number(e.lngLat.lng.toFixed(6)))
    })

    mapRef.current = map
    markerRef.current = marker

    return () => {
      marker.remove()
      map.remove()
      markerRef.current = null
      mapRef.current = null
    }
    // Solo inicializar mapa una vez
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    if (markerRef.current) {
      markerRef.current.setLngLat([lng, lat])
    }
    if (mapRef.current) {
      mapRef.current.easeTo({ center: [lng, lat], duration: 350 })
    }
  }, [lat, lng])

  useEffect(() => {
    const map = mapRef.current
    if (!map || !zonesGeoJson) return
    const drawZones = () => {
      if (!map.getSource('picker-zones')) {
        map.addSource('picker-zones', { type: 'geojson', data: zonesGeoJson })
        map.addLayer({
          id: 'picker-zones-line',
          type: 'line',
          source: 'picker-zones',
          paint: { 'line-color': '#38bdf8', 'line-width': 1.2, 'line-dasharray': [3, 2] },
        })
      }
    }
    if (map.isStyleLoaded()) {
      drawZones()
    } else {
      map.once('load', drawZones)
    }
  }, [zonesGeoJson])

  return (
    <div className={`${heightClassName} w-full overflow-hidden rounded-xl border border-slate-700`}>
      <div ref={containerRef} className="h-full w-full" />
    </div>
  )
}
