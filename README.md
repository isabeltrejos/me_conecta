# MeConecta — Despacho Inteligente de Fibra Óptica

Sistema MVP de despacho inteligente y monitoreo en tiempo real para operaciones de campo en Sabaneta y el Valle de Aburrá, sin LLMs en runtime ni servicios de mapas/ruteo de pago.

## Estructura

- `backend/` — FastAPI, OR-Tools (VRPTW), Valhalla, Photon, Redis Pub/Sub, WebSockets, APScheduler (Watchdog + cron 06:00 a. m.), SQLAlchemy/GeoAlchemy2 + Alembic.
- `frontend/` — React + TypeScript + Vite + Tailwind + MapLibre GL JS (OpenFreeMap) con rutas unificadas:
  - `/portal` y `/portal/track/:trackingCode` — solicitud de servicio (5 pasos), Pin Check y seguimiento en vivo.
  - `/tecnico` — PWA móvil con GPS continuo deduplicado, Screen Wake Lock y botones rápidos.
  - `/consola` — Torre de Control en tiempo real vía WebSocket (`/ws/console`).

## Arranque rápido (desarrollo local)

### 1. Variables de entorno
```powershell
Copy-Item .env.example .env
```

### 2. Backend
```powershell
cd backend
.\.venv\Scripts\uvicorn.exe api.main:app --reload --port 8000
```

### 3. Frontend
```powershell
cd frontend
npm run dev
```

Abre `http://localhost:5173/consola`, pulsa **Sembrar** para generar flota y órdenes de prueba, y luego visita `/portal` o `/tecnico` (PIN por defecto: `1234`).

## Infraestructura completa con Docker (PostGIS + Redis + Valhalla)

```powershell
docker compose up -d
```

Para inicializar PostGIS con el esquema y los 6 polígonos de cobertura:
```powershell
cd backend
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\python.exe scripts/seed_zones.py
```

## Pruebas GPS reales en calle (HTTPS con `cloudflared`)

La Geolocation API y Screen Wake Lock requieren HTTPS en dispositivos móviles:

```powershell
cloudflared tunnel --url http://localhost:5173
```

Usa la URL `https://*.trycloudflare.com/tecnico` en el teléfono (el proxy de Vite reenvía `/api` y `/ws` al backend local en el puerto `8000`).

## Tests

```powershell
.\backend\.venv\Scripts\pytest.exe backend/tests -v
cd frontend
npm run build
```
