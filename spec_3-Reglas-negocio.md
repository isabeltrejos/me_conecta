# 3. Reglas de Negocio, Restricciones y Ventana Congelada

## 3.1 Restricciones Duras (Inviolables)
Ninguna solución generada por el optimizador puede violar estas reglas; si una orden no cabe cumpliéndolas, permanece en `state = "pending"` con `needs_attention = true`.

1. **Compatibilidad de habilidades:**
   - Si `order.requires_heights == true` → `tech.has_heights_cert == true`.
2. **Compatibilidad de vehículo:**
   - Si `order.requires_van == true` → `tech.vehicle_type == "camioneta"`.
3. **Capacidad de equipos (tope fijo por jornada en MVP):**
   - La suma de `routers_needed` de todas las órdenes asignadas/completadas por un técnico en la jornada debe ser `<= tech.max_routers`.
   - No se modela reabastecimiento intermedio en el MVP.
4. **Jornada laboral y sede base:**
   - Al inicio del turno (`tech.shift_start`), el técnico parte desde la sede/bodega base configurable en Sabaneta (`tech.start_location`).
   - En reoptimizaciones durante el día, la ruta pendiente parte desde la ubicación actual o el fin estimado de la orden congelada del técnico.
   - El fin estimado de la última orden del técnico (`scheduled_end_at`) **no puede exceder `tech.shift_end`** (no se exige regresar a la sede base antes de `shift_end`).
5. **Bloqueo de almuerzo:**
   - El intervalo `[tech.lunch_start, tech.lunch_start + tech.lunch_duration_min]` es tiempo no disponible en el optimizador: no se programan visitas ni traslados superpuestos a esa franja.
6. **No solapamiento y tiempos de viaje reales:**
   - Las visitas de un mismo técnico no se superponen y respetan los tiempos de desplazamiento calculados por Valhalla (`RoutingService`) según el perfil de vehículo (`moto` o `camioneta`).
7. **Inmutabilidad de ventana congelada:**
   - Las órdenes con `is_frozen == true` no pueden cambiar de `assigned_tech_id` ni ser removidas de la cabecera inmediata del técnico.

---

## 3.2 Restricciones Blandas (Penalizaciones en Función Objetivo)
Estas reglas guían al solver para preferir mejores rutas sin bloquear la factibilidad:

1. **Ventanas horarias del cliente (`time_window_start` .. `time_window_end`):**
   - Llegar antes de `time_window_start` genera tiempo de espera (costo bajo/moderado).
   - Superar `time_window_end` aplica penalización alta si `priority == "standard"`, y penalización **significativamente mayor** si `priority == "vip_pyme"`.
2. **Zonificación blanda (`soft zoning`):**
   - Asignar órdenes cuya `order.zone == tech.home_zone` tiene costo base nulo/bajo.
   - Cruzar a otra zona aplica una penalización moderada (se permite cuando falta capacidad local o por desborde).
3. **Estabilidad (`stability penalty`):**
   - Cambiar de técnico una orden que ya estaba en `state == "assigned"` (no congelada, `sequence_index >= 1`) suma una penalización extra para evitar reasignaciones triviales por mejoras marginales de pocos minutos.

---

## 3.3 Horizonte Rodante y Regla Exacta de Ventana Congelada
Para evitar inestabilidad operativa en campo mientras el técnico ya se desplaza o trabaja:

- **Distinción de estados:**
  - Las órdenes **sin técnico** están en `state = "pending"`.
  - Las órdenes **ya asignadas a la cola futura** de un técnico tienen `state = "assigned"` y un `sequence_index` (`0, 1, 2, ...`) ordenado cronológicamente.
- **Órdenes congeladas (`is_frozen = true`):**
  1. La orden **activa** del técnico (`state` en `"en_route"`, `"on_site"` o `"delayed"`).
  2. La **siguiente orden inmediata asignada** (`state == "assigned"` con `sequence_index == 0` dentro de las órdenes pendientes de iniciar del técnico).
- **Órdenes reoptimizables (`is_frozen = false`):**
  - Únicamente las órdenes en `state == "assigned"` con `sequence_index >= 1` y las órdenes en `state == "pending"` sin asignar.
- **Propagación de tiempos:**
  - Si la orden activa se retrasa (`delayed`), sus nuevos tiempos estimados empujan el inicio disponible del técnico para calcular el `scheduled_start_at` de su `sequence_index == 0` (manteniendo el vínculo técnico-orden congelado, pero actualizando ETAs y permitiendo reasignar de `sequence_index >= 1` en adelante si la cadena ya no cabe en `shift_end` o ventanas).

---

## 3.4 Reglas de Degradación Elegante y Atención Manual
- Si una orden nueva o reoptimizable no puede insertarse en ninguna ruta sin violar restricciones duras:
  - Conserva `state = "pending"`, `assigned_tech_id = null`, `sequence_index = null`.
  - Se marca `needs_attention = true` y se llena `attention_reason` (ej. `"Sin técnico con certificado de alturas disponible en ventana"` o `"Capacidad de routers agotada para la jornada"`).
- Si un técnico reporta retraso con `extra_min_hint = null` (*"Sin tiempo estimado"*):
  - Se extiende la duración estimada de la orden activa en **+45 min** para recalcular rutas y se activa `needs_attention = true` con motivo `"Técnico reportó retraso sin tiempo estimado"` para alertar a los monitores en `/consola`.
