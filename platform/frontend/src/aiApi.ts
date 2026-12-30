import { ref } from 'vue'

export interface AiProviderMeta {
  id: string
  label: string
  base_url: string
  protocols: string[]
  default_protocol: string
  reasoning_levels: string[]
  key_url: string
  key_label: string
  supports_chatgpt_oauth: boolean
  docs_note: string
}

export interface AiHealthState {
  status: 'unknown' | 'ok' | 'error'
  last_checked: number
  ms: number
  error: string
  fail_count: number
  alerted: boolean
}

export interface AiSavedConfig {
  id: string
  name: string
  provider: string
  base_url: string
  model: string
  protocol: 'chat' | 'responses'
  reasoning_effort: string
  auth_mode: 'api_key' | 'chatgpt_oauth'
  has_key: boolean
  key_mask: string
  ready: boolean
  health: AiHealthState
  oauth_reservation?: {
    provider: string
    status: string
    account_hint: string
    expires_at: number
  }
}

export interface AiMonitorConfig {
  enabled: boolean
  schedule_mode: 'interval' | 'daily_time'
  interval_minutes: number
  daily_times: string[]
  timezone: string
  last_slot?: string
  scope: 'active' | 'all'
  notify_home: boolean
  notify_email: boolean
}

export interface AiConfigState {
  version: number
  active_id: string
  ready: boolean
  configs: AiSavedConfig[]
  monitor: AiMonitorConfig
  providers: Record<string, AiProviderMeta>
  saved_id?: string
}

export interface AiGenerateResult {
  summary: string
  draft: any
  warnings: string[]
  reasoning: string
  usage: Record<string, any>
  meta: {
    config_id?: string
    config_name?: string
    provider: string
    protocol: string
    model: string
    reasoning_effort: string
    ms: number
  }
  assistant_text: string
}

export const aiConfigCache = ref<AiConfigState | null>(null)

export async function aiRequest<T = any>(path: string, body?: any, retry = true): Promise<T> {
  const token = sessionStorage.sid || ''
  const resp = await fetch('/api/ai/' + path, {
    method: body !== undefined ? 'POST' : 'GET',
    headers: {
      'Content-Type': 'application/json',
      'X-Session': token,
    },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  })
  if (resp.status === 428 && retry && typeof (window as any).reauth === 'function') {
    await (window as any).reauth()
    return aiRequest<T>(path, body, false)
  }
  if (resp.status === 401) {
    sessionStorage.removeItem('sid')
    location.reload()
    throw new Error('登录已过期，请重新登录')
  }
  let data: any = null
  try {
    data = await resp.json()
  } catch {
    data = null
  }
  if (!resp.ok) {
    const err: any = new Error(data?.error || `请求失败（HTTP ${resp.status}）`)
    if (data?.reasoning) err.reasoning = data.reasoning
    throw err
  }
  return data as T
}

export async function fetchAiConfig(force = false): Promise<AiConfigState> {
  if (!force && aiConfigCache.value) return aiConfigCache.value
  const cfg = await aiRequest<AiConfigState>('config')
  aiConfigCache.value = cfg
  return cfg
}

export const SCENE_META: Record<string, { title: string; placeholder: string; examples: string[] }> = {
  device_schedule: {
    title: '设备开关机与告警静默策略',
    placeholder: '请描述该设备的开关机规律与告警静默需求，例如：工作日夜间关机、周末晚起、按需开机…',
    examples: [
      '工作日 23:30 到次日 07:00 关机，周末 00:00 到 09:00 关机，前后各宽限 10 分钟，期间跳过采集，不报离线与心跳告警',
      '这台开发机按需开关，离线时静默告警和首页待办，开机正常监控',
      '每天凌晨 01:00 到 06:00 关机，期间每 5 分钟降频探测一次，进入窗口时自动静默此前已触发的告警',
    ],
  },
  device_limits: {
    title: '单设备独立告警阈值',
    placeholder: '请描述需要为该设备单独覆盖的告警阈值（未提及的将自动继承全局）',
    examples: [
      '这台老服务器热区温度到 85°C 再告警，CPU 95% 且连续 3 次再报，其余继承全局',
      '路由器内存 90% 告警、丢包 15% 或延迟 200ms 告警，离线连续 5 次再报',
      '存储服务器卷占用 92%、硬盘温度 55°C 告警',
    ],
  },
  workflow: {
    title: '工作流编排',
    placeholder: '请描述触发条件、检查/计算/审批/通知步骤与分支逻辑',
    examples: [
      '每 30 分钟检查 ecs 节点根分区已用空间，若大于 0 就发送包含结果 {x} 的站内通知',
      '手动触发：先检查 ecs 负载，再做心跳服务 HTTP 健康检查，然后人工审批，通过后打 test-v2 标记并发送通知',
      '每 60 分钟采集 ecs 内存可用量，换算成 MiB（x / 1024），如果小于 512 就发站内告警通知',
    ],
  },
  api_route: {
    title: '自定义只读查询接口',
    placeholder: '请描述接口路径、数据源（设备/链路/汇总）、返回字段、字段别名与限流',
    examples: [
      '建一个叫 home-health 的设备状态接口，返回在线状态、CPU、内存和计划关机标记，字段别名为 ok/cpu_pct/mem_pct，每分钟限流 30 次',
      '建一个链路质量接口 net-quality，返回平均延迟与丢包率，每分钟 60 次',
      '建一个设备汇总接口 fleet-summary，每分钟限流 120 次，暂不发布',
    ],
  },
  mcp_instance: {
    title: 'MCP 工具实例与权限矩阵',
    placeholder: '请描述实例路径名、认证方式、限流及各应用允许调用的只读/写入工具',
    examples: [
      '新建只读 MCP 实例 ops-ro，允许 API Key 和 OAuth 认证，每分钟限流 120 次，给所有应用开放 devices、links、tables、rows',
      '新建运维 MCP 实例 ops-admin，仅允许 HMAC 认证，每分钟 60 次',
      '新建工作流触发实例 flow-mcp，使用 API Key，开放 workflows、run 和 status 工具',
    ],
  },
  business_table: {
    title: '可视化业务数据表',
    placeholder: '请描述数据表名称以及需要记录的业务字段与类型',
    examples: [
      '建一张温湿度传感器表 sensors，包含位置名称、温度数值、湿度数值、是否告警',
      '建一张运维巡检记录表 inspect_logs，包含节点名、得分、是否通过、备注',
      '建一张家庭宽带测速表 speedtests，包含运营商、下载速率、上传速率、延迟毫秒',
    ],
  },
  business_bucket: {
    title: '应用文件存储策略',
    placeholder: '请描述主存储（ECS/NAS/S3）、离线策略、副本、配额与保留天数',
    examples: [
      '优先存远端 NAS，NAS 离线时先本地暂存 64 MiB，总配额 512 MiB，保留 30 天后自动清理',
      '主存 Amazon S3，本地 ECS 做副本，主存离线时切换备用，配额 1024 MiB，长期保留',
      '仅存本机 ECS，配额 256 MiB，保留 7 天自动清理',
    ],
  },
  execution_job: {
    title: '执行中心只读巡检任务',
    placeholder: '请描述要巡检的节点、动作、采样次数、间隔、超时与并发数',
    examples: [
      '对本机节点采样 5 次系统负载，间隔 3 秒，超时 30 秒，失败重试 1 次',
      '对所有可用节点检查根分区容量，单次采样，并发 4，超时 20 秒',
      '对本机节点连续采 3 次内存与交换空间，间隔 5 秒，重试 2 次',
    ],
  },
  deploy_env: {
    title: '部署 .env 配置文件',
    placeholder: '请描述您的部署模式、访问方式、域名/证书、SSH 采集目标、DDNS 或链路监测需求',
    examples: [
      '标准部署，公网域名 https://observe.example.com，自动申请 Let\'s Encrypt 证书，邮箱 admin@example.com',
      '最小化本机回环安装，仅启用 collector 和 platform',
      '添加一台 SSH 采集节点 nas（monitor@192.168.1.10），监测域名 nas.example.com（HTTPS 443），并添加 ecs 出口链路 uplink',
    ],
  },
}

export const REASONING_LABELS: Record<string, string> = {
  default: '默认（不覆盖）',
  none: '关闭思考 (none)',
  minimal: '极低 (minimal)',
  low: '低 (low)',
  medium: '中 (medium)',
  high: '高 (high)',
  xhigh: '极高 (xhigh)',
  max: '最大 (max)',
}
