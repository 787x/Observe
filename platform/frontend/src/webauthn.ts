function isIpHost(host: string): boolean {
 const h = host.replace(/^\[|\]$/g, '')
 return /^\d+(\.\d+){3}$/.test(h) || h.includes(':')
}

export function canUsePasskey(): boolean {
 return typeof window !== 'undefined'
  && window.isSecureContext
  && typeof window.PublicKeyCredential !== 'undefined'
  && !isIpHost(location.hostname)
}

export function b64uToBuf(s: string): ArrayBuffer {
 const pad = '='.repeat((4 - (s.length % 4)) % 4)
 const bin = atob((s + pad).replace(/-/g, '+').replace(/_/g, '/'))
 const out = new Uint8Array(bin.length)
 for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i)
 return out.buffer
}

export function bufToB64u(buf: ArrayBuffer | ArrayBufferView): string {
 const bytes = buf instanceof Uint8Array
  ? buf
  : ArrayBuffer.isView(buf)
   ? new Uint8Array(buf.buffer, buf.byteOffset, buf.byteLength)
   : new Uint8Array(buf)
 let bin = ''
 for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i])
 return btoa(bin).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

export async function createPasskey(options: any): Promise<any> {
 const publicKey: PublicKeyCredentialCreationOptions = {
  ...options,
  challenge: b64uToBuf(options.challenge),
  user: {
   ...options.user,
   id: b64uToBuf(options.user.id)
  },
  excludeCredentials: (options.excludeCredentials || []).map((c: any) => ({
   ...c,
   id: b64uToBuf(c.id)
  }))
 }
 const cred = await navigator.credentials.create({ publicKey }) as PublicKeyCredential | null
 if (!cred) throw new Error('已取消通行密钥注册')
 const resp = cred.response as AuthenticatorAttestationResponse
 return {
  id: cred.id,
  rawId: bufToB64u(cred.rawId),
  type: cred.type,
  authenticatorAttachment: (cred as any).authenticatorAttachment || undefined,
  clientExtensionResults: cred.getClientExtensionResults?.() || {},
  response: {
   clientDataJSON: bufToB64u(resp.clientDataJSON),
   attestationObject: bufToB64u(resp.attestationObject),
   transports: typeof resp.getTransports === 'function' ? resp.getTransports() : []
  }
 }
}

export async function getPasskey(options: any): Promise<any> {
 const publicKey: PublicKeyCredentialRequestOptions = {
  ...options,
  challenge: b64uToBuf(options.challenge),
  allowCredentials: (options.allowCredentials || []).map((c: any) => ({
   ...c,
   id: b64uToBuf(c.id)
  }))
 }
 const cred = await navigator.credentials.get({ publicKey }) as PublicKeyCredential | null
 if (!cred) throw new Error('已取消通行密钥验证')
 const resp = cred.response as AuthenticatorAssertionResponse
 return {
  id: cred.id,
  rawId: bufToB64u(cred.rawId),
  type: cred.type,
  authenticatorAttachment: (cred as any).authenticatorAttachment || undefined,
  clientExtensionResults: cred.getClientExtensionResults?.() || {},
  response: {
   clientDataJSON: bufToB64u(resp.clientDataJSON),
   authenticatorData: bufToB64u(resp.authenticatorData),
   signature: bufToB64u(resp.signature),
   userHandle: resp.userHandle ? bufToB64u(resp.userHandle) : null
  }
 }
}
