import { Link } from 'react-router-dom'

export function TechnicianPage() {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-slate-950 p-6 text-center text-slate-100">
      <h1 className="text-2xl font-bold text-emerald-400">App PWA de Técnicos (/tecnico)</h1>
      <p className="mt-2 max-w-md text-sm text-slate-400">
        Ruta lista en el proyecto unificado. La PWA con GPS continuo, botones rápidos de estado y
        reporte de retrasos se completará en Fase 2.
      </p>
      <Link
        to="/consola"
        className="mt-5 rounded-lg bg-sky-600 px-4 py-2 text-sm font-semibold hover:bg-sky-500"
      >
        Ir a Torre de Control (/consola)
      </Link>
    </div>
  )
}
