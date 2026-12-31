export function createRequest(verify: () => Promise<void>, expired: () => void) {
  let pending: Promise<void> | undefined
  let generation = 0
  return async (path: string, init: RequestInit = {}, retry = true) => {
    const headers = new Headers(init.headers)
    headers.set('X-Observe-Browser', '1')
    const send = () => fetch('/api/' + path, {...init, headers, credentials: 'same-origin', redirect: 'error'})
    const previous = generation
    let response = await send()
    if (response.status === 428 && retry) {
      if (previous === generation) {
        pending ??= verify().then(() => { generation++ }).finally(() => { pending = undefined })
        await pending
      }
      response = await send()
    }
    if (response.status === 401) expired()
    return response
  }
}

export let request: ReturnType<typeof createRequest>
export function configureRequest(...args: Parameters<typeof createRequest>) {
  request = createRequest(...args)
}

export function safeUrl(value: unknown) {
  if (typeof value !== 'string') return
  try {
    const url = new URL(value)
    if (['http:', 'https:'].includes(url.protocol)) return url.href
  } catch { return }
}

export function recentBars<T>(points: T[]) {
  return [...Array(Math.max(0, 60 - points.length)).fill(null), ...points.slice(-60)]
}
