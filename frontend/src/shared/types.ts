export type VehicleType = 'moto' | 'camioneta'
export type TechStatus = 'idle' | 'en_route' | 'on_site' | 'delayed' | 'on_lunch' | 'offline'
export type OrderType = 'installation' | 'support' | 'relocation'
export type PropertyType = 'casa' | 'apartamento' | 'local_pyme'
export type Priority = 'standard' | 'vip_pyme'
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
  order_type: OrderType
  property_type: PropertyType | null
  priority: Priority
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

export interface NotificationItem {
  id: string
  order_id?: string
  customer_id?: string
  channel?: string
  event_type: string
  message: string
  status?: string
  created_at: string
}

export interface DispatchEventItem {
  event_id: string
  timestamp: string
  event_type: string
  payload: Record<string, unknown>
}

export interface LiveAlert {
  id: string
  type: 'DWELL_THRESHOLD_EXCEEDED' | 'TECH_DELAY_REPORTED' | 'PIN_CHECK_REQUIRED' | 'NEEDS_ATTENTION' | string
  timestamp: string
  payload: Record<string, unknown>
}

export interface DispatchState {
  depot: DepotInfo
  technicians: Technician[]
  orders: ServiceOrder[]
  exceptions: ServiceOrder[]
  events: DispatchEventItem[]
  notifications: NotificationItem[]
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

export interface SlotOption {
  id: string
  label: string
  start_hour: number
  end_hour: number
  available: boolean
  remaining_capacity_min: number
}

export interface CustomerLookupResult {
  found: boolean
  customer: {
    id: string
    name: string
    phone_whatsapp: string
    document_id: string
    verified_address_raw: string
    verified_address_hint: string
    verified_lat: number
    verified_lng: number
  } | null
}

export interface CreateOrderPayload {
  customer_name: string
  phone_whatsapp: string
  document_id?: string
  order_type: OrderType
  property_type?: PropertyType
  priority?: Priority
  requires_heights?: boolean
  requires_van?: boolean
  routers_needed?: number
  address_raw: string
  address_hint?: string
  observations?: string
  lat?: number
  lng?: number
  pin_adjusted?: boolean
  time_window_start: string
  time_window_end: string
  is_urgent_today?: boolean
}

export interface CreateOrderResponse {
  order: ServiceOrder
  tracking_url: string
  pin_check_required: boolean
  detected_hints: string[]
}

export interface WsMessage<T = Record<string, unknown>> {
  type: string
  payload: T
}
