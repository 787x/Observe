<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { Sparkles, RefreshCw, ExternalLink, KeyRound, Lock, Copy, Check, Trash2 } from 'lucide-vue-next'
import { aiRequest, fetchAiConfig, aiConfigCache, REASONING_LABELS, type AiConfigState } from './aiApi'
import AiConfigAssist from './AiConfigAssist.vue'

const cfg = ref<AiConfigState | null>(null)
const selectedProvider = ref('openai')
const form = ref({
  base_url: 'https://api.openai.com/v1',
  model: '',
  protocol: 'chat' as 'chat' | 'responses',
  reasoning_effort: 'default',
  auth_mode: 'api_key' as 'api_key' | 'chatgpt_oauth',
  api_key: '',
})
const models = ref<string[]>([])
const modelStats = ref('')
const busy = ref(false)
const fetchingModels = ref(false)
const msg = ref('')
const err = ref('')
const envText = ref('')
const copiedEnv = ref(false)

const providerMeta = computed(() => cfg.value?.providers?.[selectedProvider.value])
const savedProfile = computed(() => cfg.value?.profiles?.[selectedProvider.value])

function loadProviderForm(pid: string) {
  selectedProvider.value = pid
  msg.value = ''
  err.value = ''
  models.value = []
  modelStats.value = ''
  const p = cfg.value?.profiles?.[pid]
  const meta = cfg.value?.providers?.[pid]
  form.value = {
    base_url: p?.base_url || meta?.base_url || '',
    model: p?.model || '',
    protocol: (p?.protocol || meta?.default_protocol || 'chat') as 'chat' | 'responses',
    reasoning_effort: p?.reasoning_effort || 'default',
    auth_mode: (p?.auth_mode || 'api_key') as 'api_key' | 'chatgpt_oauth',
    api_key: '',
  }
}

async function init() {
  try {
    const data = await fetchAiConfig(true)
    cfg.value = data
    loadProviderForm(data.active_provider || 'openai')
  } catch (e: any) {
    err.value = e?.message || '读取 AI 模型配置失败'
  }
}

onMounted(init)

async function fetchModels() {
  fetchingModels.value = true
  err.value = ''
  msg.value = ''
  modelStats.value = ''
  try {
    const res = await aiRequest<{ models: string[]; total: number; excluded: number }>('models', {
      provider: selectedProvider.value,
      base_url: form.value.base_url.trim(),
      api_key: form.value.api_key.trim() || undefined,
      auth_mode: form.value.auth_mode,
    })
    models.value = res.models
    modelStats.value = `已获取 ${res.models.length} 个可用对话模型` + (res.excluded ? `（已自动排除 ${res.excluded} 个 TTS/ASR/向量/图像等非对话模型）` : '')
    if (!form.value.model && res.models.length) {
      form.value.model = res.models[0]
    }
  } catch (e: any) {
    err.value = e?.message || '获取模型列表失败'
  } finally {
    fetchingModels.value = false
  }
}

async function save() {
  busy.value = true
  err.value = ''
  msg.value = ''
  try {
    const res = await aiRequest<AiConfigState>('config', {
      provider: selectedProvider.value,
      base_url: form.value.base_url.trim(),
      model: form.value.model.trim(),
      protocol: form.value.protocol,
      reasoning_effort: form.value.reasoning_effort,
      auth_mode: form.value.auth_mode,
      api_key: form.value.api_key.trim() || undefined,
      set_active: true,
    })
    cfg.value = res
    aiConfigCache.value = res
    form.value.api_key = ''
    msg.value = `已保存并启用「${providerMeta.value?.label || selectedProvider.value}」模型配置`
  } catch (e: any) {
    err.value = e?.message || '保存配置失败'
  } finally {
    busy.value = false
  }
}

async function clearKey() {
  if (!confirm(`确认清除「${providerMeta.value?.label}」已保存的 API Key？`)) return
  busy.value = true
  err.value = ''
  msg.value = ''
  try {
    const res = await aiRequest<AiConfigState>('config', {
      op: 'clear_key',
      provider: selectedProvider.value,
    })
    cfg.value = res
    aiConfigCache.value = res
    msg.value = '已清除该预设的 API Key'
  } catch (e: any) {
    err.value = e?.message || '清除密钥失败'
  } finally {
    busy.value = false
  }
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
  if (selectedProvider.value === 'deepseek') {
    if (eff === 'none') return 'DeepSeek 适配：发送 thinking={type:"disabled"} + reasoning_effort="none"（旧版 deepseek-reasoner 自动跳过冲突字段）。'
    const mapped = eff === 'medium' ? 'high' : eff
    return `DeepSeek 适配：发送 thinking={type:"enabled"} + reasoning_effort="${mapped}"，多轮对话自动剥离历史 reasoning_content。`
  }
  if (selectedProvider.value === 'mimo') {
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
        <h3><Sparkles :size="16" /> AI 智能配置与模型设置</h3>
        <small>配置后即可在设备开关机策略、告警阈值、工作流、自定义接口、MCP、数据表、存储策略与执行中心使用自然语言生成配置。</small>
      </div>
      <span class="ai-status-pill" :class="{ on: cfg?.ready }">
        {{ cfg?.ready ? '已就绪 · ' + (cfg.providers[cfg.active_provider]?.label || cfg.active_provider) : '未配置完成' }}
      </span>
    </div>

    <div v-if="cfg" class="ai-provider-tabs">
      <button
        v-for="(p, pid) in cfg.providers"
        :key="pid"
        type="button"
        class="ai-provider-tab"
        :class="{ active: selectedProvider === pid }"
        @click="loadProviderForm(pid)"
      >
        <b>{{ p.label }}</b>
        <small>{{ cfg.active_provider === pid && cfg.ready ? '当前启用' : cfg.profiles[pid]?.has_key ? '已存密钥' : '预设' }}</small>
      </button>
    </div>

    <p v-if="providerMeta?.docs_note" class="ai-note">{{ providerMeta.docs_note }}</p>

    <div class="ai-form-grid">
      <div class="field">
        <label>认证方式</label>
        <div class="seg">
          <button
            type="button"
            :class="{ primary: form.auth_mode === 'api_key' }"
            @click="form.auth_mode = 'api_key'"
          >
            <KeyRound :size="13" /> API Key
          </button>
          <button
            type="button"
            class="reserved-btn"
            :disabled="true"
            title="架构已预留，后续版本将支持通过 Sign in with ChatGPT 使用个人订阅额度"
          >
            <Lock :size="13" /> Sign in with ChatGPT（订阅额度 · 即将支持）
          </button>
        </div>
        <small>当前使用 API Key 认证；底层已预留 ChatGPT 订阅 OAuth 认证槽位，后续版本可直接平滑接入。</small>
      </div>

      <div class="field">
        <div class="label-row">
          <label for="aiKeyInput">API Key</label>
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
            :placeholder="savedProfile?.has_key ? `已保存（${savedProfile.key_mask}），留空则保持不变` : '输入 API Key（sk-... / tp-...）'"
          >
          <button v-if="savedProfile?.has_key" type="button" :disabled="busy" title="清除已保存的 API Key" @click="clearKey">
            <Trash2 :size="13" /> 清除
          </button>
        </div>
        <small>密钥仅存于服务端数据库，不向浏览器返回明文。</small>
      </div>

      <div class="field">
        <label for="aiBaseUrl">API Base URL</label>
        <input id="aiBaseUrl" type="url" v-model="form.base_url" placeholder="https://api.openai.com/v1">
        <small>支持 https:// 地址或本机 http://127.0.0.1 / localhost（Ollama、vLLM 等）。</small>
      </div>

      <div class="field">
        <label>接口协议</label>
        <div class="seg">
          <button type="button" :class="{ primary: form.protocol === 'chat' }" @click="form.protocol = 'chat'">
            Chat Completions (/chat/completions)
          </button>
          <button type="button" :class="{ primary: form.protocol === 'responses' }" @click="form.protocol = 'responses'">
            Responses API (/responses)
          </button>
        </div>
        <small v-if="selectedProvider === 'deepseek' && form.protocol === 'responses'" class="warn-txt">
          提示：DeepSeek 官方当前以 Chat Completions 为主，如遇 404 请切回 Chat Completions。
        </small>
        <small v-else>OpenAI 与 Xiaomi MiMo 均支持两种协议；Responses API 原生返回结构化推理摘要。</small>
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

      <div class="field">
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
      <button type="button" class="primary" :disabled="busy" @click="save">
        {{ busy ? '保存中…' : '保存并启用当前预设' }}
      </button>
      <span v-if="msg" class="good" role="status">{{ msg }}</span>
      <span v-if="err" class="red" role="alert">{{ err }}</span>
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
.ai-status-pill{font-size:12px;padding:4px 10px;border-radius:999px;border:1px solid var(--line);background:var(--surface2);white-space:nowrap}
.ai-status-pill.on{border-color:var(--green);color:var(--green)}
.ai-provider-tabs{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
.ai-provider-tab{text-align:left;padding:10px 12px;border-radius:10px;border:1px solid var(--line);background:var(--surface2);color:var(--text);cursor:pointer;display:flex;flex-direction:column;gap:2px}
.ai-provider-tab:hover{border-color:var(--blue)}
.ai-provider-tab.active{border-color:var(--blue);background:color-mix(in srgb,var(--blue) 9%,var(--surface))}
.ai-provider-tab small{font-size:11px;opacity:.75}
.ai-note{margin:0;font-size:12px;opacity:.85;padding:8px 10px;border-radius:8px;background:var(--surface2);border:1px solid var(--line)}
.ai-form-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
.field{display:flex;flex-direction:column;gap:6px}
.label-row{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.inline-row{display:flex;gap:6px;align-items:center}
.inline-row input{flex:1}
.key-link{display:inline-flex;align-items:center;gap:4px;font-size:12px;color:var(--blue);text-decoration:none}
.key-link:hover{text-decoration:underline}
.seg{display:flex;gap:6px;flex-wrap:wrap}
.reserved-btn{opacity:.6;cursor:not-allowed;border-style:dashed}
.sm-btn{display:inline-flex;align-items:center;gap:4px;padding:4px 9px;font-size:12px}
.warn-txt{color:#d9822b}
.actions{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.good{color:var(--green)}
.red{color:var(--red)}
.env-out{display:flex;flex-direction:column;gap:6px}
.env-area{width:100%;box-sizing:border-box;font-family:monospace;font-size:12px;padding:10px;border-radius:8px;border:1px solid var(--line);background:var(--th-bg);color:var(--text)}
.spin{animation:spin 1s linear infinite}
@keyframes spin{from{transform:rotate(0)}to{transform:rotate(360deg)}}
@media(max-width:780px){
  .ai-provider-tabs,.ai-form-grid{grid-template-columns:1fr}
}
</style>
