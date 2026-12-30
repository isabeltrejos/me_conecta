import { Link } from 'react-router-dom'

export function PortalPage() {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-slate-950 p-6 text-center text-slate-100">
      <h1 className="text-2xl font-bold text-sky-400">Portal de Solicitud de Servicio (/portal)</h1>
      <p className="mt-2 max-w-md text-sm text-slate-400">
        Vista preparada dentro del frontend unificado. El formulario de 5 pasos, Pin Check y
        seguimiento en vivo se activarán en Fase 2 sobre la API ya disponible en{' '}
        <code>POST /api/orders</code>.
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
