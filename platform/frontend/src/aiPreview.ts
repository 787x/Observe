export interface PreviewCell {
  text: string
  tone?: 'ok' | 'warn' | 'muted' | 'blue' | 'code'
}

export interface PreviewRow {
  id: string
  cells: PreviewCell[]
  defaultChecked?: boolean
  locked?: boolean
}

export interface PreviewTableSpec {
  columns: string[]
  rows: PreviewRow[]
  itemUnit: string
}

const DAY_NAMES: Record<number, string> = { 1: '周一', 2: '周二', 3: '周三', 4: '周四', 5: '周五', 6: '周六', 7: '周日' }
const SCHED_MODES: Record<string, string> = {
  always_on: '7×24 常开',
  scheduled: '按星期与时段计划关机',
  on_demand: '按需开机（离线不告警）',
}
const SUPPRESS_NAMES: Record<string, string> = {
  offline: '静默设备离线 / 采集失败告警',
  heartbeat: '静默公网心跳超时告警',
  ddns: '静默关联 DDNS / Web 不可达',
  links: '静默该设备发起的链路告警',
  home_todo: '首页待办与全局状态不标红',
}
const LIMIT_NAMES: Record<string, [string, string]> = {
  busy: ['CPU 使用率', '%'],
  ram: ['内存占用', '%'],
  disk: ['存储卷占用', '%'],
  hot: ['热区温度', '°C'],
  drive: ['硬盘温度', '°C'],
  loss: ['链路丢包率', '%'],
  latency: ['链路延迟', ' ms'],
  quota: ['月度发送流量（ECS）', ' GB'],
  offline_checks: ['连续离线触发次数', ' 次'],
  high_checks: ['连续超限触发次数', ' 次'],
}
const WF_KINDS: Record<string, string> = {
  check: '节点检查',
  condition: '条件分支',
  approval: '人工审批',
  http: 'HTTP 健康检查',
  python: '算术表达式',
  script: 'Python 脚本',
  deploy: '发布计算服务',
  release: '测试版本标记',
  notify: '站内通知',
}
const WF_MODES: Record<string, string> = {
  manual: '手动 / API 触发',
  timer: '定时间隔触发',
  event: 'GitHub Webhook 触发',
}
const EX_ACTIONS: Record<string, string> = {
  system: '运行时间与核心数',
  load: '系统负载',
  memory: '内存与交换空间',
  disk: '根分区容量',
  traffic: '网卡累计收发',
}
const OP_NAMES: Record<string, string> = { gt: '>', lt: '<', eq: '=', ge: '≥', le: '≤' }
const API_SOURCES: Record<string, string> = { devices: '设备状态', links: '链路质量', summary: '设备汇总' }
const API_FIELDS: Record<string, string> = {
  id: '标识', missing: '缺测', online: '在线', paused: '暂停', scheduled_off: '计划关机',
  sample: '采样时间', cpu: 'CPU', ram: '内存', disk: '磁盘', temperature: '温度',
  rx: '接收', tx: '发送', avg: '平均延迟', loss: '丢包率', count: '发送次数',
  received: '收到次数', total: '设备总数',
}
const METHOD_NAMES: Record<string, string> = { key: 'API Key / Bearer', oauth: 'OAuth 2.0 只读', hmac: 'HMAC 签名' }
const WRITE_TOOLS = new Set(['insert', 'run'])
const STORE_NAMES: Record<string, string> = { ecs: 'ECS 本地', nas: '远端 NAS', s3: 'Amazon S3' }
const BUCKET_MODES: Record<string, string> = { stage: '限额暂存后补传', fallback: '写入备用后补传', reject: '拒绝上传' }
const COL_TYPES: Record<string, string> = { text: '文本 (text)', number: '数值 (number)', bool: '布尔值 (bool)' }

function formatDays(days: number[]): string {
  const sorted = [...new Set(days || [])].sort((a, b) => a - b)
  if (sorted.length === 7) return '每天（周一至周日）'
  if (sorted.join(',') === '1,2,3,4,5') return '工作日（周一至周五）'
  if (sorted.join(',') === '6,7') return '周末（周六、周日）'
  return sorted.map(d => DAY_NAMES[d] || String(d)).join('、')
}

export function buildPreviewSpec(scene: string, draft: any): PreviewTableSpec | null {
  if (!draft || typeof draft !== 'object') return null

  if (scene === 'device_schedule') {
    const rows: PreviewRow[] = []
    rows.push({
      id: 'mode',
      locked: true,
      cells: [
        { text: '运行模式', tone: 'blue' },
        { text: SCHED_MODES[draft.mode] || draft.mode, tone: 'ok' },
        { text: `时区：${draft.timezone || 'Asia/Shanghai'}` },
      ],
    })
    if (draft.mode === 'scheduled' && Array.isArray(draft.windows)) {
      draft.windows.forEach((w: any, idx: number) => {
        const overnight = w.end && w.start && w.end < w.start ? '（跨午夜）' : w.start === w.end ? '（全天）' : ''
        rows.push({
          id: `win:${idx}`,
          cells: [
            { text: `关机时段 #${idx + 1}`, tone: 'blue' },
            { text: `${formatDays(w.days)} · ${w.start} → ${w.end}${overnight}`, tone: 'code' },
            { text: w.label || '计划关机时段' },
          ],
        })
      })
      rows.push({
        id: 'grace',
        cells: [
          { text: '宽限期', tone: 'muted' },
          { text: `关机前 ${draft.grace_before ?? 5} 分钟 / 开机后 ${draft.grace_after ?? 10} 分钟` },
          { text: '避免关机或开机自检边缘误报' },
        ],
      })
      rows.push({
        id: 'action',
        cells: [
          { text: '窗口采集策略', tone: 'muted' },
          {
            text: draft.window_action === 'probe'
              ? `降频探测（每 ${draft.probe_interval ?? 300} 秒）`
              : '跳过 SSH 采集',
            tone: draft.window_action === 'probe' ? 'ok' : 'blue',
          },
          { text: draft.window_action === 'probe' ? '提前开机可自动感知' : '不产生失败样本' },
        ],
      })
    }
    if (draft.clear_active_on_window) {
      rows.push({
        id: 'clear_active',
        cells: [
          { text: '已触发告警', tone: 'warn' },
          { text: '进入窗口时自动静默', tone: 'warn' },
          { text: '勾选则自动清除此前已触发的离线告警' },
        ],
      })
    }
    const sup = draft.suppress || {}
    for (const [k, label] of Object.entries(SUPPRESS_NAMES)) {
      if (k in sup) {
        rows.push({
          id: `sup:${k}`,
          defaultChecked: true,
          cells: [
            { text: '静默开关', tone: 'muted' },
            { text: sup[k] ? '开启静默' : '保持告警', tone: sup[k] ? 'ok' : 'muted' },
            { text: label },
          ],
        })
      }
    }
    return { columns: ['配置类别', '生效规则', '说明'], rows, itemUnit: '项策略' }
  }

  if (scene === 'device_limits') {
    const rows: PreviewRow[] = Object.entries(draft).map(([k, v]) => {
      const [label, unit] = LIMIT_NAMES[k] || [k, '']
      return {
        id: `lim:${k}`,
        cells: [
          { text: label, tone: 'blue' },
          { text: `${v}${unit}`, tone: 'ok' },
          { text: '覆盖该设备的独立告警阈值（取消勾选则继承全局）' },
        ],
      }
    })
    return { columns: ['监控指标', '独立阈值', '说明'], rows, itemUnit: '项阈值' }
  }

  if (scene === 'workflow') {
    const cfg = draft.config || {}
    const rows: PreviewRow[] = []
    const trigDesc = cfg.mode === 'timer'
      ? `每 ${cfg.minutes} 分钟执行一次`
      : cfg.mode === 'event'
        ? `订阅 ${cfg.sub || '待选'} · 事件 ${cfg.topic || 'release'}`
        : '手动点击或 API 触发'
    rows.push({
      id: 'meta',
      locked: true,
      cells: [
        { text: '基本信息', tone: 'blue' },
        { text: draft.name || '未命名工作流', tone: 'ok' },
        { text: `${WF_MODES[cfg.mode] || cfg.mode}（${trigDesc}）` },
      ],
    })
    ;(cfg.steps || []).forEach((s: any, idx: number) => {
      let detail = ''
      let tone: PreviewCell['tone'] = 'blue'
      if (s.kind === 'check') detail = `节点 ${s.node} · ${EX_ACTIONS[s.action] || s.action}（字段 #${s.field}）`
      else if (s.kind === 'condition') {
        const ow = s.otherwise === -1 ? '失败并回滚' : s.otherwise === 0 ? '正常结束' : `跳转至第 ${s.otherwise} 步`
        detail = `判断 x ${OP_NAMES[s.op] || s.op} ${s.limit}，否则${ow}`
      } else if (s.kind === 'http') detail = `GET ${s.target === 'console' ? '公网控制台' : '本机心跳服务'}`
      else if (s.kind === 'python') detail = `表达式：${s.expr}`
      else if (s.kind === 'script') { detail = `沙箱脚本（${(s.source || '').length} 字符）`; tone = 'warn' }
      else if (s.kind === 'deploy') { detail = `发布计算服务（验收 ${s.probe} → ${s.expected}）`; tone = 'warn' }
      else detail = s.text || ''
      rows.push({
        id: `step:${idx}`,
        cells: [
          { text: `步骤 ${idx + 1}`, tone },
          { text: WF_KINDS[s.kind] || s.kind, tone: 'ok' },
          { text: detail },
        ],
      })
    })
    return { columns: ['阶段', '类型 / 名称', '执行内容'], rows, itemUnit: '项步骤' }
  }

  if (scene === 'api_route') {
    const rows: PreviewRow[] = []
    rows.push({
      id: 'base',
      locked: true,
      cells: [
        { text: '接口路径', tone: 'blue' },
        { text: `/api/v1/…/${draft.slug}`, tone: 'code' },
        { text: `数据源：${API_SOURCES[draft.source] || draft.source} · 限流 ${draft.rpm} 次/分` },
      ],
    })
    const aliases = draft.options?.aliases || {}
    ;(draft.fields || []).forEach((f: string) => {
      rows.push({
        id: `field:${f}`,
        cells: [
          { text: '返回字段', tone: 'muted' },
          { text: aliases[f] ? `${f} → ${aliases[f]}` : f, tone: 'code' },
          { text: API_FIELDS[f] || f },
        ],
      })
    })
    if (Array.isArray(draft.clients) && draft.clients.length) {
      rows.push({
        id: 'clients',
        cells: [
          { text: '授权应用', tone: 'blue' },
          { text: draft.clients.map((id: number) => `应用 #${id}`).join('、'), tone: 'ok' },
          { text: '允许调用此接口的应用' },
        ],
      })
    }
    if (draft.options?.anonymous) {
      rows.push({
        id: 'anonymous',
        cells: [
          { text: '匿名访问', tone: 'warn' },
          { text: '允许匿名读取', tone: 'warn' },
          { text: `公开资源：${(draft.options.ids || []).join('、') || '未指定'}（取消勾选可关闭匿名）` },
        ],
      })
    }
    if (draft.active) {
      rows.push({
        id: 'active',
        cells: [
          { text: '发布状态', tone: 'ok' },
          { text: '保存后立即发布', tone: 'ok' },
          { text: '取消勾选则保存为停用草稿' },
        ],
      })
    }
    return { columns: ['配置项', '配置值', '说明'], rows, itemUnit: '项配置' }
  }

  if (scene === 'mcp_instance') {
    const rows: PreviewRow[] = []
    rows.push({
      id: 'base',
      locked: true,
      cells: [
        { text: '实例配置', tone: 'blue' },
        { text: `/mcp/${draft.slug}`, tone: 'code' },
        { text: `限流 ${draft.rpm} 次/分 · ${(draft.methods || []).map((m: string) => METHOD_NAMES[m] || m).join(' / ')} · ${draft.enabled ? '启用' : '停用'}` },
      ],
    })
    const grants = draft.grants || {}
    for (const [cid, tools] of Object.entries(grants)) {
      for (const t of (tools as string[])) {
        const isWrite = WRITE_TOOLS.has(t)
        rows.push({
          id: `grant:${cid}:${t}`,
          cells: [
            { text: `应用 #${cid}`, tone: 'blue' },
            { text: t, tone: 'code' },
            { text: isWrite ? '写入 / 执行权限（请核实可信度）' : '只读查询权限', tone: isWrite ? 'warn' : 'ok' },
          ],
        })
      }
    }
    return { columns: ['对象', '实例 / 工具', '权限与说明'], rows, itemUnit: '项授权' }
  }

  if (scene === 'business_table') {
    const rows: PreviewRow[] = [{
      id: 'table_name',
      locked: true,
      cells: [
        { text: '数据表名', tone: 'blue' },
        { text: draft.name, tone: 'code' },
        { text: '将自动生成对应 REST API' },
      ],
    }]
    ;(draft.cols || []).forEach((col: any, idx: number) => {
      rows.push({
        id: `col:${idx}`,
        cells: [
          { text: `字段 #${idx + 1}`, tone: 'muted' },
          { text: col.name, tone: 'code' },
          { text: COL_TYPES[col.type] || col.type, tone: 'ok' },
        ],
      })
    })
    return { columns: ['项目', '标识符', '类型 / 说明'], rows, itemUnit: '项字段' }
  }

  if (scene === 'business_bucket') {
    const rows: PreviewRow[] = [
      {
        id: 'primary',
        locked: true,
        cells: [
          { text: '主存储与启用', tone: 'blue' },
          { text: STORE_NAMES[draft.primary] || draft.primary, tone: 'ok' },
          { text: draft.enabled ? '启用文件 API' : '暂不启用文件 API' },
        ],
      },
      {
        id: 'mode',
        cells: [
          { text: '离线容灾策略', tone: 'muted' },
          { text: BUCKET_MODES[draft.mode] || draft.mode },
          { text: draft.mode === 'fallback' ? `备用存储：${STORE_NAMES[draft.fallback] || draft.fallback}` : `副本：${draft.replica ? (STORE_NAMES[draft.replica] || draft.replica) : '不复制'}` },
        ],
      },
      {
        id: 'quota',
        cells: [
          { text: '容量与暂存', tone: 'muted' },
          { text: `配额 ${draft.quota} MiB · 暂存 ${draft.stage} MiB`, tone: 'code' },
          { text: `缓存 ${draft.cache ?? 0} 分钟` },
        ],
      },
      {
        id: 'days',
        cells: [
          { text: '文件保留期', tone: draft.days > 0 ? 'warn' : 'ok' },
          { text: draft.days > 0 ? `${draft.days} 天后自动清理` : '长期保留', tone: draft.days > 0 ? 'warn' : 'ok' },
          { text: '仅对新上传文件生效' },
        ],
      },
    ]
    return { columns: ['策略项', '配置值', '说明'], rows, itemUnit: '项策略' }
  }

  if (scene === 'execution_job') {
    const rows: PreviewRow[] = []
    ;(draft.nodes || []).forEach((n: string) => {
      rows.push({
        id: `node:${n}`,
        cells: [
          { text: '执行节点', tone: 'blue' },
          { text: n, tone: 'code' },
          { text: '勾选后纳入本次巡检批次' },
        ],
      })
    })
    rows.push({
      id: 'action',
      locked: true,
      cells: [
        { text: '检查动作', tone: 'ok' },
        { text: EX_ACTIONS[draft.action] || draft.action, tone: 'ok' },
        { text: `动作标识：${draft.action}` },
      ],
    })
    rows.push({
      id: 'timing',
      cells: [
        { text: '采样与超时', tone: 'muted' },
        { text: `${draft.samples} 次采样 · 间隔 ${draft.gap} 秒 · 超时 ${draft.timeout} 秒`, tone: 'code' },
        { text: `并发 ${draft.parallel} 节点 · 最多重试 ${draft.retries} 次` },
      ],
    })
    return { columns: ['配置项', '参数值', '说明'], rows, itemUnit: '项参数' }
  }

  if (scene === 'deploy_env') {
    const rows: PreviewRow[] = (draft.entries || []).map((e: any, idx: number) => ({
      id: `env:${idx}`,
      cells: [
        { text: e.key, tone: 'code' },
        { text: e.value, tone: 'ok' },
        { text: e.comment || '环境变量' },
      ],
    }))
    return { columns: ['环境变量', '配置值', '用途说明'], rows, itemUnit: '项变量' }
  }

  return null
}

export function buildSelectedDraft(scene: string, draft: any, checkedIds: Set<string>): any {
  const clone = JSON.parse(JSON.stringify(draft))

  if (scene === 'device_schedule') {
    if (clone.mode === 'scheduled' && Array.isArray(clone.windows)) {
      clone.windows = clone.windows.filter((_: any, idx: number) => checkedIds.has(`win:${idx}`))
    }
    if (!checkedIds.has('grace')) {
      delete clone.grace_before
      delete clone.grace_after
    }
    if (!checkedIds.has('action')) {
      delete clone.window_action
      delete clone.probe_interval
    }
    if (!checkedIds.has('clear_active')) clone.clear_active_on_window = false
    if (clone.suppress) {
      for (const k of Object.keys(clone.suppress)) {
        if (!checkedIds.has(`sup:${k}`)) delete clone.suppress[k]
      }
    }
    return clone
  }

  if (scene === 'device_limits') {
    const out: Record<string, any> = {}
    for (const [k, v] of Object.entries(clone)) {
      if (checkedIds.has(`lim:${k}`)) out[k] = v
    }
    return out
  }

  if (scene === 'workflow') {
    if (clone.config && Array.isArray(clone.config.steps)) {
      const positions = new Map<number, number>()
      const kept = clone.config.steps.filter((_: any, idx: number) => {
        if (!checkedIds.has(`step:${idx}`)) return false
        positions.set(idx + 1, positions.size + 1)
        return true
      })
      kept.forEach((st: any, idx: number) => {
        if (st.kind === 'condition' && st.otherwise > 0) {
          const target = positions.get(st.otherwise)
          if (!target || target <= idx + 1) throw Error('请勾选条件分支指向的后续步骤')
          st.otherwise = target
        }
      })
      clone.config.steps = kept
      const caps = new Set(kept.map((s: any) => s.kind === 'check' ? `check:${s.node}:${s.action}` : s.kind === 'http' ? `http:${s.target}` : s.kind))
      if (clone.config.grants && typeof clone.config.grants === 'object') {
        for (const actor of Object.keys(clone.config.grants)) {
          clone.config.grants[actor] = (clone.config.grants[actor] || []).filter((c: string) => caps.has(c))
        }
      }
    }
    return clone
  }

  if (scene === 'api_route') {
    const keptFields = (clone.fields || []).filter((f: string) => checkedIds.has(`field:${f}`))
    clone.fields = keptFields
    if (clone.options?.aliases) {
      const nextAliases: Record<string, string> = {}
      for (const f of keptFields) {
        if (clone.options.aliases[f]) nextAliases[f] = clone.options.aliases[f]
      }
      clone.options.aliases = nextAliases
    }
    if (!checkedIds.has('clients')) clone.clients = []
    if (!checkedIds.has('anonymous') && clone.options) clone.options.anonymous = false
    if (!checkedIds.has('active')) clone.active = false
    return clone
  }

  if (scene === 'mcp_instance') {
    const nextGrants: Record<string, string[]> = {}
    for (const [cid, tools] of Object.entries(clone.grants || {})) {
      const kept = (tools as string[]).filter(t => checkedIds.has(`grant:${cid}:${t}`))
      if (kept.length) nextGrants[cid] = kept
    }
    clone.grants = nextGrants
    return clone
  }

  if (scene === 'business_table') {
    clone.cols = (clone.cols || []).filter((_: any, idx: number) => checkedIds.has(`col:${idx}`))
    return clone
  }

  if (scene === 'business_bucket') {
    if (!checkedIds.has('mode')) {
      delete clone.mode
      delete clone.replica
      delete clone.fallback
    }
    if (!checkedIds.has('quota')) {
      delete clone.quota
      delete clone.stage
      delete clone.cache
    }
    if (!checkedIds.has('days')) clone.days = 0
    return clone
  }

  if (scene === 'execution_job') {
    clone.nodes = (clone.nodes || []).filter((n: string) => checkedIds.has(`node:${n}`))
    if (!checkedIds.has('timing')) {
      delete clone.samples
      delete clone.gap
      delete clone.timeout
      delete clone.parallel
      delete clone.retries
    }
    return clone
  }

  if (scene === 'deploy_env') {
    const entries = (clone.entries || []).filter((_: any, idx: number) => checkedIds.has(`env:${idx}`))
    const lines: string[] = []
    for (const e of entries) {
      if (e.comment) lines.push('# ' + e.comment)
      lines.push(`${e.key}=${e.value}`)
    }
    return { entries, text: lines.join('\n') }
  }

  return clone
}
