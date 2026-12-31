// This worker never sends the console's cookies or the referring URL.
self.onmessage = async ({data}) => {
  try {
    const url = new URL(data)
    if (!['https:', 'http:'].includes(url.protocol)) throw Error()
    await fetch(url, {mode:'no-cors', cache:'no-store', credentials:'omit', referrerPolicy:'no-referrer'})
    self.postMessage(true)
  } catch {
    self.postMessage(false)
  }
}
