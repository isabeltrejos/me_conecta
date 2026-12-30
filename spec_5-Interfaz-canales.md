# 5. Interfaces, Canales y Contratos API/WebSocket

Todo el frontend vive en un **único proyecto `frontend/`** (`React + TypeScript + Vite + Tailwind CSS + Lucide Icons + MapLibre GL JS + OpenFreeMap`), compartiendo tipos, cliente HTTP/WS y componentes de mapa entre tres rutas independientes: `/portal`, `/tecnico` y `/consola`.

---

## 5.1 App Móvil / PWA para Técnicos (`/tecnico`)
- **Acceso MVP:** selector rápido de técnico / PIN básico de prueba (sin flujo complejo de login/JWT en Fase 1–2).
- **Telemetría GPS:** construida con `vite-plugin-pwa` y `navigator.geolocation.watchPosition()`, enviando `GPS_PING` cada **5–10 s** cuando el técnico está `en_route` o `on_site` (expuesta con HTTPS vía `cloudflared` para pruebas reales en calle).
- **Vista del día:**
  - Muestra estado actual del técnico (incluyendo botón/estado de almuerzo `on_lunch`) y lista ordenada de sus órdenes del día con `address_raw`, `address_hint`, `observations` y badge de `is_frozen`.
  - Botones grandes pensados para uso rápido en calle:
    - **Iniciar ruta** (`en_route`)
    - **Llegué** (`on_site` — captura coordenada GPS real para mejorar `location` / `verified_gps`)
    - **Retrasado** (opciones rápidas: `+30 min`, `+60 min`, `Sin tiempo estimado`)
    - **Completado** (`completed`)

---

## 5.2 Torre de Control Web (`/consola`)
- **Acceso MVP:** acceso directo con PIN/token básico de operador para pruebas ágiles.
- **Mapa interactivo (MapLibre GL JS + OpenFreeMap):**
  - Polígonos de las 6 zonas iniciales (`sabaneta`, `envigado`, `itagui`, `la_estrella`, `el_poblado`, `laureles`) y pin de sede base en Sabaneta.
  - Pines en tiempo real de técnicos (color/icono por `status`), rutas planificadas y órdenes pendientes/activas.
- **Panel lateral y acciones operativas:**
  - Lista de técnicos con su carga de routers (`usados / max_routers`) y orden actual.
  - Alertas en vivo: retrasos (`DWELL_THRESHOLD_EXCEEDED`, `TECH_DELAY_REPORTED`), reasignaciones (`REOPTIMIZATION_APPLIED`) y alertas de **Pin Check pendiente** (`geo_confidence == "medium"`).
  - Cola de excepciones (`needs_attention == true`) mostrando `attention_reason` para asignación o ajuste manual.
  - Botón manual **"Ejecutar planificación del día"** (complementario al cron de las 06:00 a. m.) y botón **"Reoptimizar ahora"**.
  - Simulador integrado para generar datos semilla e inyectar eventos en pruebas (retraso, cancelación, orden urgente, nuevo técnico).
  - Feed visible de **Notificaciones al Cliente** (`NotificationLog`).

---

## 5.3 Notificaciones al Cliente (100 % Simuladas en MVP + Webhook)
- Sin integración real con WhatsApp Business API en el MVP.
- Cada evento relevante (confirmación de orden, enlace de Pin Check, técnico en camino, cambio de ventana/técnico por reoptimización) persiste un registro en `NotificationLog`, se muestra en tiempo real en `/consola` y opcionalmente se reenvía a una URL `WEBHOOK_URL` configurable.

---

## 5.4 Portal de Solicitud de Servicio y Seguimiento (`/portal`)
Interfaz web responsiva (pensada tanto para el cliente final como para un asesor de atención en modo rápido) con un máximo de **5 pasos/datos visibles**:

1. **Datos de contacto:** Nombre completo y número de WhatsApp.
2. **Tipo de solicitud:**
   - **Instalación nueva:** despliega selector rápido (`Casa` | `Apartamento / Unidad` | `Local / Pyme`). Seleccionar **`Local / Pyme`** asigna `priority = "vip_pyme"` por defecto y habilita la **Ventana 2h Pyme**.
   - **Soporte técnico / Daño:** permite buscar por cédula o teléfono (`GET /api/customers/lookup`) si ya es cliente, precargando dirección y ubicación verificada.
   - **Traslado.**
3. **Ubicación inteligente (embudo de 2 pasos):**
   - Input de dirección formal + campo separado de referencia visual (`address_hint`, ej. *"Frente a la panadería, edificio ladrillo rojo"*).
   - Confirmación en mapa MapLibre: al geocodificar con Photon o pulsar **"Usar mi ubicación actual"**, muestra un pin arrastrable para ubicarlo exactamente sobre el techo o portería.
   - Resultado: si ajusta el pin o usa GPS → `geo_confidence = "verified_gps"`; si deja solo texto ambiguo → `geo_confidence = "medium"` y dispara **Pin Check automático** (enlace en `/portal/track/{tracking_code}` con pin ajustable + mensaje WhatsApp simulado + alerta en `/consola`).
4. **Franja horaria preferida (disponibilidad real):**
   - Selector visual (`Mañana 8:00 a. m. – 12:00 m.`, `Tarde 1:00 p. m. – 5:00 p. m.`, o `Ventana 2h Pyme` cuando aplique).
   - El backend calcula cupos disponibles por zona y franja mediante una heurística rápida (capacidad disponible de técnicos en la zona vs. minutos/órdenes ya agendadas en esa franja) antes de confirmar.
5. **Observaciones opcionales (texto libre):**
   - Ej. *"3er piso, sin ducto interno, portería pide cédula"*. `HintParser` analiza palabras clave para sugerir `requires_heights` o ajustar riesgo de duración.

**Flujo tras enviar (`POST /api/orders`):**
- Normalización de dirección, geocodificación, clasificación de zona en PostGIS y cálculo de `estimated_duration_min` (ML / fallback).
- Si la orden es para **mañana o días futuros** → queda en `state = "pending"` para la optimización maestra de las 06:00 a. m.
- Si es un **daño/solicitud urgente para hoy** → emite `URGENT_ORDER_CREATED` y evalúa inserción inmediata en las órdenes no congeladas (`sequence_index >= 1` o huecos libres) de la zona.
- Redirige a pantalla de confirmación con **`tracking_code`** y acceso a **`/portal/track/{tracking_code}`** (vista en vivo de estado, franja estimada y ajuste de Pin Check si estaba pendiente).

---

## 5.5 Contratos REST y WebSocket (MVP)

### Endpoints REST
| Módulo | Método y Ruta | Descripción |
| :--- | :--- | :--- |
| **Sistema** | `GET /api/health` | Estado de API, PostgreSQL/PostGIS, Redis y Valhalla |
| **Zonas** | `GET /api/zones` | Polígonos GeoJSON de las 6 zonas iniciales y sede base |
| **Portal** | `GET /api/customers/lookup?query=...` | Busca cliente por cédula o WhatsApp y retorna ubicación verificada |
| **Portal** | `GET /api/slots/availability?zone=...&date=...&priority=...` | Disponibilidad estimada por franja (heurística capacidad vs carga) |
| **Portal** | `POST /api/orders` | Crea cliente/orden, geocodifica, estima duración y decide despacho |
| **Tracking** | `GET /api/orders/track/{tracking_code}` | Estado en vivo, franja estimada y estado de Pin Check |
| **Tracking** | `PATCH /api/orders/track/{tracking_code}/pin` | Ajusta `(lat, lng)` del Pin Check → `geo_confidence = "verified_gps"` |
| **Técnico** | `GET /api/technicians` | Lista técnicos (selector rápido en `/tecnico` y panel en `/consola`) |
| **Técnico** | `GET /api/technicians/{tech_id}/orders` | Agenda del día del técnico ordenada (activa + `sequence_index`) |
| **Técnico** | `POST /api/technicians/{tech_id}/gps` | Registra `GPS_PING` (`lat`, `lng`, `accuracy_m`) en Redis + broadcast WS |
| **Técnico** | `POST /api/technicians/{tech_id}/status` | Cambia estado operativo del técnico (ej. `on_lunch`, `idle`, `offline`) |
| **Técnico** | `POST /api/orders/{order_id}/status` | Transición rápida: `en_route`, `on_site` (opcional GPS), `completed` |
| **Técnico** | `POST /api/orders/{order_id}/delay` | Reporta `TECH_DELAY_REPORTED` (`extra_min_hint`: `30 \| 60 \| null`) |
| **Consola** | `GET /api/dispatch/state` | Snapshot completo: técnicos, órdenes, excepciones y métricas |
| **Consola** | `POST /api/dispatch/plan-day` | Disparo manual de la planificación maestra del día |
| **Consola** | `POST /api/dispatch/reoptimize` | Disparo manual de reoptimización respetando `is_frozen` |
| **Consola** | `POST /api/orders/{order_id}/assign` | Asignación/rescate manual desde cola `needs_attention` |
| **Consola** | `POST /api/orders/{order_id}/cancel` | Cancela orden y dispara reoptimización si corresponde |
| **Consola** | `GET /api/notifications` | Lista últimas notificaciones simuladas / webhooks |
| **Simulador** | `POST /api/simulator/seed` | Genera flota y órdenes sintéticas en Sabaneta y Valle de Aburrá |
| **Simulador** | `POST /api/simulator/inject-event` | Inyecta retraso, cancelación, orden urgente o nuevo técnico |

### Canales WebSocket
- **`WS /ws/console`**
  - Emite eventos en tiempo real hacia `/consola`:
    - `GPS_PING` (`tech_id`, `lat`, `lng`, `updated_at`)
    - `ORDER_UPDATED` (orden completa o delta de `state`, `assigned_tech_id`, `sequence_index`, `is_frozen`, `needs_attention`, `scheduled_start_at`)
    - `TECH_UPDATED` (`tech_id`, `status`, `current_location`)
    - `ALERT_RAISED` (`type`: `"DWELL_THRESHOLD_EXCEEDED" | "TECH_DELAY_REPORTED" | "PIN_CHECK_REQUIRED" | "NEEDS_ATTENTION"`, `payload`)
    - `REOPTIMIZATION_APPLIED` (`trigger`, `changes_summary`, `unassigned_orders`)
    - `NOTIFICATION_LOGGED` (nuevo registro de `NotificationLog`)
- **`WS /ws/technician/{tech_id}`**
  - Emite actualizaciones hacia `/tecnico` cuando cambia la ruta asignada del técnico (`ROUTE_UPDATED`), entra una orden urgente en su cola no congelada o se ajusta su agenda tras reoptimización.
