<script setup lang="ts">
import { ref, computed, watch, onMounted } from 'vue'
import { Sparkles, RefreshCw, ExternalLink, KeyRound, Lock, Copy, Check, Trash2, Plus, PlugZap, Clock, CheckCircle2, XCircle, Edit3 } from 'lucide-vue-next'
import { aiRequest, fetchAiConfig, aiConfigCache, REASONING_LABELS, type AiConfigState, type AiSavedConfig, type AiMonitorConfig } from './aiApi'
import AiConfigAssist from './AiConfigAssist.vue'
import {applyHealth} from './aiHealth'

const cfg = aiConfigCache
const editingId = ref('')
const form = ref({
  name: '',
  provider: 'openai',
  base_url: 'https://api.openai.com/v1',
  model: '',
  protocol: 'chat' as 'chat' | 'responses',
  reasoning_effort: 'default',
  auth_mode: 'api_key' as 'api_key' | 'chatgpt_oauth',
  api_key: '',
})
const monitor = ref<AiMonitorConfig>({
  enabled: false,
  schedule_mode: 'interval',
  interval_minutes: 60,
  daily_times: ['08:00'],
  timezone: 'Asia/Shanghai',
  scope: 'active',
  notify_home: true,
  notify_email: false,
})
const newTime = ref('20:00')

const models = ref<string[]>([])
const modelStats = ref('')
const busy = ref(false)
const fetchingModels = ref(false)
const msg = ref('')
const err = ref('')

// Form connection test state
const testState = ref<'idle' | 'testing' | 'ok' | 'fail'>('idle')
const testMs = ref(0)
const testErr = ref('')

// Per-row quick test states in saved configs list
const rowTestState = ref<Record<string, { status: 'idle' | 'testing' | 'ok' | 'fail'; ms?: number; error?: string }>>({})

// Monitor save & batch test states
const monBusy = ref(false)
const monMsg = ref('')
const monErr = ref('')
const batchTesting = ref(false)

const envText = ref('')
const copiedEnv = ref(false)

const providerMeta = computed(() => cfg.value?.providers?.[form.value.provider])
const editingSaved = computed(() => cfg.value?.configs?.find(c => c.id === editingId.value) || null)
const activeConfig = computed(() => cfg.value?.configs?.find(c => c.id === cfg.value?.active_id) || null)

let revision = 0
let rowRevision = 0
let savingKey = false
function resetRows() {
  rowRevision++
  rowTestState.value = {}
}
watch(
  () => [editingId.value, form.value.provider, form.value.base_url, form.value.model, form.value.protocol, form.value.api_key, form.value.auth_mode, form.value.reasoning_effort],
  () => {
    revision++
    fetchingModels.value = false
    if (savingKey && testState.value !== 'testing') return
    testState.value = 'idle'
    testErr.value = ''
    testMs.value = 0
  }, { flush: 'sync' }
)

function syncMonitorFromCfg(data: AiConfigState) {
  if (data.monitor) {
    monitor.value = {
      enabled: !!data.monitor.enabled,
      schedule_mode: data.monitor.schedule_mode || 'interval',
      interval_minutes: Number(data.monitor.interval_minutes) || 60,
      daily_times: [...(data.monitor.daily_times?.length ? data.monitor.daily_times : ['08:00'])],
      timezone: data.monitor.timezone || 'Asia/Shanghai',
      last_slot: data.monitor.last_slot || '',
      scope: data.monitor.scope || 'active',
      notify_home: data.monitor.notify_home !== false,
      notify_email: !!data.monitor.notify_email,
    }
  }
}

function startNew(providerId = 'openai') {
  editingId.value = ''
  msg.value = ''
  err.value = ''
  models.value = []
  modelStats.value = ''
  testState.value = 'idle'
  testErr.value = ''
  const meta = cfg.value?.providers?.[providerId]
  form.value = {
    name: '',
    provider: providerId,
    base_url: meta?.base_url || 'https://api.openai.com/v1',
    model: '',
    protocol: (meta?.default_protocol || 'chat') as 'chat' | 'responses',
    reasoning_effort: 'default',
    auth_mode: 'api_key',
    api_key: '',
  }
}

function editConfig(item: AiSavedConfig) {
  editingId.value = item.id
  msg.value = ''
  err.value = ''
  models.value = []
  modelStats.value = ''
  form.value = {
    name: item.name,
    provider: item.provider,
    base_url: item.base_url,
    model: item.model,
    protocol: item.protocol,
    reasoning_effort: item.reasoning_effort,
    auth_mode: item.auth_mode,
    api_key: '',
  }
  const st = item.health?.status === 'ok' ? 'ok' : item.health?.status === 'error' ? 'fail' : 'idle'
  const ms = item.health?.ms || 0
  const er = item.health?.error || ''
  testState.value = st
  testMs.value = ms
  testErr.value = er
}

function applyPreset(pid: string) {
  const meta = cfg.value?.providers?.[pid]
  form.value.provider = pid
  if (meta) {
    if (!meta.reasoning_levels.includes(form.value.reasoning_effort)) {
      form.value.reasoning_effort = meta.reasoning_levels[0] || 'default'
    }
    form.value.base_url = meta.base_url
    form.value.protocol = meta.default_protocol as 'chat' | 'responses'
  }
  models.value = []
  modelStats.value = ''
}

async function init() {
  try {
    const data = await fetchAiConfig(true)
    syncMonitorFromCfg(data)
    const active = data.configs.find(c => c.id === data.active_id) || data.configs[0]
    if (active) editConfig(active)
    else startNew('openai')
  } catch (e: any) {
    err.value = e?.message || '读取 AI 模型配置失败'
  }
}

onMounted(init)

const reuseTarget = computed(() => {
  const saved = editingSaved.value
  const url = form.value.base_url.trim().replace(/\/+$/, '')
  if (!cfg.value?.allow_reuse || !saved?.has_key || form.value.api_key.trim() || !url ||
      (saved.provider === form.value.provider && saved.base_url === url)) return
  return [saved.provider, saved.base_url, form.value.provider, url]
})
const reuseConfirmed = ref(false)
watch(reuseTarget, () => { reuseConfirmed.value = false }, { flush: 'sync' })

async function fetchModels() {
  const version = revision
  fetchingModels.value = true
  err.value = ''
  msg.value = ''
  modelStats.value = ''
  try {
    const res = await aiRequest<{ models: string[]; total: number; excluded: number }>('models', {
      id: editingId.value || undefined,
      provider: form.value.provider,
      base_url: form.value.base_url.trim(),
      api_key: form.value.api_key.trim() || undefined,
      reuse_for: reuseConfirmed.value ? reuseTarget.value : undefined,
      auth_mode: form.value.auth_mode,
    })
    if (version !== revision) return
    models.value = res.models
    modelStats.value = `已获取 ${res.models.length} 个可用对话模型` + (res.excluded ? `（已自动排除 ${res.excluded} 个 TTS/ASR/向量/图像等非对话模型）` : '')
    if (!form.value.model && res.models.length) {
      form.value.model = res.models[0]
    }
  } catch (e: any) {
    if (version !== revision) return
    err.value = e?.message || '获取模型列表失败'
  } finally {
    if (version === revision) fetchingModels.value = false
  }
}

async function testFormConnection() {
  const version = revision, rows = rowRevision
  testState.value = 'testing'
  testErr.value = ''
  testMs.value = 0
  try {
    const res = await aiRequest<{ ok: boolean; ms: number; error: string; config?: AiConfigState }>('test', {
      id: editingId.value || undefined,
      provider: form.value.provider,
      base_url: form.value.base_url.trim(),
      model: form.value.model.trim(),
      protocol: form.value.protocol,
      auth_mode: form.value.auth_mode,
      api_key: form.value.api_key.trim() || undefined,
      reuse_for: reuseConfirmed.value ? reuseTarget.value : undefined,
    })
    if (version !== revision) return
    if (rows === rowRevision && res.config) applyHealth(cfg.value, res.config, [editingId.value])
    testMs.value = res.ms || 0
    if (res.ok) {
      testState.value = 'ok'
    } else {
      testState.value = 'fail'
      testErr.value = res.error || '连接测试失败'
    }
  } catch (e: any) {
    if (version !== revision) return
    testState.value = 'fail'
    testErr.value = e?.message || '连接测试请求失败'
  }
}

async function testSavedRow(item: AiSavedConfig) {
  const rows = rowRevision, version = revision
  rowTestState.value = { ...rowTestState.value, [item.id]: { status: 'testing' } }
  try {
    const res = await aiRequest<{ ok: boolean; ms: number; error: string; config?: AiConfigState }>('test', {
      id: item.id,
    })
    if (rows !== rowRevision) return
    if (res.config) applyHealth(cfg.value, res.config, [item.id])
    rowTestState.value = {
      ...rowTestState.value,
      [item.id]: { status: res.ok ? 'ok' : 'fail', ms: res.ms, error: res.error },
    }
    if (version === revision && editingId.value === item.id) {
      testState.value = res.ok ? 'ok' : 'fail'
      testMs.value = res.ms || 0
      testErr.value = res.error || ''
    }
  } catch (e: any) {
    if (rows !== rowRevision) return
    rowTestState.value = {
      ...rowTestState.value,
      [item.id]: { status: 'fail', error: e?.message || '测试失败' },
    }
  }
}

async function save(setActive = false) {
  const version = revision
  busy.value = true
  err.value = ''
  msg.value = ''
  try {
    const res = await aiRequest<AiConfigState>('config', {
      op: 'save',
      id: editingId.value || undefined,
      name: form.value.name.trim(),
      provider: form.value.provider,
      base_url: form.value.base_url.trim(),
      model: form.value.model.trim(),
      protocol: form.value.protocol,
      reasoning_effort: form.value.reasoning_effort,
      auth_mode: form.value.auth_mode,
      api_key: form.value.api_key.trim() || undefined,
      reuse_for: reuseConfirmed.value ? reuseTarget.value : undefined,
      set_active: setActive || !cfg.value?.configs?.length,
    })
    cfg.value = res
    resetRows()
    if (version !== revision) return
    savingKey = true
    form.value.api_key = ''
    if (res.saved_id) {
      const saved = res.configs.find(c => c.id === res.saved_id)
      if (saved) {
        editingId.value = saved.id
        form.value.name = saved.name
      }
    }
    savingKey = false
    msg.value = setActive ? '已保存并切换为当前启用模型' : '模型配置已保存'
  } catch (e: any) {
    err.value = e?.message || '保存配置失败'
  } finally {
    busy.value = false
  }
}

async function activate(item: AiSavedConfig) {
  busy.value = true
  err.value = ''
  msg.value = ''
  try {
    const res = await aiRequest<AiConfigState>('config', { op: 'activate', id: item.id })
    cfg.value = res
    resetRows()
    msg.value = `已切换当前模型为「${item.name}」`
  } catch (e: any) {
    err.value = e?.message || '切换失败'
  } finally {
    busy.value = false
  }
}

async function removeConfig(item: AiSavedConfig) {
  if (!confirm(`确认删除模型配置「${item.name}」？`)) return
  busy.value = true
  err.value = ''
  msg.value = ''
  try {
    const res = await aiRequest<AiConfigState>('config', { op: 'delete', id: item.id })
    cfg.value = res
    resetRows()
    if (editingId.value === item.id) {
      const next = res.configs[0]
      if (next) editConfig(next)
      else startNew('openai')
    }
    msg.value = `已删除「${item.name}」`
  } catch (e: any) {
    err.value = e?.message || '删除失败'
  } finally {
    busy.value = false
  }
}

async function clearKey() {
  if (!editingId.value) return
  if (!confirm(`确认清除「${editingSaved.value?.name}」已保存的 API Key？`)) return
  busy.value = true
  err.value = ''
  msg.value = ''
  try {
    const res = await aiRequest<AiConfigState>('config', { op: 'clear_key', id: editingId.value })
    cfg.value = res
    resetRows()
    testState.value = 'idle'
    msg.value = '已清除该配置的 API Key'
  } catch (e: any) {
    err.value = e?.message || '清除密钥失败'
  } finally {
    busy.value = false
  }
}

function addDailyTime() {
  const t = newTime.value.trim()
  if (!t || monitor.value.daily_times.includes(t) || monitor.value.daily_times.length >= 12) return
  monitor.value.daily_times = [...monitor.value.daily_times, t].sort()
}

function removeDailyTime(t: string) {
  if (monitor.value.daily_times.length <= 1) return
  monitor.value.daily_times = monitor.value.daily_times.filter(x => x !== t)
}

async function saveMonitor() {
  monBusy.value = true
  monMsg.value = ''
  monErr.value = ''
  try {
    const res = await aiRequest<AiConfigState>('config', {
      op: 'save_monitor',
      monitor: {
        ...monitor.value,
        interval_minutes: Number(monitor.value.interval_minutes) || 60,
      },
    })
    cfg.value = res
    resetRows()
    syncMonitorFromCfg(res)
    monMsg.value = '定时自动检测设置已保存'
  } catch (e: any) {
    monErr.value = e?.message || '保存定时检测设置失败'
  } finally {
    monBusy.value = false
  }
}

async function runBatchTest() {
  const rows = rowRevision
  batchTesting.value = true
  monMsg.value = ''
  monErr.value = ''
  try {
    const res = await aiRequest<{ results: { id: string; name: string; ok: boolean; ms: number; error: string }[]; config: AiConfigState }>('test', {
      op: 'run_all',
    })
    if (rows !== rowRevision) return
    if (res.config) applyHealth(cfg.value, res.config, res.results.map(row => row.id))
    resetRows()
    const okCount = res.results.filter(r => r.ok).length
    const failCount = res.results.length - okCount
    monMsg.value = res.results.length
      ? `检测完成：${okCount} 项通过，${failCount} 项失败`
      : '没有已就绪的待测模型配置'
  } catch (e: any) {
    if (rows === rowRevision) monErr.value = e?.message || '批量检测失败'
  } finally {
    batchTesting.value = false
  }
}

function fmtTime(ts?: number) {
  return ts ? new Date(ts * 1000).toLocaleString('zh-CN', { hour12: false }) : '未检测'
}

function formatIntervalHuman(mins: number) {
  const n = Number(mins) || 0
  if (n < 60) return `每 ${n} 分钟`
  if (n % 1440 === 0) return `每 ${n / 1440} 天（${n} 分钟）`
  if (n % 60 === 0) return `每 ${n / 60} 小时（${n} 分钟）`
  const d = Math.floor(n / 1440)
  const h = Math.floor((n % 1440) / 60)
  const m = n % 60
  return '每 ' + [d ? `${d} 天` : '', h ? `${h} 小时` : '', m ? `${m} 分钟` : ''].filter(Boolean).join(' ')
}

function rowTestBtnClass(item: AiSavedConfig) {
  const r = rowTestState.value[item.id]
  const st = r?.status && r.status !== 'idle'
    ? r.status
    : item.health?.status === 'ok'
      ? 'ok'
      : item.health?.status === 'error'
        ? 'fail'
        : 'idle'
  return { 'btn-ok': st === 'ok', 'btn-fail': st === 'fail' }
}

function rowTestBtnText(item: AiSavedConfig) {
  const r = rowTestState.value[item.id]
  if (r?.status === 'testing') return '测试中…'
  if (r?.status === 'ok') return `✓ ${r.ms ?? 0}ms`
  if (r?.status === 'fail') return '✕ 失败'
  if (item.health?.status === 'ok') return `✓ ${item.health.ms}ms`
  if (item.health?.status === 'error') return '✕ 不可用'
  return '测试连接'
}

function applyEnvDraft(draft: any) {
  envText.value = draft?.text || ''
}

async function copyEnv() {
  if (!envText.value) return
  try {
    await navigator.clipboard.writeText(envText.value)
    copiedEnv.value = true
    setTimeout(() => { copiedEnv.value = false }, 1500)
  } catch {}
}

const reasoningHint = computed(() => {
  const eff = form.value.reasoning_effort
  if (eff === 'default') return '不额外传递推理参数，遵循模型默认行为。'
  if (form.value.provider === 'deepseek') {
    if (eff === 'none') return 'DeepSeek 适配：发送 thinking={type:"disabled"} + reasoning_effort="none"（旧版 deepseek-reasoner 自动跳过冲突字段）。'
    const mapped = eff === 'medium' ? 'high' : eff
    return `DeepSeek 适配：发送 thinking={type:"enabled"} + reasoning_effort="${mapped}"，多轮对话自动剥离历史 reasoning_content。`
  }
  if (form.value.provider === 'mimo') {
    if (form.value.protocol === 'responses') {
      return `MiMo Responses 适配：发送 reasoning={effort:"${eff}"}。`
    }
    if (eff === 'none') return 'MiMo Chat 适配：发送 thinking={type:"disabled"} 关闭思考。'
    return `MiMo Chat 适配：发送 thinking={type:"enabled"} + reasoning_effort="${eff}"。`
  }
  if (form.value.protocol === 'responses') {
    return eff === 'none'
      ? 'OpenAI Responses：发送 reasoning={effort:"none"}。'
      : `OpenAI Responses：发送 reasoning={effort:"${eff}", summary:"auto"} 以返回可展开的推理摘要。`
  }
  return `OpenAI Chat Completions：发送 reasoning_effort="${eff}"。`
})
</script>

<template>
  <article class="wide ai-settings-card">
    <div class="ai-set-head">
      <div>
        <h3><Sparkles :size="16" /> AI 模型配置与多套管理</h3>
        <small>支持保存多套模型配置并随时切换、测试连通性；已就绪后可在全平台各配置页面通过自然语言生成配置。</small>
      </div>
      <div class="head-right">
        <span class="ai-status-pill" :class="{ on: cfg?.ready, bad: activeConfig?.health?.status === 'error' }">
          {{ activeConfig?.health?.status === 'error'
            ? '当前模型异常 · ' + activeConfig.name
            : cfg?.ready
              ? '当前启用 · ' + (activeConfig?.name || '')
              : '未就绪' }}
        </span>
        <button type="button" class="sm-btn" @click="startNew('openai')">
          <Plus :size="13" /> 新增模型配置
        </button>
      </div>
    </div>

    <!-- Saved model configs list -->
    <div v-if="cfg?.configs?.length" class="saved-list">
      <div
        v-for="item in cfg.configs"
        :key="item.id"
        class="saved-row"
        :class="{ active: cfg.active_id === item.id, editing: editingId === item.id }"
      >
        <div class="saved-info">
          <div class="saved-title">
            <span class="dot" :class="item.health?.status || 'unknown'" :title="item.health?.error || item.health?.status"></span>
            <b>{{ item.name }}</b>
            <span v-if="cfg.active_id === item.id" class="tag-active">当前启用</span>
            <span class="tag-sub">{{ cfg.providers[item.provider]?.label || item.provider }}</span>
            <span class="tag-sub">{{ item.protocol === 'responses' ? 'Responses' : 'Chat' }}</span>
          </div>
          <small class="saved-meta">
            模型：{{ item.model || '未填写' }} · 推理：{{ REASONING_LABELS[item.reasoning_effort] || item.reasoning_effort }}
            · 上次检测：{{ fmtTime(item.health?.last_checked) }}
          </small>
          <small v-if="item.health?.status === 'error' && item.health?.error" class="red">
            最近错误：{{ item.health.error }}
          </small>
        </div>
        <div class="saved-actions">
          <button
            v-if="cfg.active_id !== item.id"
            type="button"
            class="sm-btn"
            :disabled="busy"
            @click="activate(item)"
          >设为当前</button>
          <button
            type="button"
            class="sm-btn"
            :class="rowTestBtnClass(item)"
            :disabled="rowTestState[item.id]?.status === 'testing'"
            @click="testSavedRow(item)"
          >
            <PlugZap :size="12" /> {{ rowTestBtnText(item) }}
          </button>
          <button type="button" class="sm-btn" @click="editConfig(item)">
            <Edit3 :size="12" /> 编辑
          </button>
          <button type="button" class="sm-btn" :disabled="busy" @click="removeConfig(item)">
            <Trash2 :size="12" /> 删除
          </button>
        </div>
      </div>
    </div>
    <p v-else class="ai-note">尚未保存任何模型配置，请在下方选择预设并保存第一套模型配置。</p>

    <!-- Editor form -->
    <div class="editor-box">
      <div class="label-row">
        <b>{{ editingId ? `编辑配置 · ${editingSaved?.name || ''}` : '新建模型配置' }}</b>
        <div v-if="cfg" class="preset-pills">
          <small>快速套用预设：</small>
          <button
            v-for="(p, pid) in cfg.providers"
            :key="pid"
            type="button"
            class="sm-btn"
            :class="{ primary: form.provider === pid }"
            @click="applyPreset(pid)"
          >{{ p.label }}</button>
        </div>
      </div>

      <p v-if="providerMeta?.docs_note" class="ai-note">{{ providerMeta.docs_note }}</p>

      <div class="ai-form-grid">
        <div class="field">
          <label for="aiCfgName">配置名称</label>
          <input id="aiCfgName" v-model="form.name" maxlength="48" placeholder="例如：DeepSeek 日常 / MiMo 深度思考（留空自动命名）">
          <small>便于在多套配置与各页面快捷下拉框中区分。</small>
        </div>

        <div class="field">
          <label>认证方式</label>
          <div class="seg">
            <button type="button" :class="{ primary: form.auth_mode === 'api_key' }" @click="form.auth_mode = 'api_key'">
              <KeyRound :size="13" /> API Key
            </button>
            <button
              type="button"
              class="reserved-btn"
              :disabled="true"
              title="架构已预留，后续版本将支持通过 Sign in with ChatGPT 使用个人订阅额度"
            >
              <Lock :size="13" /> Sign in with ChatGPT（即将支持）
            </button>
          </div>
          <small>已预留 ChatGPT 订阅 OAuth 认证槽位，后续版本可平滑接入。</small>
        </div>

        <div class="field">
          <div class="label-row">
            <label for="aiKeyInput">API Key</label>
            <label v-if="reuseTarget"><input type="checkbox" v-model="reuseConfirmed">
              我确认将 {{reuseTarget[1]}} 的密钥发送给 {{reuseTarget[2]}} · {{reuseTarget[3]}}
            </label>
            <a
              v-if="providerMeta?.key_url"
              :href="providerMeta.key_url"
              target="_blank"
              rel="noopener noreferrer"
              class="key-link"
            >
              {{ providerMeta.key_label }} <ExternalLink :size="12" />
            </a>
          </div>
          <div class="inline-row">
            <input
              id="aiKeyInput"
              type="password"
              autocomplete="off"
              v-model="form.api_key"
              :placeholder="editingSaved?.has_key ? `已保存（${editingSaved.key_mask}），留空则保持不变` : '输入 API Key（sk-... / tp-...）'"
            >
            <button v-if="editingSaved?.has_key" type="button" :disabled="busy" title="清除已保存的 API Key" @click="clearKey">
              <Trash2 :size="13" /> 清除
            </button>
          </div>
          <small>密钥仅存于服务端数据库，不向浏览器返回明文。</small>
        </div>

        <div class="field">
          <label for="aiBaseUrl">API Base URL</label>
          <input id="aiBaseUrl" type="url" v-model="form.base_url" placeholder="https://api.openai.com/v1">
          <small>支持 https:// 或本机 http://127.0.0.1 / localhost（Ollama、vLLM 等）。</small>
        </div>

        <div class="field">
          <label>接口协议</label>
          <div class="seg">
            <button type="button" :class="{ primary: form.protocol === 'chat' }" @click="form.protocol = 'chat'">
              Chat Completions
            </button>
            <button type="button" :class="{ primary: form.protocol === 'responses' }" @click="form.protocol = 'responses'">
              Responses API
            </button>
          </div>
          <small v-if="form.provider === 'deepseek' && form.protocol === 'responses'" class="warn-txt">
            提示：DeepSeek 官方当前以 Chat Completions 为主，如遇 404 请切回 Chat Completions。
          </small>
          <small v-else>OpenAI 与 Xiaomi MiMo 均支持两种协议；Responses API 原生返回推理摘要。</small>
        </div>

        <div class="field">
          <div class="label-row">
            <label for="aiModel">模型名称</label>
            <button type="button" class="sm-btn" :disabled="fetchingModels" @click="fetchModels">
              <RefreshCw :size="12" :class="{ spin: fetchingModels }" /> {{ fetchingModels ? '获取中…' : '自动获取可用模型' }}
            </button>
          </div>
          <input
            id="aiModel"
            list="aiModelList"
            v-model="form.model"
            placeholder="点击右侧自动获取，或直接输入模型 ID"
          >
          <datalist id="aiModelList">
            <option v-for="m in models" :key="m" :value="m" />
          </datalist>
          <select v-if="models.length" v-model="form.model">
            <option v-for="m in models" :key="m" :value="m">{{ m }}</option>
          </select>
          <small v-if="modelStats" class="good">{{ modelStats }}</small>
          <small v-else>自动拉取时将过滤 TTS、ASR、Whisper、Embedding、Image、Video、Moderation 等非对话模型。</small>
        </div>

        <div class="field wide-field">
          <label for="aiReasoning">推理等级（Reasoning / Thinking）</label>
          <select id="aiReasoning" v-model="form.reasoning_effort">
            <option
              v-for="lv in (providerMeta?.reasoning_levels || ['default', 'none', 'low', 'medium', 'high'])"
              :key="lv"
              :value="lv"
            >
              {{ REASONING_LABELS[lv] || lv }}
            </option>
          </select>
          <small>{{ reasoningHint }}</small>
        </div>
      </div>

      <div class="actions">
        <button
          type="button"
          class="test-btn"
          :class="{ 'btn-ok': testState === 'ok', 'btn-fail': testState === 'fail' }"
          :disabled="testState === 'testing'"
          @click="testFormConnection"
        >
          <CheckCircle2 v-if="testState === 'ok'" :size="14" />
          <XCircle v-else-if="testState === 'fail'" :size="14" />
          <PlugZap v-else :size="14" />
          {{ testState === 'testing'
            ? '测试连接中…'
            : testState === 'ok'
              ? `连接通过 · ${testMs}ms`
              : testState === 'fail'
                ? '连接失败（重试）'
                : '测试连接' }}
        </button>
        <button type="button" class="primary" :disabled="busy" @click="save(true)">
          {{ busy ? '保存中…' : '保存并设为当前' }}
        </button>
        <button type="button" :disabled="busy" @click="save(false)">
          仅保存配置
        </button>
      </div>
      <p v-if="testState === 'fail' && testErr" class="red" role="alert">测试失败原因：{{ testErr }}</p>
      <p v-if="msg" class="good" role="status">{{ msg }}</p>
      <p v-if="err" class="red" role="alert">{{ err }}</p>
    </div>

    <!-- Scheduled auto health check -->
    <div class="editor-box">
      <div class="label-row">
        <b><Clock :size="14" /> 定时自动检测与不可用提醒</b>
        <button type="button" class="sm-btn" :disabled="batchTesting" @click="runBatchTest">
          <RefreshCw :size="12" :class="{ spin: batchTesting }" /> {{ batchTesting ? '检测中…' : '立即检测' }}
        </button>
      </div>

      <div class="ai-form-grid">
        <div class="field">
          <label class="chk">
            <input type="checkbox" v-model="monitor.enabled">
            启用后台定时自动测试
          </label>
          <small>由后台工作线程自动探测模型连通性，不可用时第一时间告警。</small>
        </div>

        <div class="field">
          <label>检测范围</label>
          <div class="seg">
            <button type="button" :class="{ primary: monitor.scope === 'active' }" @click="monitor.scope = 'active'">
              仅当前启用模型
            </button>
            <button type="button" :class="{ primary: monitor.scope === 'all' }" @click="monitor.scope = 'all'">
              全部已保存模型
            </button>
          </div>
        </div>

        <div class="field">
          <label>定时方式</label>
          <div class="seg">
            <button type="button" :class="{ primary: monitor.schedule_mode === 'interval' }" @click="monitor.schedule_mode = 'interval'">
              按间隔时间
            </button>
            <button type="button" :class="{ primary: monitor.schedule_mode === 'daily_time' }" @click="monitor.schedule_mode = 'daily_time'">
              按每日特定时间
            </button>
          </div>
        </div>

        <div v-if="monitor.schedule_mode === 'interval'" class="field">
          <label for="aiInterval">检测间隔（分钟，≥ 5，无 1440 上限）</label>
          <input id="aiInterval" type="number" min="5" max="525600" v-model.number="monitor.interval_minutes">
          <div class="seg">
            <button v-for="[m, lbl] in [[30,'30分钟'],[60,'1小时'],[360,'6小时'],[1440,'24小时'],[10080,'7天']]" :key="m" type="button" class="sm-btn" @click="monitor.interval_minutes = Number(m)">{{ lbl }}</button>
          </div>
          <small>当前周期：{{ formatIntervalHuman(monitor.interval_minutes) }}</small>
        </div>

        <div v-else class="field">
          <label>每日固定检测时间点（最多 12 个）</label>
          <div class="inline-row">
            <input type="time" v-model="newTime">
            <button type="button" class="sm-btn" @click="addDailyTime"><Plus :size="12" /> 添加时间</button>
          </div>
          <div class="time-chips">
            <span v-for="t in monitor.daily_times" :key="t" class="time-chip">
              {{ t }}
              <button v-if="monitor.daily_times.length > 1" type="button" @click="removeDailyTime(t)">×</button>
            </span>
          </div>
          <label>时区（IANA）
            <input list="aiTzList" v-model="monitor.timezone" maxlength="64">
          </label>
          <datalist id="aiTzList">
            <option value="Asia/Shanghai" /><option value="UTC" /><option value="Asia/Hong_Kong" /><option value="Asia/Tokyo" /><option value="America/New_York" />
          </datalist>
        </div>

        <div class="field wide-field">
          <label>不可用提醒渠道</label>
          <div class="seg">
            <label class="chk"><input type="checkbox" v-model="monitor.notify_home"> 首页「异常与待办中心」标红/提醒</label>
            <label class="chk"><input type="checkbox" v-model="monitor.notify_email"> 发送管理员告警邮件（复用 SMTP 凭据，首次故障与恢复各发一次）</label>
          </div>
        </div>
      </div>

      <div class="actions">
        <button type="button" class="primary" :disabled="monBusy" @click="saveMonitor">
          {{ monBusy ? '保存中…' : '保存巡检设置' }}
        </button>
        <span v-if="monMsg" class="good" role="status">{{ monMsg }}</span>
        <span v-if="monErr" class="red" role="alert">{{ monErr }}</span>
      </div>
    </div>
  </article>

  <article class="wide ai-settings-card">
    <div class="ai-set-head">
      <div>
        <h3>部署 `.env` 智能配置助手</h3>
        <small>用自然语言描述公网域名、证书模式、SSH 设备、DDNS 或链路目标，自动生成合法的单行 `.env` 配置片段（含严格 JSON 转义校验）。</small>
      </div>
    </div>
    <AiConfigAssist
      scene="deploy_env"
      standalone
      apply-label="填入下方文本框"
      @apply="applyEnvDraft"
    />
    <div v-if="envText" class="env-out">
      <div class="label-row">
        <b>生成的 .env 片段</b>
        <button type="button" class="sm-btn" @click="copyEnv">
          <Check v-if="copiedEnv" :size="12" /><Copy v-else :size="12" /> {{ copiedEnv ? '已复制' : '复制内容' }}
        </button>
      </div>
      <textarea v-model="envText" rows="7" class="env-area" />
    </div>
  </article>
</template>

<style scoped>
.ai-settings-card{display:flex;flex-direction:column;gap:12px}
.ai-set-head{display:flex;align-items:flex-start;justify-content:space-between;gap:12px;flex-wrap:wrap}
.ai-set-head h3{margin:0;font-size:15px;display:inline-flex;align-items:center;gap:6px}
.ai-set-head small{display:block;margin-top:3px;opacity:.75}
.head-right{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.ai-status-pill{font-size:12px;padding:4px 10px;border-radius:999px;border:1px solid var(--line);background:var(--surface2);white-space:nowrap}
.ai-status-pill.on{border-color:var(--green);color:var(--green)}
.ai-status-pill.bad{border-color:var(--red);color:var(--red)}
.saved-list{display:flex;flex-direction:column;gap:8px}
.saved-row{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;padding:10px 12px;border-radius:10px;border:1px solid var(--line);background:var(--surface2)}
.saved-row.active{border-color:var(--blue)}
.saved-row.editing{background:color-mix(in srgb,var(--blue) 7%,var(--surface2))}
.saved-info{display:flex;flex-direction:column;gap:3px;min-width:220px;flex:1}
.saved-title{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.saved-meta{opacity:.75;font-size:12px}
.saved-actions{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.dot{width:8px;height:8px;border-radius:50%;display:inline-block;background:#8b95a5}
.dot.ok{background:var(--green,#18a058)}
.dot.error{background:var(--red,#d64545)}
.tag-active{font-size:11px;padding:1px 7px;border-radius:999px;background:var(--blue);color:#fff}
.tag-sub{font-size:11px;padding:1px 6px;border-radius:6px;border:1px solid var(--line);opacity:.85}
.editor-box{border:1px solid var(--line);border-radius:12px;padding:12px 14px;background:var(--surface);display:flex;flex-direction:column;gap:12px}
.preset-pills{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.ai-note{margin:0;font-size:12px;opacity:.85;padding:8px 10px;border-radius:8px;background:var(--surface2);border:1px solid var(--line)}
.ai-form-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
.field{display:flex;flex-direction:column;gap:6px}
.wide-field{grid-column:1/-1}
.field label.chk{flex-direction:row;align-items:center;gap:6px;cursor:pointer;display:inline-flex}
.label-row{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.inline-row{display:flex;gap:6px;align-items:center}
.inline-row input{flex:1}
.key-link{display:inline-flex;align-items:center;gap:4px;font-size:12px;color:var(--blue);text-decoration:none}
.key-link:hover{text-decoration:underline}
.seg{display:flex;gap:6px;flex-wrap:wrap;align-items:center}
.reserved-btn{opacity:.6;cursor:not-allowed;border-style:dashed}
.sm-btn{display:inline-flex;align-items:center;gap:4px;padding:4px 9px;font-size:12px}
.test-btn{display:inline-flex;align-items:center;gap:5px;transition:background .15s,border-color .15s,color .15s}
.btn-ok{background:var(--green,#18a058)!important;border-color:var(--green,#18a058)!important;color:#fff!important}
.btn-fail{background:var(--red,#d64545)!important;border-color:var(--red,#d64545)!important;color:#fff!important}
.time-chips{display:flex;gap:6px;flex-wrap:wrap}
.time-chip{display:inline-flex;align-items:center;gap:4px;padding:3px 8px;border-radius:999px;border:1px solid var(--line);background:var(--surface2);font-size:12px}
.time-chip button{border:none;background:transparent;color:inherit;padding:0 2px;cursor:pointer;font-size:13px}
.warn-txt{color:#d9822b}
.actions{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.good{color:var(--green);margin:0}
.red{color:var(--red);margin:0}
.env-out{display:flex;flex-direction:column;gap:6px}
.env-area{width:100%;box-sizing:border-box;font-family:monospace;font-size:12px;padding:10px;border-radius:8px;border:1px solid var(--line);background:var(--th-bg);color:var(--text)}
.spin{animation:spin 1s linear infinite}
@keyframes spin{from{transform:rotate(0)}to{transform:rotate(360deg)}}
@media(max-width:780px){
  .ai-form-grid{grid-template-columns:1fr}
}
</style>
