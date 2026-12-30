export type VehicleType = 'moto' | 'camioneta'
export type TechStatus = 'idle' | 'en_route' | 'on_site' | 'delayed' | 'on_lunch' | 'offline'
export type OrderState =
  | 'pending'
  | 'assigned'
  | 'en_route'
  | 'on_site'
  | 'delayed'
  | 'completed'
  | 'cancelled'

export interface DepotInfo {
  name: string
  lat: number
  lng: number
}

export interface Technician {
  id: string
  name: string
  vehicle_type: VehicleType
  has_heights_cert: boolean
  max_routers: number
  used_routers: number
  home_zone: string
  shift_start: string
  shift_end: string
  lunch_start: string
  lunch_duration_min: number
  start_lat: number
  start_lng: number
  current_lat: number
  current_lng: number
  status: TechStatus
  speed_factor: number
}

export interface ServiceOrder {
  id: string
  tracking_code: string
  customer_id: string
  customer_name: string
  customer_phone: string
  order_type: 'installation' | 'support' | 'relocation'
  property_type: 'casa' | 'apartamento' | 'local_pyme' | null
  priority: 'standard' | 'vip_pyme'
  requires_heights: boolean
  requires_van: boolean
  routers_needed: number
  address_raw: string
  address_hint: string
  observations: string | null
  lat: number
  lng: number
  geo_confidence: 'high' | 'medium' | 'verified_gps'
  zone: string | null
  time_window_start: string
  time_window_end: string
  estimated_duration_min: number
  scheduled_start_at: string | null
  scheduled_end_at: string | null
  state: OrderState
  assigned_tech_id: string | null
  sequence_index: number | null
  is_frozen: boolean
  needs_attention: boolean
  attention_reason: string | null
}

export interface DispatchState {
  depot: DepotInfo
  technicians: Technician[]
  orders: ServiceOrder[]
  exceptions: ServiceOrder[]
  events: Array<{
    event_id: string
    timestamp: string
    event_type: string
    payload: Record<string, unknown>
  }>
  notifications: Array<{
    id: string
    event_type: string
    message: string
    created_at: string
  }>
  metrics: {
    total_orders: number
    assigned_orders: number
    pending_orders: number
    exceptions_count: number
    active_technicians: number
  }
}

export interface ZonesResponse {
  depot: DepotInfo
  zones: GeoJSON.FeatureCollection
}
