# 1. Visión, Alcance y Arquitectura del MVP

## 1.1 Propósito
Sistema de despacho inteligente y monitoreo en tiempo real para operaciones de campo (instalaciones, traslados y soportes de fibra óptica). Combina predicción de duración, optimización matemática con restricciones y ventana congelada, monitoreo geoespacial en vivo y reasignación automática ante retrasos, **sin depender de LLMs en tiempo de ejecución ni servicios de mapas o ruteo de pago**.

---

## 1.2 Cobertura Geográfica Inicial
- **Sede / bodega base configurable:** ubicada por defecto en **Sabaneta** (punto de inicio de jornada para la flota).
- **Zonas operativas iniciales (polígonos GeoJSON en PostGIS):**
  - `sabaneta` (Sabaneta — zona piloto principal)
  - `envigado` (Envigado)
  - `itagui` (Itagüí)
  - `la_estrella` (La Estrella)
  - `el_poblado` (El Poblado, Medellín)
  - `laureles` (Laureles, Medellín)

---

## 1.3 Fases de Entrega y Criterios de Aceptación

### Fase 1 — Core Matemático + Mapa Base
**Alcance:** Generador de datos sintéticos en Sabaneta y las 6 zonas del Valle de Aburrá, motor de ruteo Valhalla en Docker, modelo base de datos PostgreSQL/PostGIS + Redis, optimizador VRPTW con OR-Tools y visualización inicial de rutas/zonas en `/consola` con MapLibre GL JS.

**Criterios de aceptación (Fase 1):**
1. El contenedor de **Valhalla** responde matrices de tiempo y distancia diferenciadas para perfil `motorcycle` (`moto`) y `auto` (`camioneta`).
2. Los polígonos GeoJSON de las 6 zonas están cargados en PostGIS y cualquier coordenada `(lat, lng)` dentro de cobertura se clasifica automáticamente en su `zone`.
3. El optimizador (`SolverService`) genera rutas factibles sin violar ninguna restricción dura (`requires_heights`, `requires_van`, `max_routers`, almuerzo, `shift_end`, no solapamiento).
4. Las órdenes que no caben en ninguna ruta sin violar restricciones duras conservan estado `pending` y se marcan con `needs_attention = true` y `attention_reason` descriptivo.
5. Suite de tests en `pytest` valida restricciones duras, soft zoning, stability penalty y ventana congelada (`is_frozen`).

### Fase 2 — Tiempo Real + Prueba en Calle
**Alcance:** Frontend unificado (`frontend/`) con las 3 rutas (`/portal`, `/tecnico` PWA, `/consola`), WebSockets nativos + Redis Pub/Sub, Watchdog cada 60 s, reoptimización con ventana congelada (límite de solver 5 s y cooldown/debounce 30–60 s), Pin Check automático, notificaciones simuladas + webhook opcional, y túnel HTTPS (`cloudflared`) para pruebas GPS reales en calle.

**Criterios de aceptación (Fase 2):**
1. Un cliente o asesor crea una orden en `/portal` (con mapa interactivo y pin arrastrable o Pin Check automático) y recibe un `tracking_code` funcional en `/portal/track/{tracking_code}`.
2. La PWA `/tecnico` (acceso rápido por selector/PIN) transmite `GPS_PING` cada 5–10 s cuando está `en_route` o `on_site` y permite cambiar estados (`en_route`, `on_site`, `delayed`, `on_lunch`, `completed`).
3. El Watchdog se ejecuta cada 60 s, detecta excesos de permanencia (`DWELL_THRESHOLD_EXCEEDED`) y dispara reoptimización automática respetando el cooldown de 30–60 s y el timeout de 5 s del solver.
4. Durante cualquier reoptimización en vivo, las órdenes congeladas (`en_route`/`on_site`/`delayed` y la siguiente `assigned` con `sequence_index == 0`) **no** cambian de técnico ni pierden su compromiso inmediato.
5. `/consola` refleja en tiempo real ubicación GPS, estados, alertas (`Pin Check`, retrasos, `needs_attention`), logs simulados de WhatsApp y permite ejecutar manualmente *"Ejecutar planificación del día"* o inyectar eventos de prueba.

### Fase 3 — Predicción ML + Enriquecimiento Histórico
**Alcance:** Modelo tabular LightGBM para estimar `estimated_duration_min` (y percentil 80 para umbrales del watchdog), cálculo de métricas históricas por zona en PostGIS y evaluación comparativa frente al fallback por reglas.

**Criterios de aceptación (Fase 3):**
1. Pipeline de entrenamiento (`backend/ml/`) genera y serializa el modelo con `joblib` a partir de histórico/simulador calibrado.
2. En evaluación offline, el modelo LightGBM mejora el error (MAE/RMSE) frente al fallback determinístico por `order_type`.
3. `POST /api/orders` utiliza el predictor ML en inferencia en < 50 ms y cae al fallback por reglas automáticamente si el artefacto del modelo no está disponible.

---

## 1.4 Estructura del Proyecto

```text
Meconecta/
├── backend/                     # Python 3.11+ (FastAPI)
│   ├── api/                     # Endpoints REST y WebSockets (/ws/console, /ws/technician/{id})
│   ├── domain/                  # Entidades, enums, máquina de estados, reglas y HintParser
│   ├── ml/                      # Entrenamiento, evaluación e inferencia LightGBM (DurationPredictor)
│   ├── optimizer/               # Wrapper de OR-Tools VRPTW (planificación maestra + reoptimización)
│   ├── routing/                 # Cliente Valhalla + GeocodingService (Photon + caché PG)
│   ├── simulator/               # Generador de datos sintéticos en Sabaneta/Valle de Aburrá + replay
│   ├── jobs/                    # APScheduler (Watchdog 60 s + planificación diaria 06:00 a. m.)
│   └── tests/                   # Tests Pytest (restricciones, ventana congelada, watchdog, API)
├── frontend/                    # Proyecto único React + TypeScript + Vite
│   └── src/
│       ├── shared/              # Cliente REST/WS, tipos TS y componentes compartidos de MapLibre
│       ├── pages/portal/        # Ruta /portal (solicitud de servicio + tracking + Pin Check)
│       ├── pages/tecnico/       # Ruta /tecnico (PWA móvil: GPS + botones rápidos)
│       └── pages/consola/       # Ruta /consola (Torre de Control: mapa + colas + simulador)
├── docker-compose.yml           # PostgreSQL 16/PostGIS, Redis, Valhalla y Backend
├── spec_1-Vision-Alcance.md     # Visión, fases, estructura y stack
├── spec_2-dominio_entidades.md  # Entidades, máquina de estados y eventos
├── spec_3-Reglas-negocio.md     # Restricciones duras, blandas y ventana congelada
├── spec_4-Motores-Sistema.md    # Motores (Valhalla, Photon, ML, OR-Tools, Watchdog, Simulador)
└── spec_5-Interfaz-canales.md   # Flujos UI (/portal, /tecnico, /consola) y contratos REST/WS
```

---

## 1.5 Stack Tecnológico (100 % Fijo)

| Capa | Tecnología elegida | Propósito |
| :--- | :--- | :--- |
| **Backend & API** | Python 3.11+, FastAPI, Pydantic v2 | API REST tipada y validación de dominio |
| **Tiempo Real** | WebSockets nativos de FastAPI + Redis Pub/Sub | Telemetría GPS y eventos en vivo a `/consola` y `/tecnico` |
| **Tareas Periódicas** | APScheduler | Watchdog cada 60 s y planificación maestra a las 06:00 a. m. |
| **Optimización (VRPTW)** | Google OR-Tools (`RoutingModel` / CP-SAT) | Asignación inicial y reoptimización con ventana congelada |
| **ML Tabular (Fase 3)** | LightGBM, scikit-learn, joblib, NumPy, Pandas | Predicción de duración real sin LLMs |
| **Parser de Pistas** | `re` + RapidFuzz | Extracción de alertas en `observations` y `address_hint` |
| **Motor de Ruteo** | **Valhalla** en Docker (extracto OSM Colombia / Geofabrik) | Matrices de tiempo/distancia para perfiles `moto` y `camioneta` |
| **Geocodificación** | **Photon** (API pública) + caché en PostgreSQL + fallback local | Texto a coordenadas con tolerancia a typos y respaldo offline |
| **Mapas y Tiles** | **MapLibre GL JS** + **OpenFreeMap** | Renderizado vectorial fluido sin API keys ni costo |
| **Base de Datos** | PostgreSQL 16 + PostGIS, SQLAlchemy 2.0 (async), GeoAlchemy2, Alembic | Persistencia relacional, polígonos de zonas y caché geo |
| **Estado Caliente** | Redis | Posición GPS en vivo, Pub/Sub y control de cooldown del solver |
| **Frontend Unificado** | React + TypeScript + Vite, Tailwind CSS, Lucide Icons, `vite-plugin-pwa` | Vistas `/portal`, `/tecnico` (PWA + Geolocation API) y `/consola` |
| **Infraestructura y Pruebas** | Docker + Docker Compose, `cloudflared`, Pytest | Orquestación local, HTTPS para GPS en calle y pruebas |
