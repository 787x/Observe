import type {AiConfigState} from './aiApi'

// A test response describes the configuration at probe time. Only health
// belongs to this request. Edits and deletions replace the saved snapshot.
export function applyHealth(current: AiConfigState | null, result: AiConfigState, ids: string[]) {
  if (!current) return
  const tested = new Set(ids)
  for (const item of current.configs) {
    if (!tested.has(item.id)) continue
    const other = result.configs.find(row => row.id === item.id)
    if (!other || other.model !== item.model || other.provider !== item.provider ||
        other.base_url !== item.base_url || other.protocol !== item.protocol ||
        other.auth_mode !== item.auth_mode || other.key_mask !== item.key_mask) continue
    if (other.health && other.health.last_checked >= (item.health?.last_checked || 0)) {
      item.health = other.health
    }
  }
}
