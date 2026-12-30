# 4. Motores del Sistema (Sin LLM en Runtime)

## 4.1 Motor de Rutas y Distancias (`RoutingService`)
- **Implementación fija:** Contenedor Docker con **Valhalla** cargado con el extracto OpenStreetMap de Colombia (Geofabrik).
- **Entrada:** Lista de coordenadas `[(lat, lng), ...]` y perfil de vehículo:
  - `motorcycle` cuando `tech.vehicle_type == "moto"`
  - `auto` cuando `tech.vehicle_type == "camioneta"`
- **Salida:** Matriz de tiempos de viaje (`segundos`) y distancias (`metros`) entre todos los pares de puntos.
- **Caché y Respaldo:**
  - Caché en Redis / PostgreSQL para pares o submatrices frecuentes con el fin de acelerar reoptimizaciones locales.
  - Fallback por distancia geodésica + factor de sinuosidad/velocidad urbana en caso de caída temporal de Valhalla.

---

## 4.2 Geocodificación y Enriquecimiento (`GeocodingService` y `HintParser`)
- **Geocodificación (`GeocodingService`):**
  - Consulta a la API pública de **Photon** (basada en OSM, tolerante a búsquedas parciales y typos) con sesgo geográfico al Valle de Aburrá.
  - **Caché local en PostgreSQL:** almacena direcciones normalizadas y sus coordenadas resueltas para evitar llamadas repetidas.
  - **Fallback:** si Photon falla o no hay red, soporta entrada directa de coordenadas, búsqueda aproximada en caché local y catálogo sintético de direcciones del simulador.
- **Clasificación Espacial (`PostGIS`):**
  - Toda coordenada `(lat, lng)` se cruza contra los polígonos GeoJSON de `Zone` (`sabaneta`, `envigado`, `itagui`, `la_estrella`, `el_poblado`, `laureles`) para asignar `order.zone` automáticamente.
- **Extractor Ligero de Pistas (`HintParser`):**
  - Implementado con expresiones regulares (`re`) + `RapidFuzz` (sin LLMs).
  - Analiza `observations` y `address_hint` para detectar palabras clave (ej. `"poste"`, `"3er piso"`, `"techo"`, `"terraza"`, `"sin ducto"`, `"fachada"`) y sugerir `requires_heights = true` o ajustar el riesgo de duración.

---

## 4.3 Modelo de Duración (`DurationPredictor`)
- **Tipo (Fase 3):** Modelo tabular **LightGBM** (`lightgbm` + `scikit-learn` + `joblib`) entrenado con dataset histórico o simulador calibrado.
- **Features mínimas:**
  `order_type`, `property_type`, `requires_heights`, `requires_van`, `routers_needed`, `zone`, `hour_of_day`, `day_of_week`, `tech_speed_factor`, `historical_zone_avg_min`, `has_height_hint`.
- **Salida:** `estimated_duration_min` (y percentil 80 opcional como umbral base del watchdog).
- **Fallback (Fases 1–2 o ausencia de modelo):**
  - Reglas determinísticas por `order_type`: `support: 40 min`, `installation: 75 min`, `relocation: 60 min`, más ajustes aditivos por `requires_heights` (`+15 min`), `requires_van` (`+10 min`) y `routers_needed > 1` (`+10 min` por equipo extra).

---

## 4.4 Optimizador de Asignación (`SolverService`)
- **Librería:** Google OR-Tools (`RoutingModel` / CP-SAT) modelando VRPTW con dimensiones de capacidad (`max_routers`), bloqueos de almuerzo, habilidades/vehículo y ventana congelada.
- **Función objetivo (minimizar):**
  1. Tiempo total de viaje + espera.
  2. Penalización por llegadas tarde respecto a `time_window_end` (ponderada por `priority`, mucho mayor en `vip_pyme`).
  3. Penalización por operar fuera de `tech.home_zone` (*soft zoning*).
  4. Penalización por reasignar órdenes `assigned` no congeladas (*stability penalty*).
  5. Penalización muy alta por dejar órdenes sin asignar (para priorizar asignación factible antes que `pending`).
- **Tiempos de cómputo y control de ráfagas:**
  - **Límite de ejecución del solver:** máximo **5 segundos** por corrida en reoptimizaciones en vivo.
  - **Cooldown / debounce:** mínimo **30–60 segundos** entre reoptimizaciones automáticas (gestionado con lock/timestamp en Redis) para evitar lanzamientos en ráfaga ante múltiples eventos consecutivos.
- **Disparadores:**
  - **Planificación maestra diaria:** cron en APScheduler a las **6:00 a. m.** + botón manual *"Ejecutar planificación del día"* en `/consola`.
  - **Reoptimización en vivo:** `URGENT_ORDER_CREATED`, `ORDER_CANCELLED`, `TECH_DELAY_REPORTED`, `DWELL_THRESHOLD_EXCEEDED` y alta/disponibilidad de técnico.

---

## 4.5 Detector de Retrasos (`Watchdog`)
- **Ejecución periódica:** job de APScheduler cada **60 segundos**.
- **Regla pasiva (permanencia en sitio):**
  - Evalúa órdenes en estado `on_site`.
  - Si `elapsed_min > estimated_duration_min * 1.15` (o supera el percentil 80 / margen configurado, ej. `+20 min`), marca la orden y al técnico como `delayed`, emite `DWELL_THRESHOLD_EXCEEDED` y dispara **reoptimización automática** (sujeta al cooldown de 30–60 s y límite de 5 s).
- **Regla activa (`TECH_DELAY_REPORTED` desde `/tecnico`):**
  - Si `extra_min_hint` es `30` o `60`: suma esos minutos a la duración esperada de la orden activa, cambia estado a `delayed` y dispara reoptimización.
  - Si `extra_min_hint` es `null` (*"Sin tiempo estimado"*): extiende la duración esperada en **+45 min**, cambia estado a `delayed`, activa `needs_attention = true` con motivo `"Técnico reportó retraso sin tiempo estimado"` para alertar en `/consola`, y dispara reoptimización.

---

## 4.6 Simulador Sintético y Replay (`SimulatorService`)
- Genera técnicos (motos y camionetas, con/sin alturas, turnos y almuerzos), clientes y órdenes realistas dentro de los 6 polígonos iniciales del Valle de Aburrá (con mayor densidad en Sabaneta).
- Permite inyectar escenarios de prueba desde `/consola` o CLI (retrasos, cancelaciones, órdenes urgentes `vip_pyme`, nuevos técnicos) para validar la ventana congelada y la reasignación.
