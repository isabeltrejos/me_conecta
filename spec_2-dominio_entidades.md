# 2. Dominio, Entidades y Máquina de Estados

## 2.1 Zona Geográfica (`Zone`) y Sede Base
- **Sede base (`DepotConfig`):** coordenada configurable de inicio de turno (por defecto en **Sabaneta**, ej. `DEPOT_LAT`, `DEPOT_LNG`).
- **Entidad `Zone`:**
  - `code` (`string`, PK — ej. `"sabaneta"`, `"envigado"`, `"itagui"`, `"la_estrella"`, `"el_poblado"`, `"laureles"`)
  - `name` (`string`)
  - `polygon` (`Geometry(Polygon, 4326)` — cargado desde GeoJSON en PostGIS para clasificación automática punto-en-polígono)
  - `historical_avg_min` (`JSONB` / `float` — promedio histórico de duración por tipo de orden en la zona)

---

## 2.2 Técnico (`Technician`)
- `id` (`UUID`)
- `name` (`string`)
- `vehicle_type` (`"moto" | "camioneta"`)
- `has_heights_cert` (`bool` — certificado de trabajo en alturas)
- `max_routers` (`int` — tope fijo por jornada en el MVP, ej. `6` para moto, mayor para camioneta; sin reabastecimiento intermedio)
- `home_zone` (`string` — código de `Zone` de referencia blanda)
- `shift_start` / `shift_end` (`time` — ej. `08:00` a `17:00`)
- `lunch_start` / `lunch_duration_min` (`time` / `int` — ej. `12:30` / `60`)
- `start_location` (`lat`, `lng` — por defecto la sede base en Sabaneta)
- `current_location` (`lat`, `lng`, `accuracy_m`, `updated_at`)
- `status` (`"idle" | "en_route" | "on_site" | "delayed" | "on_lunch" | "offline"`)
- `speed_factor` (`float` — factor histórico de velocidad del técnico, default `1.0`)

---

## 2.3 Cliente (`Customer`)
Permite persistir datos de contacto y reutilizar ubicaciones verificadas al buscar clientes recurrentes en Soporte técnico / Daño.
- `id` (`UUID`)
- `name` (`string`)
- `phone_whatsapp` (`string`, indexado)
- `document_id` (`string`, nullable, indexado para búsqueda por cédula)
- `verified_address_raw` (`string`, nullable)
- `verified_address_hint` (`string`, nullable)
- `verified_location` (`lat`, `lng`, `updated_at`, nullable)
- `created_at` (`datetime`)

---

## 2.4 Orden de Servicio (`ServiceOrder`)
- `id` (`UUID`)
- `tracking_code` (`string`, único — código corto legible para seguimiento en vivo en `/portal/track/{tracking_code}`, ej. `"MEC-4821"`)
- `customer_id` (`UUID`, FK -> `Customer.id`)
- `order_type` (`"installation" | "support" | "relocation"`)
- `property_type` (`"casa" | "apartamento" | "local_pyme"`, nullable — relevante en `installation`)
- `priority` (`"standard" | "vip_pyme"` — si `property_type == "local_pyme"`, se asigna `"vip_pyme"` por defecto)
- `requires_heights` (`bool`)
- `requires_van` (`bool`)
- `routers_needed` (`int`, default `1`)
- `address_raw` (`string`)
- `address_hint` (`string` — referencia visual para el técnico, ej. *"frente a la panadería"*)
- `observations` (`string`, nullable — texto libre ingresado en portal, analizado por `HintParser`)
- `location` (`lat`, `lng`, `geo_confidence`: `"high" | "medium" | "verified_gps"`)
- `zone` (`string`, nullable — código de `Zone` inferido en PostGIS por intersección espacial)
- `time_window_start` / `time_window_end` (`datetime`)
- `estimated_duration_min` (`int` — calculada por ML o fallback por reglas)
- `scheduled_start_at` / `scheduled_end_at` (`datetime`, nullable — hora estimada por el solver)
- `actual_start_at` / `actual_end_at` (`datetime`, nullable — marcas reales reportadas por el técnico)
- `state` (`"pending" | "assigned" | "en_route" | "on_site" | "delayed" | "completed" | "cancelled"`)
- `assigned_tech_id` (`UUID`, nullable)
- `sequence_index` (`int`, nullable — posición `0, 1, 2...` dentro de las órdenes en estado `"assigned"` pendientes de iniciar del técnico; `null` si no está asignada o ya está activa/finalizada)
- `is_frozen` (`bool` — `true` si la orden está activa en `en_route`/`on_site`/`delayed` o si es la siguiente inmediata con `state == "assigned"` y `sequence_index == 0`)
- `needs_attention` (`bool`, default `false` — `true` si no cabe en optimización o requiere intervención manual, ej. retraso sin tiempo estimado)
- `attention_reason` (`string`, nullable — motivo claro para mostrar en la cola de excepciones de `/consola`)
- `created_at` / `updated_at` (`datetime`)

---

## 2.5 Máquina de Estados (`ServiceOrder.state` y `Technician.status`)

```text
  [pending] ──(Solver asigna)──▶ [assigned]
      ▲                              │
      │ (Solver reasigna/libera      │ (Técnico: "Iniciar ruta")
      │  si sequence_index >= 1)     ▼
      └────────────────────────── [en_route] ──(Técnico: "Llegué")──▶ [on_site]
                                      │                                   │
                                      │ (TECH_DELAY_REPORTED o            │ (TECH_DELAY_REPORTED o
                                      │  Watchdog DWELL_EXCEEDED)         │  DWELL_THRESHOLD_EXCEEDED)
                                      ▼                                   ▼
                                   [delayed] ◀────────────────────────────┘
                                      │
                                      │ (Técnico: "Completado")
                                      ▼
                                 [completed]

  * Cancelación: desde pending | assigned | en_route | on_site | delayed ──▶ [cancelled]
  * Excepción sin bloqueo de flujo: needs_attention = true puede convivir con pending o delayed.
```

**Sincronización con `Technician.status`:**
- Sin orden activa y fuera de almuerzo → `"idle"`
- Orden activa en `"en_route"` → `"en_route"`
- Orden activa en `"on_site"` → `"on_site"`
- Orden activa en `"delayed"` → `"delayed"`
- En horario/acción de almuerzo → `"on_lunch"`
- Desconectado / fin de turno → `"offline"`

---

## 2.6 Eventos Operativos y Notificaciones

### `DispatchEvent`
- `event_id` (`UUID`), `timestamp` (`datetime`), `event_type`:
  - `GPS_PING` (`tech_id`, `lat`, `lng`, `accuracy_m`)
  - `STATUS_CHANGED` (`order_id`, `tech_id`, `from_state`, `to_state`)
  - `TECH_DELAY_REPORTED` (`order_id`, `tech_id`, `extra_min_hint`: `30 | 60 | null`)
  - `DWELL_THRESHOLD_EXCEEDED` (`order_id`, `tech_id`, `elapsed_min`, `estimated_min`)
  - `PIN_CHECK_REQUIRED` (`order_id`, `tracking_code`, `geo_confidence`)
  - `PIN_VERIFIED` (`order_id`, `lat`, `lng`)
  - `ORDER_CANCELLED` (`order_id`, `reason`)
  - `URGENT_ORDER_CREATED` (`order_id`, `zone`, `priority`)
  - `REOPTIMIZATION_APPLIED` (`trigger`, `changes_summary`, `unassigned_orders`)

### `NotificationLog` (WhatsApp Simulado + Webhook Opcional)
- `id` (`UUID`), `order_id` (`UUID`), `customer_id` (`UUID`)
- `channel` (`"whatsapp_sim" | "webhook"`)
- `event_type` (`string` — ej. `"ORDER_CREATED"`, `"PIN_CHECK_LINK"`, `"TECH_EN_ROUTE"`, `"ETA_UPDATED"`)
- `message` (`string` — texto legible al cliente)
- `payload` (`JSONB`)
- `status` (`"simulated" | "sent" | "failed"`)
- `created_at` (`datetime`)
