<script setup lang="ts">
import { ref, computed, watch, onMounted } from 'vue'
import { Sparkles, SlidersHorizontal, Trash2, RotateCw, ChevronDown, AlertTriangle, Check, Copy } from 'lucide-vue-next'
import { aiRequest, fetchAiConfig, aiConfigCache, SCENE_META, REASONING_LABELS, type AiGenerateResult } from './aiApi'
import { buildPreviewSpec, buildSelectedDraft } from './aiPreview'

const props = withDefaults(defineProps<{
  scene: string
  context?: Record<string, any>
  applyLabel?: string
  standalone?: boolean
  compact?: boolean
}>(), {
  context: () => ({}),
  applyLabel: '应用配置',
  standalone: false,
  compact: false,
})

const emit = defineEmits<{
  (e: 'apply', draft: any, result: AiGenerateResult): void
}>()

const mode = ref<'manual' | 'ai'>(props.standalone ? 'ai' : 'manual')
const prompt = ref('')
const busy = ref(false)
const err = ref('')
const errReasoning = ref('')
const result = ref<AiGenerateResult | null>(null)
const history = ref<{ role: 'user' | 'assistant'; content: string }[]>([])
const applied = ref(false)
const copiedReasoning = ref(false)
const lastPrompt = ref('')
const selectedConfigId = ref('')
const checkedIds = ref<string[]>([])

const meta = computed(() => SCENE_META[props.scene] || {
  title: '配置',
  placeholder: '请用自然语言描述您的配置需求…',
  examples: [],
})

const savedConfigs = computed(() => aiConfigCache.value?.configs || [])
const currentConfig = computed(() => {
  const list = savedConfigs.value
  if (!list.length) return null
  return list.find(c => c.id === selectedConfigId.value)
    || list.find(c => c.id === aiConfigCache.value?.active_id)
    || list[0]
})
const ready = computed(() => !!currentConfig.value?.ready)

const previewSpec = computed(() => {
  if (!result.value) return null
  return buildPreviewSpec(props.scene, result.value.draft)
})

watch(previewSpec, spec => {
  if (!spec) {
    checkedIds.value = []
    return
  }
  checkedIds.value = spec.rows
    .filter(r => r.defaultChecked !== false)
    .map(r => r.id)
}, { immediate: true })

const allChecked = computed(() => {
  const rows = previewSpec.value?.rows || []
  return rows.length > 0 && checkedIds.value.length === rows.length
})

function toggleAll(checked: boolean) {
  const rows = previewSpec.value?.rows || []
  checkedIds.value = checked
    ? rows.map(r => r.id)
    : rows.filter(r => r.locked).map(r => r.id)
}

function toggleRow(id: string, checked: boolean) {
  const row = previewSpec.value?.rows.find(r => r.id === id)
  if (row?.locked) return
  const set = new Set(checkedIds.value)
  if (checked) set.add(id)
  else set.delete(id)
  checkedIds.value = [...set]
}

onMounted(() => {
  fetchAiConfig().then(c => {
    if (!selectedConfigId.value && c?.active_id) selectedConfigId.value = c.active_id
  }).catch(() => {})
})

let lastSucceeded = false
async function generate(overridePrompt?: string, replace = false) {
  const text = (overridePrompt !== undefined ? overridePrompt : prompt.value).trim()
  if (!text || busy.value) return
  busy.value = true
  err.value = ''
  errReasoning.value = ''
  applied.value = false
  const prior = replace ? history.value.slice(0, -2) : history.value
  lastSucceeded = false
  lastPrompt.value = text
  try {
    const res = await aiRequest<AiGenerateResult>('generate', {
      scene: props.scene,
      prompt: text,
      context: props.context || {},
      history: prior,
      config_id: currentConfig.value?.id || undefined,
    })
    lastSucceeded = true
    result.value = res
    history.value = [
      ...prior.slice(-6),
      { role: 'user', content: text },
      { role: 'assistant', content: res.assistant_text || JSON.stringify(res.draft) },
    ]
  } catch (e: any) {
    err.value = e?.message || '生成失败，请检查模型配置或网络状态'
    errReasoning.value = e?.reasoning || ''
  } finally {
    busy.value = false
  }
}

function regenerate() {
  if (!lastPrompt.value || busy.value) return
  generate(lastPrompt.value, lastSucceeded)
}

function clearContext() {
  prompt.value = ''
  lastPrompt.value = ''
  history.value = []
  result.value = null
  err.value = ''
  errReasoning.value = ''
  applied.value = false
  checkedIds.value = []
}

function useExample(ex: string) {
  prompt.value = ex
  if (ready.value) generate(ex)
}

function applyDraft() {
  if (!result.value) return
  let finalDraft
  try {
    finalDraft = previewSpec.value
    ? buildSelectedDraft(props.scene, result.value.draft, new Set(checkedIds.value))
    : JSON.parse(JSON.stringify(result.value.draft))
  } catch (error) {
    err.value = (error as Error).message
    return
  }
  emit('apply', finalDraft, result.value)
  applied.value = true
  if (!props.standalone) mode.value = 'manual'
}

async function copyReasoning(text: string) {
  try {
    await navigator.clipboard.writeText(text)
    copiedReasoning.value = true
    setTimeout(() => { copiedReasoning.value = false }, 1500)
  } catch {}
}

function onKeydown(e: KeyboardEvent) {
  if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
    e.preventDefault()
    generate()
  }
}

const rawJsonText = computed(() => {
  if (!result.value) return ''
  return JSON.stringify(result.value.draft, null, 2)
})

const applyButtonText = computed(() => {
  if (!previewSpec.value) return props.applyLabel
  const n = checkedIds.value.length
  return `${props.applyLabel}（已勾选 ${n} ${previewSpec.value.itemUnit}）`
})
</script>

<template>
  <div class="ai-assist" :class="{ compact }">
    <div v-if="!standalone" class="ai-mode-bar" role="radiogroup" aria-label="配置类型">
      <button type="button" class="ai-mode-card" :class="{ active: mode === 'manual' }" @click="mode = 'manual'">
        <SlidersHorizontal :size="15" />
        <div>
          <b>自定义配置</b>
          <small>手动配置{{ meta.title }}的各项参数</small>
        </div>
      </button>
      <button type="button" class="ai-mode-card" :class="{ active: mode === 'ai' }" @click="mode = 'ai'">
        <Sparkles :size="15" />
        <div>
          <b>AI 智能配置</b>
          <small>通过自然语言描述需求，AI 自动生成可视化配置项</small>
        </div>
      </button>
    </div>

    <div v-if="mode === 'ai' || standalone" class="ai-panel">
      <div class="ai-panel-head">
        <span class="ai-badge"><Sparkles :size="13" /> AI 智能配置 · {{ meta.title }}</span>
        <div v-if="savedConfigs.length" class="ai-cfg-picker">
          <select
            :value="currentConfig?.id || ''"
            @change="selectedConfigId = ($event.target as HTMLSelectElement).value"
            aria-label="选择模型配置"
          >
            <option v-for="c in savedConfigs" :key="c.id" :value="c.id">
              {{ c.name }}（{{ c.model || '未选模型' }} · {{ c.protocol === 'responses' ? 'Responses' : 'Chat' }}）{{ c.health?.status === 'error' ? ' [异常]' : '' }}
            </option>
          </select>
        </div>
        <a v-else href="#prefs" class="ai-setup-link">尚未配置模型，前往偏好设置配置 →</a>
      </div>

      <div v-if="currentConfig?.health?.status === 'error'" class="ai-err" role="alert">
        <AlertTriangle :size="14" />
        <span>当前所选模型「{{ currentConfig.name }}」最近一次检测不可用（{{ currentConfig.health.error || '连接失败' }}），可切换其他配置或 <a href="#prefs">前往偏好设置检查</a>。</span>
      </div>

      <div class="ai-input-row">
        <textarea
          v-model="prompt"
          rows="2"
          :disabled="busy"
          :placeholder="meta.placeholder"
          @keydown="onKeydown"
        />
        <div class="ai-input-actions">
          <button
            type="button"
            class="ai-btn-primary"
            :disabled="busy || !prompt.trim() || !ready"
            @click="generate()"
          >
            {{ busy ? '生成中…' : result ? '继续生成' : '立即生成' }}
          </button>
          <button
            v-if="lastPrompt"
            type="button"
            class="ai-btn-ghost"
            :disabled="busy || !ready"
            title="按上一次需求重新生成"
            @click="regenerate"
          >
            <RotateCw :size="13" /> 重新生成
          </button>
          <button
            v-if="history.length || prompt || result"
            type="button"
            class="ai-btn-ghost"
            :disabled="busy"
            @click="clearContext"
          >
            <Trash2 :size="13" /> 清空上下文
          </button>
        </div>
      </div>

      <div v-if="!result && meta.examples.length" class="ai-examples">
        <small class="ai-ex-title">您可以问我：</small>
        <div class="ai-chips">
          <button
            v-for="(ex, i) in meta.examples"
            :key="i"
            type="button"
            class="ai-chip"
            :disabled="busy"
            @click="useExample(ex)"
          >{{ ex }}</button>
        </div>
      </div>

      <div v-if="err" class="ai-err" role="alert">
        <AlertTriangle :size="14" /> <span>{{ err }}</span>
      </div>

      <details v-if="errReasoning" class="ai-reasoning">
        <summary><ChevronDown :size="14" /> 查看本次失败前的模型推理过程</summary>
        <pre>{{ errReasoning }}</pre>
      </details>

      <div v-if="result" class="ai-result">
        <div class="ai-summary">
          <b>{{ result.summary }}</b>
          <small class="ai-meta-line">
            {{ result.meta.model }} · {{ result.meta.protocol === 'responses' ? 'Responses API' : 'Chat Completions' }}
            · 推理：{{ REASONING_LABELS[result.meta.reasoning_effort] || result.meta.reasoning_effort }}
            · {{ (result.meta.ms / 1000).toFixed(1) }}s
            <template v-if="result.usage?.total_tokens"> · {{ result.usage.total_tokens }} tokens</template>
          </small>
        </div>

        <details v-if="result.reasoning" class="ai-reasoning">
          <summary>
            <span><ChevronDown :size="14" /> 展开模型推理过程（{{ result.reasoning.length }} 字）</span>
            <button type="button" class="ai-mini-btn" @click.prevent.stop="copyReasoning(result.reasoning)">
              <Copy :size="12" /> {{ copiedReasoning ? '已复制' : '复制' }}
            </button>
          </summary>
          <pre>{{ result.reasoning }}</pre>
        </details>
        <div v-else class="ai-no-reasoning">
          当前模型/推理等级未返回独立思考链（可在偏好设置中开启推理等级或切换支持思考的模型）。
        </div>

        <div v-if="result.warnings?.length" class="ai-warnings">
          <div v-for="(w, i) in result.warnings" :key="i" class="ai-warn-item">
            <AlertTriangle :size="14" /> <span>{{ w }}</span>
          </div>
        </div>

        <!-- Visual selectable configuration table (Aliyun-style) -->
        <div v-if="previewSpec && previewSpec.rows.length" class="ai-table-wrap">
          <div class="ai-table-caption">
            <b>根据您的需求，AI 助手生成了以下配置项（可逐条勾选确认）：</b>
            <small>已选 {{ checkedIds.length }} / {{ previewSpec.rows.length }}</small>
          </div>
          <div class="ai-table-scroll">
            <table class="ai-table">
              <thead>
                <tr>
                  <th class="ai-col-chk">
                    <input
                      type="checkbox"
                      :checked="allChecked"
                      aria-label="全选"
                      @change="toggleAll(($event.target as HTMLInputElement).checked)"
                    >
                  </th>
                  <th v-for="(col, ci) in previewSpec.columns" :key="ci">{{ col }}</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="row in previewSpec.rows"
                  :key="row.id"
                  :class="{ unchecked: !checkedIds.includes(row.id), locked: row.locked }"
                  @click="!row.locked && toggleRow(row.id, !checkedIds.includes(row.id))"
                >
                  <td class="ai-col-chk" @click.stop>
                    <input
                      type="checkbox"
                      :checked="checkedIds.includes(row.id)"
                      :disabled="row.locked"
                      :title="row.locked ? '基础必选项' : ''"
                      @change="toggleRow(row.id, ($event.target as HTMLInputElement).checked)"
                    >
                  </td>
                  <td v-for="(cell, ci) in row.cells" :key="ci">
                    <span v-if="cell.tone === 'code'" class="ai-pill code">{{ cell.text }}</span>
                    <span v-else-if="cell.tone" class="ai-pill" :class="cell.tone">{{ cell.text }}</span>
                    <span v-else class="ai-cell-txt">{{ cell.text }}</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>

        <details class="ai-raw-json">
          <summary>查看原始 JSON 数据</summary>
          <pre class="ai-preview-code">{{ rawJsonText }}</pre>
        </details>

        <div class="ai-result-footer">
          <button
            type="button"
            class="ai-btn-primary"
            :disabled="previewSpec ? checkedIds.length === 0 : false"
            @click="applyDraft"
          >
            <Check :size="14" /> {{ applyButtonText }}
          </button>
          <small v-if="applied" class="ai-applied-tip">已填充到下方表单，请核对后手动保存生效。</small>
          <small v-else class="ai-safe-tip">仅生成草稿，不会自动保存或立即生效。</small>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.ai-assist{margin:10px 0 14px;display:flex;flex-direction:column;gap:10px;width:100%;color:var(--text)}
.ai-mode-bar{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.ai-mode-card{display:flex;align-items:flex-start;gap:10px;text-align:left;padding:10px 12px;border-radius:10px;border:1px solid var(--line);background:var(--surface2,var(--surface));color:var(--text);cursor:pointer;transition:border-color .15s,background .15s}
.ai-mode-card:hover{border-color:var(--blue)}
.ai-mode-card.active{border-color:var(--blue);background:color-mix(in srgb,var(--blue) 12%,var(--surface))}
.ai-mode-card b{display:block;font-size:13px;line-height:1.3;color:var(--text)}
.ai-mode-card small{display:block;font-size:12px;color:var(--muted-text);margin-top:2px;line-height:1.35}
.ai-panel{border:1px solid color-mix(in srgb,var(--blue) 35%,var(--line));border-radius:12px;padding:12px 14px;background:var(--surface);color:var(--text);display:flex;flex-direction:column;gap:10px}
.ai-panel-head{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.ai-badge{display:inline-flex;align-items:center;gap:5px;font-size:12px;font-weight:600;color:var(--blue)}
.ai-cfg-picker select{font-size:12px;padding:4px 8px;border-radius:7px;border:1px solid var(--border,var(--line));background:var(--surface2,var(--surface));color:var(--text);max-width:300px}
.ai-setup-link{font-size:12px;color:var(--blue);text-decoration:underline}
.ai-input-row{display:flex;flex-direction:column;gap:8px}
.ai-input-row textarea{width:100%;height:auto!important;margin:0!important;box-sizing:border-box;padding:9px 11px;border-radius:8px;border:1px solid var(--border,var(--line));background:var(--surface2,var(--surface));color:var(--text);font:inherit;font-size:13px;resize:vertical;min-height:58px}
.ai-input-row textarea:focus{outline:none;border-color:var(--blue)}
.ai-input-actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.ai-btn-primary{display:inline-flex;align-items:center;gap:5px;padding:7px 14px;border-radius:8px;border:1px solid var(--blue);background:var(--blue);color:#fff;font-size:13px;cursor:pointer}
.ai-btn-primary:disabled{opacity:.5;cursor:not-allowed}
.ai-btn-ghost{display:inline-flex;align-items:center;gap:4px;padding:6px 10px;border-radius:8px;border:1px solid var(--border,var(--line));background:var(--surface2,transparent);color:var(--text);font-size:12px;cursor:pointer}
.ai-btn-ghost:hover:not(:disabled){border-color:var(--blue)}
.ai-examples{display:flex;flex-direction:column;gap:6px}
.ai-ex-title{font-size:12px;color:var(--muted-text)}
.ai-chips{display:flex;flex-wrap:wrap;gap:6px}
.ai-chip{text-align:left;padding:5px 10px;border-radius:8px;border:1px solid var(--border,var(--line));background:var(--surface2,var(--surface));color:var(--text);font-size:12px;cursor:pointer;line-height:1.35}
.ai-chip:hover:not(:disabled){border-color:var(--blue);color:var(--blue)}
.ai-err{display:flex;align-items:flex-start;gap:6px;padding:8px 10px;border-radius:8px;border:1px solid color-mix(in srgb,var(--red,#d64545) 45%,var(--line));background:color-mix(in srgb,var(--red,#d64545) 10%,var(--surface));color:var(--red,#d64545);font-size:12px}
.ai-result{display:flex;flex-direction:column;gap:10px;border-top:1px solid var(--line);padding-top:10px}
.ai-summary{display:flex;flex-direction:column;gap:3px}
.ai-summary b{font-size:13px;color:var(--text)}
.ai-meta-line{font-size:11px;color:var(--muted-text)}
.ai-reasoning{border:1px solid var(--line);border-radius:8px;background:var(--surface2,var(--surface));padding:7px 10px;color:var(--text)}
.ai-reasoning summary{display:flex;align-items:center;justify-content:space-between;gap:8px;cursor:pointer;font-size:12px;font-weight:500;color:var(--blue);list-style:none}
.ai-reasoning summary::-webkit-details-marker{display:none}
.ai-reasoning summary>span{display:inline-flex;align-items:center;gap:4px}
.ai-reasoning pre{margin:8px 0 0;padding:10px 12px;border-radius:6px;background:var(--th-bg,rgba(127,127,127,.1));color:var(--text);font-size:12px;line-height:1.55;white-space:pre-wrap;overflow-wrap:anywhere;max-height:260px;overflow-y:auto}
.ai-mini-btn{display:inline-flex;align-items:center;gap:3px;padding:3px 8px;border-radius:6px;border:1px solid var(--border,var(--line));background:var(--surface);color:var(--text);font-size:11px;cursor:pointer}
.ai-no-reasoning{font-size:11px;color:var(--muted-text)}
.ai-warnings{display:flex;flex-direction:column;gap:6px}
.ai-warn-item{display:flex;align-items:flex-start;gap:6px;padding:7px 10px;border-radius:8px;border:1px solid var(--risk-line,#d9822b66);background:var(--risk-bg,#d9822b14);color:var(--risk-text,var(--text));font-size:12px}
.ai-table-wrap{display:flex;flex-direction:column;gap:6px}
.ai-table-caption{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.ai-table-caption b{font-size:12px;color:var(--text)}
.ai-table-caption small{font-size:12px;color:var(--muted-text)}
.ai-table-scroll{overflow-x:auto;border:1px solid var(--line);border-radius:10px;background:var(--surface2,var(--surface))}
.ai-table{width:100%;border-collapse:collapse;margin:0!important;font-size:12px;color:var(--text);white-space:normal}
.ai-table th{background:var(--th-bg);color:var(--muted-text);font-weight:600;padding:8px 10px;border-bottom:1px solid var(--line);text-align:left;white-space:nowrap}
.ai-table td{padding:8px 10px;border-bottom:1px solid var(--row-line,var(--line));color:var(--text);vertical-align:middle}
.ai-table tbody tr{cursor:pointer;transition:background .12s}
.ai-table tbody tr:hover{background:var(--row-hover,rgba(127,127,127,.08))}
.ai-table tbody tr:last-child td{border-bottom:none}
.ai-table tbody tr.unchecked{opacity:.48}
.ai-col-chk{width:34px;text-align:center}
.ai-col-chk input[type=checkbox]{width:15px!important;height:15px!important;margin:0;cursor:pointer;accent-color:var(--blue)}
.ai-cell-txt{color:var(--text)}
.ai-pill{display:inline-flex;align-items:center;padding:2px 8px;border-radius:6px;font-size:12px;font-weight:500;line-height:1.4}
.ai-pill.blue{background:var(--banner-bg,rgba(48,95,228,.15));color:var(--blue)}
.ai-pill.ok{background:var(--tag-ok-bg,rgba(0,136,109,.15));color:var(--green)}
.ai-pill.warn{background:var(--tag-amber-bg,rgba(217,130,43,.16));color:var(--tag-amber,#d9822b)}
.ai-pill.muted{background:var(--tag-muted-bg,rgba(127,127,127,.14));color:var(--muted-text)}
.ai-pill.code{background:var(--th-bg,rgba(127,127,127,.14));color:var(--text);font-family:monospace}
.ai-raw-json{font-size:12px;color:var(--muted-text)}
.ai-raw-json summary{cursor:pointer;color:var(--muted-text);font-size:12px}
.ai-preview-code{margin:6px 0 0;padding:10px 12px;border-radius:8px;background:var(--th-bg,rgba(127,127,127,.1));color:var(--text);font-size:12px;line-height:1.45;white-space:pre-wrap;overflow-wrap:anywhere;max-height:220px;overflow-y:auto}
.ai-result-footer{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.ai-applied-tip{font-size:12px;color:var(--green,#18a058)}
.ai-safe-tip{font-size:12px;color:var(--muted-text)}
.compact .ai-mode-card{padding:8px 10px}
.compact .ai-panel{padding:10px 12px}
@media(max-width:640px){
  .ai-mode-bar{grid-template-columns:1fr}
}
</style>
