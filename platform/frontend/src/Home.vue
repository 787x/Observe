<script setup>
import {safeUrl} from './request'
import {ref,computed,onMounted,onUnmounted,watch} from 'vue'
import {Search,RefreshCw,SlidersHorizontal,Plus,CheckCircle2,AlertTriangle,ShieldCheck,Server,Cpu,Database,Bell,GitBranch,Boxes,Compass,Clock,Trash2} from 'lucide-vue-next'
import HomeShortcuts from './HomeShortcuts.vue'
import {hostState as deviceState} from './hostState.js'

const props=defineProps(['a','api','up','prefs'])
const home=ref(null)
const selectedProject=ref(props.prefs?.default_project||0)
const loading=ref(false)
const msg=ref('')
const editing=ref(false)
const dragIdx=ref(-1)
const query=ref('')
const searchOpen=ref(false)
const searchInput=ref(null)
const searchIndex=ref(0)

const MODULE_META={
 banner:{name:'全局健康与 KPI',desc:'综合状态横幅与核心指标卡'},
 todo:{name:'异常与待办中心',desc:'告警、审批、失败任务与证书提醒'},
 infra:{name:'基础设施实时健康',desc:'设备状态、跨地区链路、存储与无线摘要'},
 platform:{name:'平台服务运行态',desc:'接口、数据存储、事件、执行、工作流与 MCP'},
 shortcuts:{name:'智能快捷方式',desc:'支持多链接按优先级自动探测跳转'},
 nav:{name:'全平台功能导航',desc:'按场景分组的 17 个功能页面入口'},
 activity:{name:'最近动态与审计',desc:'近期管理员操作与监控事件'}
}

const PRESETS={
 standard:{
  id:'standard',name:'标准总览',builtin:true,dense:false,
  blocks:[
   {id:'banner',show:true,wide:true},
   {id:'todo',show:true,wide:true},
   {id:'infra',show:true,wide:false},
   {id:'platform',show:true,wide:false},
   {id:'shortcuts',show:true,wide:true},
   {id:'nav',show:true,wide:true},
   {id:'activity',show:false,wide:true}
  ]
 },
 compact:{
  id:'compact',name:'紧凑总控台',builtin:true,dense:true,
  blocks:[
   {id:'banner',show:true,wide:true},
   {id:'todo',show:true,wide:true},
   {id:'infra',show:true,wide:false},
   {id:'platform',show:true,wide:false},
   {id:'shortcuts',show:true,wide:true},
   {id:'activity',show:true,wide:true},
   {id:'nav',show:false,wide:true}
  ]
 }
}

const viewState=ref({active:'standard',default:'standard',custom:[]})
const allViews=computed(()=>[PRESETS.standard,PRESETS.compact,...viewState.value.custom])
const currentView=computed(()=>allViews.value.find(v=>v.id===viewState.value.active)||PRESETS.standard)
const activeBlocks=computed(()=>currentView.value.blocks.filter(b=>b.show))
const isCustom=computed(()=>!currentView.value.builtin)

const NAV_GROUPS=[
 {title:'监控运维',items:[
  {hash:'#overview',name:'运行总览',desc:'设备实时性能、进程、容器与 SSH 管理'},
  {hash:'#storage',name:'存储健康',desc:'SMART 自检、ZFS Scrub、RAID 与挂载卷'},
  {hash:'#wifi',name:'无线终端',desc:'两地路由器 Wi-Fi 客户端与信号管理'},
  {hash:'#links',name:'链路质量',desc:'跨地区延迟、丢包率与历史探测'},
  {hash:'#traffic',name:'月度流量',desc:'各设备每日上传下载与月度累计'},
  {hash:'#events',name:'告警日报',desc:'监控告警历史与每日邮件汇总'},
  {hash:'#ddns',name:'域名证书',desc:'动态域名解析、Web 检测与证书状态'},
  {hash:'#dashboard',name:'自定义看板',desc:'可交互监控卡片与历史图表'}
 ]},
 {title:'数据与接口',items:[
  {hash:'#projects',name:'项目与应用',desc:'多项目隔离、应用密钥签发与共享'},
  {hash:'#api',name:'接口中心',desc:'自定义只读接口、字段映射、限流与 OAuth/HMAC'},
  {hash:'#business',name:'数据与文件',desc:'可视化数据表 CRUD 与 ECS/NAS 混合对象存储'},
  {hash:'#notifications',name:'事件与通知',desc:'GitHub Webhook 验签去重、邮件队列与两地心跳'}
 ]},
 {title:'自动化与 AI',items:[
  {hash:'#execution',name:'执行中心',desc:'5 节点 SSH / Agent 分布式只读任务派发'},
  {hash:'#workflows',name:'工作流',desc:'可视化编排、审批门禁、数值沙箱与自动回滚'},
  {hash:'#mcp',name:'MCP 工具',desc:'统一网关与独立实例、细粒度工具权限与审计'}
 ]},
 {title:'安全与系统',items:[
  {hash:'#security',name:'登录与审计',desc:'公私网认证策略、TOTP、会话与可信设备'},
  {hash:'#settings',name:'系统设置',desc:'SMTP 邮箱、全局告警阈值与数据保留期'}
 ]}
]

const fmt=t=>t?new Date(t*1000).toLocaleString('zh-CN',{hour12:false}):'—'
const num=(n,u='')=>n==null?'—':Number(Number(n).toFixed(1))+u
function bytes(n){
 if(n==null)return '—'
 let i=0;while(n>=1024&&i<4){i++;n/=1024}
 return num(n,[' B',' KiB',' MiB',' GiB',' TiB'][i])
}
const hosts=computed(()=>Object.entries(props.a?.data||{}))
const isScheduledOff=d=>Boolean(d?.scheduled_off||d?.power_state==='scheduled_off'||d?.power_state==='on_demand_off')
const hostState=d=>deviceState(d,props.up)
const onlineCount=computed(()=>hosts.value.filter(([,d])=>props.up(d)).length)
const enabledHosts=computed(()=>hosts.value.filter(([,d])=>d.enabled))
const scheduledOffCount=computed(()=>hosts.value.filter(([,d])=>d.enabled&&!props.up(d)&&isScheduledOff(d)).length)
const expectedOnlineCount=computed(()=>Math.max(0,enabledHosts.value.length-scheduledOffCount.value))
const links=computed(()=>Object.entries(props.a?.links||{}))
const wifiCount=computed(()=>hosts.value.reduce((sum,[,d])=>sum+(props.up(d)&&d.wifi?d.wifi.length:0),0))
const maxDisk=computed(()=>Math.max(0,...hosts.value.map(([,d])=>Number(d.used)||0)))

const ecsMonthTx=computed(()=>{
 const month=new Date(Date.now()+28800000).toISOString().slice(0,7)
 let tx=0
 for(const row of props.a?.traffic||[]){
  if(row[1]==='ecs'&&row[0].startsWith(month))tx+=row[3]
 }
 return tx
})
const ecsLimitBytes=computed(()=>(props.a?.limits?.ecs_tx_gb||16)*1000*1000*1000)

function barGrade(x){
 if(!x?.[1])return 0
 const l=props.a.limits
 const loss=100*(1-x[2]/x[1])
 return !x[2]||loss>=l.loss||x[3]>=l.latency?3:loss>0||x[3]>=.7*l.latency?2:1
}
const linkBars=l=>(l.history?.[1]||l.points||[]).slice(-36)

const todos=computed(()=>{
 const items=[]
 const now=Date.now()/1000
 for(const [k,d] of hosts.value){
  const silentTodo=d.schedule_active&&d.suppress?.home_todo!==false
  if(d.enabled&&!props.up(d)&&!silentTodo)items.push({level:'red',title:`设备离线：${d.name}`,detail:`上次采样 ${fmt(d.t)}`,hash:'#overview'})
  else if(d.active?.length)items.push({level:'amber',title:`监控告警：${d.name}`,detail:`${d.active.length} 项活动告警`,hash:'#events'})
 }
 const h=home.value
 if(h){
  for(const ap of h.workflows.pending_approvals||[]){
   items.push({level:'amber',title:`待审批工作流：${ap.name}`,detail:`运行 #${ap.id} · ${fmt(ap.created)}`,hash:'#workflows'})
  }
  if(h.execution.paused)items.push({level:'amber',title:'执行中心已全局暂停',detail:'任务与工作流暂不派发',hash:'#execution'})
  if(h.execution.unknown)items.push({level:'red',title:`${h.execution.unknown} 条未知状态任务`,detail:'需人工核实执行结果',hash:'#execution'})
  if(h.execution.failed_24h)items.push({level:'amber',title:`近 24h 有 ${h.execution.failed_24h} 条失败任务`,detail:'点击查看执行日志',hash:'#execution'})
  if(h.storage.damaged)items.push({level:'red',title:`${h.storage.damaged} 个文件副本损坏`,detail:'需检查存储副本与校验',hash:'#business'})
  if(h.storage.staged)items.push({level:'amber',title:`${h.storage.staged} 个文件暂存待补传`,detail:'等待目标存储恢复后自动同步',hash:'#business'})
  if(h.events.failed_events||h.events.failed_mail)items.push({level:'amber',title:'事件或通知邮件存在失败重试',detail:`事件 ${h.events.failed_events} · 邮件 ${h.events.failed_mail}`,hash:'#notifications'})
  for(const p of h.events.pulses||[]){
   const dev=props.a?.data?.[p.site]
   const silentHb=dev&&dev.schedule_active&&dev.suppress?.heartbeat!==false
   if(now-p.received>900&&!silentHb)items.push({level:'amber',title:`心跳超时：${p.site}`,detail:`上次收到 ${fmt(p.received)}`,hash:'#notifications'})
  }
  if(h.cert&&h.cert.days_left<3)items.push({level:h.cert.days_left<1?'red':'amber',title:'HTTPS 证书临近到期',detail:`剩余 ${h.cert.days_left} 天`,hash:'#ddns'})
  for(const bad of h.ai?.unhealthy||[]){
   items.push({
    level:bad.is_active?'red':'amber',
    title:`AI 模型不可用：${bad.name}`,
    detail:`${bad.model||'未指定模型'} · ${bad.error}${bad.last_checked?' · '+fmt(bad.last_checked):''}`,
    hash:'#prefs'
   })
  }
 }
 return items
})

const overallHealth=computed(()=>{
 if(todos.value.some(x=>x.level==='red'))return {cls:'warn',label:'存在异常需处理'}
 if(todos.value.length)return {cls:'amber',label:`有 ${todos.value.length} 项待关注`}
 return {cls:'ok',label:'全平台运行正常'}
})

const searchPool=computed(()=>{
 const pool=[]
 for(const g of NAV_GROUPS){
  for(const it of g.items)pool.push({type:'页面',title:it.name,sub:it.desc,hash:it.hash})
 }
 for(const [k,d] of hosts.value){
  pool.push({type:'设备',title:d.name,sub:`${d.group} · ${d.ip} · ${hostState(d).text.replace(/^●\s*/,'')}`,hash:'#overview'})
  for(const w of d.wifi||[]){
   const nm=props.a?.aliases?.[w[1]?.toLowerCase()]||w[6]||w[1]
   pool.push({type:'无线终端',title:nm,sub:`${d.name} · ${w[7]} · ${w[5]}`,hash:'#wifi'})
  }
 }
 for(const p of props.a?.projects||[])pool.push({type:'项目',title:`${p.name} (#${p.id})`,sub:'切换到项目与应用',hash:'#projects'})
 for(const c of props.a?.clients||[])pool.push({type:'应用',title:c.name,sub:`项目 #${c.p} · ${c.active?'密钥生效':'无密钥'}`,hash:'#projects'})
 const sc=home.value?.shortcuts||[]
 for(const s of sc)pool.push({type:'快捷方式',title:s.name,sub:s.links?.[0]?.url||'',url:s.links?.[0]?.url})
 const idx=home.value?.search_index
 if(idx){
  for(const r of idx.routes||[])pool.push({type:'接口',title:r.slug,sub:`项目 #${r.p} · ${r.active?'已发布':'已停用'}`,hash:'#api'})
  for(const t of idx.tables||[])pool.push({type:'数据表',title:t.name,sub:`项目 #${t.p}`,hash:'#business'})
  for(const w of idx.workflows||[])pool.push({type:'工作流',title:w.name,sub:`项目 #${w.p} · ${w.enabled?'已启用':'已停用'}`,hash:'#workflows'})
  for(const m of idx.mcp||[])pool.push({type:'MCP 实例',title:m.slug,sub:`项目 #${m.p} · ${m.enabled?'已启用':'已停用'}`,hash:'#mcp'})
 }
 return pool
})

const searchResults=computed(()=>{
 const q=query.value.trim().toLowerCase()
 if(!q)return searchPool.value.slice(0,8)
 return searchPool.value.filter(x=>(x.title+' '+x.sub+' '+x.type).toLowerCase().includes(q)).slice(0,10)
})

function jump(item){
 searchOpen.value=false;query.value=''
 if(item.hash)location.hash=item.hash
 else if(safeUrl(item.url))window.open(item.url,'_blank','noopener,noreferrer')
}

let viewsLoaded=false,loadId=0,blurTimer,messageTimer
function blurSearch(){
 clearTimeout(blurTimer)
 blurTimer=setTimeout(()=>searchOpen.value=false,160)
}
function focusSearch(){
 clearTimeout(blurTimer)
 searchOpen.value=true
 searchIndex.value=0
}
async function load(){
 const seq=++loadId
 loading.value=true
 try{
  const data=await props.api('home?p='+selectedProject.value)
  if(seq!==loadId)return
  home.value=data
  if(!viewsLoaded&&data.views){
   viewsLoaded=true
   viewState.value={
    active:data.views.default||data.views.active||'standard',
    default:data.views.default||'standard',
    custom:data.views.custom||[]
   }
  }
  msg.value=''
 }catch(e){
  if(seq===loadId)msg.value=e.message
 }finally{
  if(seq===loadId)loading.value=false
 }
}

const draft=ref(null),saving=ref(false)
function toggleEdit(){
 if(saving.value)return
 draft.value=editing.value?null:JSON.parse(JSON.stringify(currentView.value))
 editing.value=!editing.value
}
async function saveDraft(){
 const next=JSON.parse(JSON.stringify(viewState.value))
 next.custom=next.custom.map(v=>v.id===draft.value.id?draft.value:v)
 if(await saveViews(next))editing.value=false
}
async function saveViews(nextState){
 if(saving.value)return false
 saving.value=true
 try{
  const res=await props.api('home',{op:'save_views',value:nextState})
  viewsLoaded=true
  viewState.value=res.views
  msg.value='视图已保存'
  clearTimeout(messageTimer)
  messageTimer=setTimeout(()=>{if(msg.value==='视图已保存')msg.value=''},2500)
  return true
 }catch(e){
  msg.value=e.message
  return false
 }finally{saving.value=false}
}

function selectView(id){
 if(saving.value)return
 viewState.value.active=id
 editing.value=false
}

async function setDefaultView(){
 const next=JSON.parse(JSON.stringify(viewState.value))
 next.default=currentView.value.id
 await saveViews(next)
}

async function createCustomView(baseId='standard'){
 if(viewState.value.custom.length>=8){msg.value='最多支持 8 套自定义视图';return}
 const name=prompt('输入新自定义首页名称（1–32 字）：','我的视图 '+(viewState.value.custom.length+1))
 if(!name||!name.trim())return
 const base=allViews.value.find(v=>v.id===baseId)||PRESETS.standard
 const id='v'+Date.now().toString(36)
 const next=JSON.parse(JSON.stringify(viewState.value))
 next.custom.push({id,name:name.trim().slice(0,32),dense:!!base.dense,blocks:JSON.parse(JSON.stringify(base.blocks))})
 next.active=id
 if(await saveViews(next)){
  editing.value=false
  toggleEdit()
 }
}

function moveBlock(i,j){
 if(!isCustom.value)return
 const arr=draft.value.blocks
 if(i>=0&&j>=0&&j<arr.length)arr.splice(j,0,arr.splice(i,1)[0])
 dragIdx.value=-1
}

async function deleteCustomView(){
 if(!isCustom.value||!confirm(`删除自定义视图「${currentView.value.name}」？`))return
 const next=JSON.parse(JSON.stringify(viewState.value))
 next.custom=next.custom.filter(v=>v.id!==currentView.value.id)
 if(next.default===currentView.value.id)next.default='standard'
 next.active='standard'
 if(await saveViews(next))editing.value=false
}

function onKey(e){
 if(props.prefs&&props.prefs.hotkey_search===false)return
 if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'||(e.key==='/'&&!['INPUT','TEXTAREA','SELECT'].includes(document.activeElement?.tagName))){
  e.preventDefault();searchOpen.value=true;searchInput.value?.focus()
 }else if(e.key==='Escape'){
  searchOpen.value=false
 }
}

let timer
function resetTimer(){
 clearInterval(timer)
 const sec=props.prefs?.refresh_sec??30
 if(sec>0)timer=setInterval(()=>{if(!document.hidden&&!editing.value)load()},sec*1000)
}
onMounted(()=>{
 load()
 window.addEventListener('keydown',onKey)
 resetTimer()
})
onUnmounted(()=>{
 ++loadId
 clearTimeout(blurTimer)
 clearTimeout(messageTimer)
 window.removeEventListener('keydown',onKey)
 clearInterval(timer)
})
watch(()=>props.prefs?.refresh_sec,resetTimer)
watch(()=>props.prefs?.default_project,v=>{if(typeof v==='number'&&v!==selectedProject.value)selectedProject.value=v})
watch(selectedProject,()=>load())
</script>

<template>
<div class="home-shell" :class="{dense:currentView.dense}">
 <div class="home-toolbar">
  <div class="view-tabs" :inert="saving">
   <button v-for="v in allViews" :key="v.id" class="tab-pill" :class="{primary:viewState.active===v.id}" @click="selectView(v.id)">
    {{v.name}}<span v-if="viewState.default===v.id" class="dot" title="默认视图">★</span>
   </button>
   <button class="sm" @click="createCustomView(currentView.id)"><Plus :size="13"/> 新建视图</button>
   <button v-if="isCustom" class="sm" :class="{primary:editing}" @click="toggleEdit()"><SlidersHorizontal :size="13"/> {{editing?'取消编辑':'编辑布局'}}</button>
   <button v-if="viewState.default!==currentView.id" class="sm" @click="setDefaultView">设为默认</button>
  </div>

  <div class="tool-right">
   <select aria-label="项目筛选" v-model.number="selectedProject">
    <option :value="0">全部项目</option>
    <option v-for="p in a.projects" :key="p.id" :value="p.id">{{p.name}} · #{{p.id}}</option>
   </select>
   <div class="search-box">
    <Search :size="14" class="s-ico"/>
    <input ref="searchInput" v-model="query" placeholder="快速跳转（/ 或 Ctrl+K）" @focus="focusSearch()" @keydown.down.prevent="searchIndex=Math.min(searchResults.length-1,searchIndex+1)" @keydown.up.prevent="searchIndex=Math.max(0,searchIndex-1)" @keydown.enter.prevent="searchResults[searchIndex]&&jump(searchResults[searchIndex])" @blur="blurSearch()">
    <div v-if="searchOpen" class="search-drop">
     <div v-if="!searchResults.length" class="search-empty">未找到匹配项</div>
     <div v-for="(item,i) in searchResults" :key="i" class="search-item" :class="{sel:i===searchIndex}" @mousedown.prevent="jump(item)">
      <span class="s-type">{{item.type}}</span>
      <b>{{item.title}}</b>
      <small>{{item.sub}}</small>
     </div>
    </div>
   </div>
   <button class="sm" :disabled="loading" @click="load()"><RefreshCw :size="13"/></button>
  </div>
 </div>

 <p v-if="msg" role="status" class="home-msg">{{msg}}</p>

 <article v-if="editing&&isCustom&&draft" :inert="saving" class="view-editor">
  <section>
   <label>视图名称<input maxlength="32" v-model="draft.name"></label>
   <label><input type="checkbox" v-model="draft.dense"> 紧凑高密度模式</label>
   <div>
    <button class="primary" @click="saveDraft()">保存视图</button>
    <button @click="deleteCustomView"><Trash2 :size="13"/> 删除视图</button>
   </div>
  </section>
  <div class="block-list">
   <div v-for="(b,i) in draft.blocks" :key="b.id" class="block-chip" draggable="true" @dragstart="dragIdx=i" @dragover.prevent @drop.prevent="moveBlock(dragIdx,i)">
    <label><input type="checkbox" v-model="b.show"> {{MODULE_META[b.id].name}}</label>
    <div>
     <button class="sm" @click="b.wide=!b.wide">{{b.wide?'整行':'半宽'}}</button>
     <button class="sm" :disabled="i===0" @click="moveBlock(i,i-1)">↑</button>
     <button class="sm" :disabled="i===draft.blocks.length-1" @click="moveBlock(i,i+1)">↓</button>
    </div>
   </div>
  </div>
 </article>

 <div class="home-grid">
  <template v-for="b in activeBlocks" :key="b.id">
   <!-- 1. Banner & KPI -->
   <article v-if="b.id==='banner'" :class="{wide:b.wide}" class="mod-banner">
    <div class="health-bar" :class="overallHealth.cls">
     <div class="hb-left">
      <CheckCircle2 v-if="overallHealth.cls==='ok'" :size="18"/>
      <AlertTriangle v-else :size="18"/>
      <b>{{overallHealth.label}}</b>
      <small>{{selectedProject?'当前筛选：'+(a.projects.find(p=>p.id===selectedProject)?.name||''):'全平台聚合视图'}} · {{a.security.zone==='public'?'公网 HTTPS':'私网通道'}}</small>
     </div>
     <small>{{(prefs?.refresh_sec??30)>0?`每 ${prefs?.refresh_sec??30} 秒自动刷新`:'已关闭自动刷新'}}</small>
    </div>
    <div class="kpi-grid">
     <a href="#overview" class="kpi">
      <small>在线设备</small>
      <strong :class="onlineCount>=expectedOnlineCount?'good':'red'">{{onlineCount}} / {{expectedOnlineCount}}</strong>
      <small>{{scheduledOffCount?`计划离线 ${scheduledOffCount} 台 · `:''}}Wi-Fi 终端 {{wifiCount}} 台</small>
     </a>
     <a href="#execution" class="kpi">
      <small>执行节点</small>
      <strong :class="home&&home.execution.nodes_healthy===home.execution.nodes_enabled?'good':'amber'">{{home?`${home.execution.nodes_healthy} / ${home.execution.nodes_enabled}`:'—'}}</strong>
      <small>{{home?.execution.paused?'已暂停派发':'运行中 '+(home?.execution.running??0)+' 项'}}</small>
     </a>
     <a href="#workflows" class="kpi">
      <small>待办与异常</small>
      <strong :class="todos.length?'amber':'good'">{{todos.length}}</strong>
      <small>待审批 {{home?.workflows.pending_approvals?.length??0}} · 告警 {{hosts.reduce((s,[,d])=>s+(d.active?.length||0),0)}}</small>
     </a>
     <a href="#traffic" class="kpi">
      <small>ECS 本月发量</small>
      <strong>{{bytes(ecsMonthTx)}}</strong>
      <progress :max="ecsLimitBytes" :value="Math.min(ecsMonthTx,ecsLimitBytes)"></progress>
     </a>
     <a href="#api" class="kpi">
      <small>接口 & MCP (24h)</small>
      <strong>{{home?home.api.calls_24h+home.mcp.calls_24h:'—'}}</strong>
      <small>异常 {{home?home.api.errors_24h+home.mcp.errors_24h:0}} · 实例 {{home?.mcp.enabled??0}}</small>
     </a>
     <a href="#ddns" class="kpi">
      <small>HTTPS 证书</small>
      <strong :class="home?.cert?(home.cert.days_left<3?'amber':'good'):''">{{home?.cert?home.cert.days_left+' 天':'未知'}}</strong>
      <small>{{home?.cert?'到期 '+fmt(home.cert.not_after).slice(0,10):'未读取到证书信息'}}</small>
     </a>
    </div>
   </article>

   <!-- 2. Todo & Alerts -->
   <article v-else-if="b.id==='todo'" :class="{wide:b.wide}" class="mod-todo">
    <div v-if="!todos.length" class="todo-ok">
     <ShieldCheck :size="16" class="good"/>
     <span>当前无待处理告警、审批、失败任务或同步异常。</span>
    </div>
    <template v-else>
     <div class="mod-head"><b>异常与待办中心（{{todos.length}}）</b><small>点击条目直达处理</small></div>
     <div class="todo-list">
      <a v-for="(t,i) in todos" :key="i" :href="t.hash" class="todo-item" :class="t.level">
       <span><b>{{t.title}}</b> · <small>{{t.detail}}</small></span>
       <small class="blue">去处理 →</small>
      </a>
     </div>
    </template>
   </article>

   <!-- 3. Infrastructure Health -->
   <article v-else-if="b.id==='infra'" :class="{wide:b.wide}" class="mod-infra">
    <div class="mod-head">
     <b><Server :size="15"/> 基础设施实时健康</b>
     <a href="#overview">运行总览 →</a>
    </div>
    <div class="mini-hosts">
     <a v-for="[k,d] in hosts" :key="k" href="#overview" class="host-row">
      <div class="h-top">
       <b>{{d.name}}</b>
       <span :class="hostState(d).cls">{{hostState(d).text}}</span>
      </div>
      <div class="h-nums">
       <span>CPU {{num(d.busy,'%')}}</span>
       <span>内存 {{num(d.ram,'%')}}</span>
       <span>盘 {{num(d.used,'%')}}</span>
       <span v-if="d.hot!=null">{{num(d.hot,'°C')}}</span>
      </div>
      <small>↓ {{bytes(d.rx)}}/s · ↑ {{bytes(d.tx)}}/s</small>
     </a>
    </div>
    <div class="sub-head"><span>跨地区链路质量</span><a href="#links">详情 →</a></div>
    <div v-for="[k,l] in links" :key="k" class="link-strip">
     <div class="h-top"><small><b>{{l.name}}</b></small><small>{{num(l.avg,' ms')}} · 丢包 {{l.loss??'—'}}%</small></div>
     <div class="bars"><i v-for="(pt,pi) in linkBars(l)" :key="pi" :class="'g'+barGrade(pt)"></i></div>
    </div>
    <div class="infra-foot">
     <a href="#storage">存储最高占用 {{num(maxDisk,'%')}} →</a>
     <a href="#wifi">无线终端 {{wifiCount}} 台 →</a>
    </div>
   </article>

   <!-- 4. Platform Services -->
   <article v-else-if="b.id==='platform'" :class="{wide:b.wide}" class="mod-plat">
    <div class="mod-head">
     <b><Cpu :size="15"/> 平台服务运行态</b>
     <small>{{selectedProject?'项目 #'+selectedProject:'全部项目'}}</small>
    </div>
    <div v-if="home" class="plat-grid">
     <a href="#api" class="plat-tile">
      <div class="h-top"><b>接口中心</b><small class="good">{{home.api.active}} / {{home.api.total}} 已发布</small></div>
      <small>24h 调用 {{home.api.calls_24h}} 次 · 异常 {{home.api.errors_24h}}</small>
     </a>
     <a href="#business" class="plat-tile">
      <div class="h-top"><b><Database :size="13"/> 数据与文件</b><small>{{home.storage.tables}} 张表</small></div>
      <small>{{home.storage.objects}} 个文件 · 暂存 {{home.storage.staged}} · 损坏 {{home.storage.damaged}}</small>
     </a>
     <a href="#notifications" class="plat-tile">
      <div class="h-top"><b><Bell :size="13"/> 事件与心跳</b><small>{{home.events.subs}} 订阅</small></div>
      <small>心跳 {{home.events.pulses.length}} 处 · 失败事件 {{home.events.failed_events}} / 邮件 {{home.events.failed_mail}}</small>
     </a>
     <a href="#execution" class="plat-tile">
      <div class="h-top"><b>执行中心</b><small :class="home.execution.paused?'amber':'good'">{{home.execution.nodes_healthy}}/{{home.execution.nodes_enabled}} 节点</small></div>
      <small>运行中 {{home.execution.running}} · 24h 失败 {{home.execution.failed_24h}}</small>
     </a>
     <a href="#workflows" class="plat-tile">
      <div class="h-top"><b><GitBranch :size="13"/> 工作流与计算</b><small>{{home.workflows.enabled}}/{{home.workflows.total}} 启用</small></div>
      <small>待审批 {{home.workflows.pending_approvals.length}} · 计算服务 {{home.workflows.services_active}}</small>
     </a>
     <a href="#mcp" class="plat-tile">
      <div class="h-top"><b><Boxes :size="13"/> MCP 工具</b><small>{{home.mcp.enabled}}/{{home.mcp.total}} 实例</small></div>
      <small>24h 工具调用 {{home.mcp.calls_24h}} 次 · 异常 {{home.mcp.errors_24h}}</small>
     </a>
    </div>
    <div class="infra-foot" v-if="home">
     <a href="#projects">{{home.projects_count}} 个项目 · {{home.clients_count}} 个应用 →</a>
     <a href="#security">安全策略与审计 →</a>
    </div>
   </article>

   <!-- 5. Smart Shortcuts -->
   <article v-else-if="b.id==='shortcuts'" :class="{wide:b.wide}">
    <HomeShortcuts :items="home?.shortcuts" :dense="currentView.dense" :api="api" :prefs="prefs" @saved="v=>{if(home)home.shortcuts=v}"/>
   </article>

   <!-- 6. Full Navigation Matrix -->
   <article v-else-if="b.id==='nav'" :class="{wide:b.wide}">
    <div class="mod-head"><b><Compass :size="15"/> 全平台功能导航</b><small>保留全部 17 个功能页面</small></div>
    <div class="nav-matrix">
     <div v-for="g in NAV_GROUPS" :key="g.title" class="nav-col">
      <h3>{{g.title}}</h3>
      <a v-for="it in g.items" :key="it.hash" :href="it.hash" class="nav-card">
       <b>{{it.name}}</b>
       <small>{{it.desc}}</small>
      </a>
     </div>
    </div>
   </article>

   <!-- 7. Recent Activity & Audit -->
   <article v-else-if="b.id==='activity'" :class="{wide:b.wide}">
    <div class="mod-head"><b><Clock :size="15"/> 最近动态与审计</b><a href="#security">全部审计 →</a></div>
    <div class="act-cols">
     <div>
      <small><b>近期管理操作</b></small>
      <div v-for="(l,i) in (a.logs||[]).slice(0,6)" :key="i" class="act-row">
       <span>{{l.event}}</span><small>{{fmt(l.t)}}</small>
      </div>
     </div>
     <div>
      <small><b>近期监控事件</b></small>
      <p v-if="!(a.events||[]).length"><small>暂无监控事件</small></p>
      <div v-for="(e,i) in (a.events||[]).slice(0,6)" :key="i" class="act-row">
       <span>{{e[1].slice(0,55)}}</span><small>{{fmt(e[0])}}</small>
      </div>
     </div>
    </div>
   </article>
  </template>
 </div>
</div>
</template>

<style scoped>
.home-shell{display:flex;flex-direction:column;gap:12px}
.home-toolbar{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;background:var(--surface);border:1px solid var(--line);border-radius:14px;padding:10px 14px}
.view-tabs,.tool-right{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.tab-pill{padding:6px 12px;border-radius:20px;font-size:13px}
.tab-pill .dot{margin-left:4px;font-size:11px;opacity:.85}
.search-box{position:relative;display:flex;align-items:center}
.search-box input{padding-left:28px;width:210px}
.s-ico{position:absolute;left:9px;color:var(--muted-text);pointer-events:none}
.search-drop{position:absolute;top:calc(100% + 6px);right:0;width:min(90vw,360px);background:var(--surface);border:1px solid var(--line);border-radius:12px;box-shadow:0 10px 28px rgba(0,0,0,.18);z-index:40;padding:6px;max-height:360px;overflow:auto}
.search-item{display:flex;align-items:center;gap:8px;padding:8px 10px;border-radius:8px;cursor:pointer;flex-wrap:wrap}
.search-item:hover,.search-item.sel{background:var(--th-bg)}
.s-type{font-size:11px;padding:1px 6px;border-radius:6px;background:var(--ico-bg);color:var(--blue)}
.search-empty{padding:12px;text-align:center;color:var(--muted-text)}
.home-msg{margin:0;color:var(--blue)}
.view-editor{margin-top:0!important}
.block-list{display:grid;gap:8px;grid-template-columns:repeat(auto-fill,minmax(min(260px,100%),1fr));margin-top:10px}
.block-chip{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:8px 10px;border:1px solid var(--line);border-radius:10px;background:var(--th-bg);cursor:grab}
.home-grid{display:grid;gap:14px;grid-template-columns:repeat(2,minmax(0,1fr))}
.dense .home-grid{gap:10px}
.home-grid article{margin-top:0}
.dense .home-grid article{padding:13px 15px}
.wide{grid-column:1/-1}
.health-bar{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;padding:10px 14px;border-radius:10px;margin-bottom:12px}
.health-bar.ok{background:var(--tag-ok-bg);color:var(--green)}
.health-bar.amber{background:var(--tag-amber-bg);color:var(--yellow,#d97706)}
.health-bar.warn{background:var(--tag-warn-bg);color:var(--red)}
.hb-left{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.kpi-grid{display:grid;gap:10px;grid-template-columns:repeat(6,minmax(0,1fr))}
.kpi{display:flex;flex-direction:column;gap:4px;padding:12px;border:1px solid var(--line);border-radius:12px;background:var(--surface2);color:var(--text);transition:border-color .15s}
.dense .kpi{padding:8px 10px;gap:2px}
.kpi:hover{border-color:var(--blue)}
.kpi strong{font-size:20px;line-height:1.2;background:none;padding:0}
.dense .kpi strong{font-size:17px}
.mod-head{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:10px}
.mod-head b{display:inline-flex;align-items:center;gap:6px}
.todo-ok{display:flex;align-items:center;gap:8px;color:var(--muted-text);font-size:13px}
.todo-list{display:flex;flex-direction:column;gap:6px}
.todo-item{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:9px 12px;border-radius:10px;border:1px solid var(--line);background:var(--surface2);color:var(--text);flex-wrap:wrap}
.todo-item.red{border-left:4px solid var(--red)}
.todo-item.amber{border-left:4px solid var(--yellow,#d97706)}
.mini-hosts{display:grid;gap:8px;grid-template-columns:repeat(2,minmax(0,1fr))}
.host-row{display:flex;flex-direction:column;gap:4px;padding:10px 12px;border:1px solid var(--line);border-radius:10px;background:var(--surface2);color:var(--text)}
.dense .host-row{padding:7px 10px;gap:2px}
.host-row:hover,.plat-tile:hover,.nav-card:hover{border-color:var(--blue)}
.h-top{display:flex;align-items:center;justify-content:space-between;gap:6px}
.h-nums{display:flex;gap:8px;flex-wrap:wrap;font-size:12px;color:var(--muted-text)}
.sub-head{display:flex;align-items:center;justify-content:space-between;margin:12px 0 6px;font-size:12px;font-weight:600;color:var(--muted-text)}
.link-strip{margin-bottom:8px}
.bars{display:grid;grid-template-columns:repeat(36,1fr);gap:2px;height:14px;margin-top:3px}
.bars i{border-radius:2px;background:var(--track)}
.bars i.g1{background:var(--green)}
.bars i.g2{background:var(--yellow,#d97706)}
.bars i.g3{background:var(--red)}
.infra-foot{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-top:10px;padding-top:10px;border-top:1px solid var(--line);font-size:12px;flex-wrap:wrap}
.plat-grid{display:grid;gap:8px;grid-template-columns:repeat(2,minmax(0,1fr))}
.plat-tile{display:flex;flex-direction:column;gap:4px;padding:11px 12px;border:1px solid var(--line);border-radius:10px;background:var(--surface2);color:var(--text)}
.dense .plat-tile{padding:8px 10px;gap:2px}
.plat-tile b{display:inline-flex;align-items:center;gap:5px;font-size:13px}
.nav-matrix{display:grid;gap:12px;grid-template-columns:repeat(4,minmax(0,1fr))}
.nav-col{display:flex;flex-direction:column;gap:6px}
.nav-col h3{font-size:12px;color:var(--muted-text);margin-bottom:2px}
.nav-card{display:flex;flex-direction:column;gap:2px;padding:9px 11px;border:1px solid var(--line);border-radius:10px;background:var(--surface2);color:var(--text)}
.act-cols{display:grid;gap:14px;grid-template-columns:repeat(2,minmax(0,1fr))}
.act-row{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:6px 0;border-bottom:1px solid var(--line);font-size:12px}
.act-row:last-child{border-bottom:0}
.good{color:var(--green)}
.red{color:var(--red)}
.blue{color:var(--blue)}
.amber{color:var(--yellow,#d97706)}
.muted{color:var(--muted-text)}
@media(max-width:1150px){
 .kpi-grid{grid-template-columns:repeat(3,minmax(0,1fr))}
 .nav-matrix{grid-template-columns:repeat(2,minmax(0,1fr))}
}
@media(max-width:780px){
 .home-grid,.mini-hosts,.plat-grid,.act-cols,.nav-matrix{grid-template-columns:1fr}
 .kpi-grid{grid-template-columns:repeat(2,minmax(0,1fr))}
 .search-box,.search-box input{width:100%}
 .tool-right{width:100%}
}
</style>
