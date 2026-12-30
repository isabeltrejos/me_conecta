import { getOperatorPinHeader } from './api'
import type { WsMessage } from './types'

export function buildWsUrl(path: string): string {
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  const pin = getOperatorPinHeader()
  const qs = pin ? `?pin=${encodeURIComponent(pin)}` : ''
  return `${proto}//${window.location.host}${path}${qs}`
}

export function connectReconnectingWs(
  path: string,
  onMessage: (msg: WsMessage) => void,
  onStatusChange?: (connected: boolean) => void
): () => void {
  let closedByCaller = false
  let ws: WebSocket | null = null
  let retryTimer: number | null = null
  let pingTimer: number | null = null
  let attempt = 0

  const cleanupTimers = () => {
    if (retryTimer !== null) {
      window.clearTimeout(retryTimer)
      retryTimer = null
    }
    if (pingTimer !== null) {
      window.clearInterval(pingTimer)
      pingTimer = null
    }
  }

  const open = () => {
    if (closedByCaller) return
    ws = new WebSocket(buildWsUrl(path))

    ws.onopen = () => {
      attempt = 0
      onStatusChange?.(true)
      pingTimer = window.setInterval(() => {
        if (ws && ws.readyState === WebSocket.OPEN) {
          ws.send('ping')
        }
      }, 25000)
    }

    ws.onmessage = (event) => {
      try {
        const parsed = JSON.parse(event.data) as WsMessage
        if (parsed.type === 'PONG') return
        onMessage(parsed)
      } catch {
        // Ignorar mensajes malformados
      }
    }

    ws.onclose = () => {
      cleanupTimers()
      onStatusChange?.(false)
      if (!closedByCaller) {
        const delay = Math.min(10000, 1000 * Math.pow(1.5, attempt))
        attempt += 1
        retryTimer = window.setTimeout(open, delay)
      }
    }

    ws.onerror = () => {
      ws?.close()
    }
  }

  open()

  return () => {
    closedByCaller = true
    cleanupTimers()
    ws?.close()
  }
}
