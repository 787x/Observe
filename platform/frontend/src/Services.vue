<script setup>
import {safeUrl} from './request'
const host=window.location.host
import {ref,computed,onMounted} from 'vue'
import {RefreshCw,Search,Plus,Play,Square,RotateCw,ExternalLink,Pin,FileText,Pencil,Trash2,Shield,ChevronDown} from 'lucide-vue-next'

const props=defineProps(['a','api'])

const items=ref([])
const pinnedIds=ref([])
const loading=ref(false)
const busyId=ref('')
const err=ref('')
const notice=ref('')
const query=ref('')
const openLinksId=ref('')

// Auto-discovery
const showDiscover=ref(false)
const discovering=ref(false)
const discovered=ref([])
const showManagedInDiscover=ref(false)

// Editor dialog
const editorDlg=ref()
const draft=ref(null)
const saving=ref(false)
const formErr=ref('')

// Logs dialog
const logsDlg=ref()
const logTarget=ref(null)
const logLines=ref(80)
const logText=ref('')
const logLoading=ref(false)

const isHttps=location.protocol==='https:'

const filtered=computed(()=>{
 const q=query.value.trim().toLowerCase()
 if(!q)return items.value
 return items.value.filter(it=>
  (it.name||'').toLowerCase().includes(q)||
  (it.target||'').toLowerCase().includes(q)||
  (it.group_name||'').toLowerCase().includes(q)||
  (it.note||'').toLowerCase().includes(q)
 )
})

const businessGroups=computed(()=>{
 const map=new Map()
 for(const it of filtered.value){
  if(it.readonly)continue
  const g=it.group_name||'业务服务'
  if(!map.has(g))map.set(g,[])
  map.get(g).push(it)
 }
 return Array.from(map.entries())
})

const coreItems=computed(()=>filtered.value.filter(it=>it.readonly))

const stats=computed(()=>{
 let running=0,stopped=0,failed=0
 for(const it of items.value){
  if(it.active)running++
  else if(it.state==='failed')failed++
  else stopped++
 }
 return {total:items.value.length,running,stopped,failed}
})

const discoverList=computed(()=>showManagedInDiscover.value?discovered.value:discovered.value.filter(x=>!x.managed))

function fmtMem(bytes){
 if(bytes===null||bytes===undefined)return '—'
 if(bytes>=1073741824)return (bytes/1073741824).toFixed(2)+' GiB'
 return (bytes/1048576).toFixed(1)+' MiB'
}

function fmtPorts(ports){
 if(!Array.isArray(ports)||!ports.length)return ''
 const uniq=[]
 for(const p of ports){
  const s=`${p.proto==='udp'?'udp:':':'}${p.port}`
  if(!uniq.includes(s))uniq.push(s)
 }
 return uniq.slice(0,5).join(' ')
}

function stateLabel(it){
 if(!it.exists)return '未安装/不存在'
 if(it.active)return it.sub&&it.sub!=='running'?`运行中 (${it.sub})`:'运行中'
 if(it.state==='failed')return '异常退出'
 return '已停止'
}

function stateClass(it){
 if(!it.exists)return 'st-warn'
 if(it.active)return 'st-ok'
 if(it.state==='failed')return 'st-err'
 return 'st-off'
}

function pickLink(links){
 if(!Array.isArray(links)||!links.length)return null
 if(isHttps){
  return links.find(l=>l.scope==='public'||l.url.startsWith('https://'))||links.find(l=>l.scope==='auto')||links[0]
 }
 return links.find(l=>l.scope==='private')||links.find(l=>l.scope==='auto')||links[0]
}

function openUrl(url){
 if(safeUrl(url))window.open(url,'_blank','noopener,noreferrer')
}

function openBest(it){
 const best=pickLink(it.links)
 if(best)openUrl(best.url)
}

async function load(){
 loading.value=true;err.value=''
 try{
  const res=await props.api('services')
  items.value=res.items||[]
  pinnedIds.value=res.pinned_ids||[]
 }catch(e){
  err.value=e.message||'加载服务状态失败'
 }finally{
  loading.value=false
 }
}

async function runDiscover(){
 showDiscover.value=true
 discovering.value=true;err.value=''
 try{
  const res=await props.api('services?discover=1')
  discovered.value=res.items||[]
 }catch(e){
  err.value=e.message||'自动发现失败'
 }finally{
  discovering.value=false
 }
}

async function control(it,action){
 const labels={start:'启动',stop:'停止',restart:'重启',enable:'开启开机自启',disable:'关闭开机自启'}
 if(action==='stop'&&!confirm(`确认停止「${it.name}」(${it.target})？`))return
 if(action==='disable'&&!confirm(`确认关闭「${it.name}」开机自启？`))return
 busyId.value=it.id;err.value='';notice.value=''
 try{
  const res=await props.api('services',{op:'control',id:it.id,action})
  if(res.item){
   const idx=items.value.findIndex(x=>x.id===it.id)
   if(idx>=0)items.value[idx]=res.item
  }else{
   await load()
  }
  if(res.ok)notice.value=`${it.name}：${labels[action]}成功`
  else err.value=`${it.name} ${labels[action]}失败：${res.error||'请查看服务日志'}`
 }catch(e){
  err.value=e.message||`${labels[action]}失败`
 }finally{
  busyId.value=''
 }
}

async function pinToHome(it){
 if(!it.links?.length){
  err.value=`「${it.name}」尚未配置访问链接，请先点「编辑」添加页面地址`
  return
 }
 busyId.value=it.id;err.value='';notice.value=''
 try{
  const res=await props.api('services',{op:'pin_home',id:it.id})
  pinnedIds.value=res.pinned_ids||pinnedIds.value
  notice.value=`已将「${it.name}」同步到首页快捷方式`
 }catch(e){
  err.value=e.message||'同步到首页失败'
 }finally{
  busyId.value=''
 }
}

function openEditor(src,isNew=false){
 formErr.value=''
 if(src){
  draft.value={
   id:isNew?(src.id||''):src.id,
   name:src.name||'',
   kind:src.kind||'systemd',
   target:src.target||'',
   group_name:src.group_name||'业务服务',
   note:src.note||'',
   readonly:!!src.readonly,
   sort_order:src.sort_order??100,
   links:JSON.parse(JSON.stringify(src.links||src.suggested_links||[]))
  }
 }else{
  draft.value={
   id:'',
   name:'',
   kind:'systemd',
   target:'',
   group_name:'业务服务',
   note:'',
   readonly:false,
   sort_order:100,
   links:[]
  }
 }
 editorDlg.value.showModal()
}

function addLink(){
 if(draft.value.links.length>=6)return
 draft.value.links.push({url:window.location.origin,label:'私网入口',scope:'private'})
}

async function saveDraft(){
 saving.value=true;formErr.value=''
 try{
  await props.api('services',{op:'save',...draft.value})
  editorDlg.value.close()
  notice.value=`已保存「${draft.value.name}」`
  await load()
  if(showDiscover.value)await runDiscover()
 }catch(e){
  formErr.value=e.message||'保存失败，请检查目标名称或链接格式（需 http:// 或 https://）'
 }finally{
  saving.value=false
 }
}

async function removeManaged(it){
 if(!confirm(`确认从 Observe 移除「${it.name}」？\n（仅移除纳管记录，不会停止或卸载实际服务）`))return
 busyId.value=it.id;err.value='';notice.value=''
 try{
  await props.api('services',{op:'delete',id:it.id})
  notice.value=`已移除纳管「${it.name}」`
  await load()
  if(showDiscover.value)await runDiscover()
 }catch(e){
  err.value=e.message||'移除失败'
 }finally{
  busyId.value=''
 }
}

async function openLogs(it){
 logTarget.value=it
 logText.value='正在读取日志…'
 logsDlg.value.showModal()
 await fetchLogs()
}

let logRequest=0
async function fetchLogs(){
 const seq=++logRequest
 if(!logTarget.value)return
 logLoading.value=true
 try{
  const res=await props.api(`services?logs=${encodeURIComponent(logTarget.value.id)}&lines=${logLines.value}`)
  if(seq!==logRequest)return
  logText.value=res.logs||res.error||'（暂无日志输出）'
 }catch(e){
  if(seq!==logRequest)return
  logText.value='读取日志失败：'+(e.message||'')+(logTarget.value?.protected?'。请检查 '+(logTarget.value.kind==='docker'?'OBSERVE_LOG_CONTAINERS':'OBSERVE_LOG_UNITS')+' 日志授权。':'')
 }finally{
  if(seq===logRequest)logLoading.value=false
 }
}

onMounted(load)
</script>

<template>
<div class="svc-page">
 <article class="svc-bar">
  <div class="svc-summary">
   <span class="pill st-ok">运行中 {{stats.running}}</span>
   <span class="pill st-off">已停止 {{stats.stopped}}</span>
   <span v-if="stats.failed" class="pill st-err">异常 {{stats.failed}}</span>
   <small>共纳管 {{stats.total}} 项 · {{host}}</small>
  </div>
  <div class="svc-actions">
   <input class="svc-search" v-model="query" placeholder="筛选服务名 / target / 分组…">
   <button :disabled="loading" @click="load"><RefreshCw :size="14"/> 刷新</button>
   <button :disabled="discovering" @click="runDiscover"><Search :size="14"/> 自动发现</button>
   <button class="primary" @click="openEditor(null,true)"><Plus :size="14"/> 手动添加</button>
  </div>
 </article>

 <p v-if="err" class="msg err">{{err}}</p>
 <p v-if="notice" class="msg ok">{{notice}}</p>

 <article v-if="showDiscover" class="discover-box">
  <section class="disc-head">
   <b>本机自动发现（systemd / Docker）</b>
   <div class="svc-actions">
    <label class="chk"><input type="checkbox" v-model="showManagedInDiscover"> 显示已纳管</label>
    <button :disabled="discovering" @click="runDiscover">重新扫描</button>
    <button @click="showDiscover=false">收起</button>
   </div>
  </section>
  <p v-if="discovering" class="muted">正在扫描本机服务与监听端口…</p>
  <p v-else-if="!discoverList.length" class="muted">所有可发现的业务服务均已纳管。</p>
  <div v-else class="disc-grid">
   <div v-for="d in discoverList" :key="d.kind+':'+d.target" class="disc-item">
    <div class="disc-top">
     <b>{{d.name}}</b>
     <span class="tag">{{d.kind}}</span>
     <span :class="['pill',d.active?'st-ok':'st-off']">{{d.active?'运行中':'未运行'}}</span>
     <span v-if="d.protected" class="tag warn">控制受限</span>
    </div>
    <small class="mono">{{d.target}}{{fmtPorts(d.ports)?' · '+fmtPorts(d.ports):''}}</small>
    <small class="muted" v-if="d.note">{{d.note}}</small>
    <div class="disc-foot">
     <small v-if="d.links?.length" class="muted">推断链接：{{d.links[0].url}}</small>
     <button v-if="!d.managed" class="primary" @click="openEditor(d,true)">一键纳管</button>
     <span v-else class="muted">已纳管</span>
    </div>
   </div>
  </div>
 </article>

 <div v-for="[gname,gitems] in businessGroups" :key="gname" class="group-sec">
  <h3 class="group-title">{{gname}} <small>({{gitems.length}})</small></h3>
  <div class="svc-grid">
   <article v-for="it in gitems" :key="it.id" class="svc-card">
    <div class="card-head">
     <div class="title-wrap">
      <b>{{it.name}}</b>
      <span class="tag">{{it.kind}}</span>
      <span :class="['pill',stateClass(it)]">{{stateLabel(it)}}</span>
     </div>
     <div class="icon-ops">
      <button title="编辑" @click="openEditor(it,false)"><Pencil :size="13"/></button>
      <button title="移除纳管" :disabled="busyId===it.id" @click="removeManaged(it)"><Trash2 :size="13"/></button>
     </div>
    </div>

    <div class="meta">
     <span class="mono">{{it.target}}</span>
     <span v-if="fmtPorts(it.ports)" class="mono port-badge">{{fmtPorts(it.ports)}}</span>
    </div>
    <p v-if="it.note" class="note">{{it.note}}</p>

    <div class="metrics">
     <span>内存 {{fmtMem(it.memory)}}</span>
     <span v-if="it.pid">PID {{it.pid}}</span>
     <span>{{it.kind==='systemd'?(it.enabled?'开机自启':'手动启动'):('重启策略 '+(it.unit_file_state||'no'))}}</span>
    </div>

    <div class="ctrl-row">
     <button v-if="!it.active" class="primary" :disabled="busyId===it.id" @click="control(it,'start')"><Play :size="13"/> 启动</button>
     <template v-else>
      <button :disabled="busyId===it.id" @click="control(it,'restart')"><RotateCw :size="13"/> 重启</button>
      <button class="danger" :disabled="busyId===it.id" @click="control(it,'stop')"><Square :size="13"/> 停止</button>
     </template>
     <button v-if="it.kind==='systemd'" :disabled="busyId===it.id" @click="control(it,it.enabled?'disable':'enable')">
      {{it.enabled?'关自启':'开自启'}}
     </button>
     <button @click="openLogs(it)"><FileText :size="13"/> 日志</button>
    </div>

    <div class="link-row" v-if="it.links?.length">
     <button @click="openBest(it)"><ExternalLink :size="13"/> 打开页面</button>
     <button v-if="it.links.length>1" title="展开全部链接" @click="openLinksId=openLinksId===it.id?'':it.id"><ChevronDown :size="13"/></button>
     <button :disabled="busyId===it.id" @click="pinToHome(it)">
      <Pin :size="13"/> {{pinnedIds.includes(it.id)?'同步到首页 ✓':'添加到首页'}}
     </button>
    </div>
    <div v-if="openLinksId===it.id&&it.links?.length>1" class="link-menu">
     <a v-for="(l,idx) in it.links" :key="idx" :href="safeUrl(l.url)" target="_blank" rel="noopener noreferrer">
      <b>{{l.label||'链接'}}</b> <span class="mono">{{l.url}}</span>
     </a>
    </div>
   </article>
  </div>
 </div>

 <details v-if="coreItems.length" class="core-sec" open>
  <summary><Shield :size="14"/> 只读服务和容器（共 {{coreItems.length}}）</summary>
  <div class="svc-grid">
   <article v-for="it in coreItems" :key="it.id" class="svc-card readonly">
    <div class="card-head">
     <div class="title-wrap">
      <b>{{it.name}}</b>
      <span class="tag">{{it.kind}}</span>
      <span :class="['pill',stateClass(it)]">{{stateLabel(it)}}</span>
     </div>
     <div class="icon-ops">
      <button title="编辑" @click="openEditor(it,false)"><Pencil :size="13"/></button>
      <button title="移除纳管" :disabled="busyId===it.id" @click="removeManaged(it)"><Trash2 :size="13"/></button>
     </div>
    </div>
    <div class="meta">
     <span class="mono">{{it.target}}</span>
     <span v-if="fmtPorts(it.ports)" class="mono port-badge">{{fmtPorts(it.ports)}}</span>
    </div>
    <p v-if="it.note" class="note">{{it.note}}</p>
    <div class="metrics">
     <span>内存 {{fmtMem(it.memory)}}</span>
     <span v-if="it.pid">PID {{it.pid}}</span>
     <span>{{it.protected?(it.kind==='docker'?'容器未获控制授权':'系统保护或身份无法确认'):'已设只读，可在编辑中取消'}}</span>
    </div>
    <div class="ctrl-row">
     <button @click="openLogs(it)"><FileText :size="13"/> 查看日志</button>
     <button v-if="it.links?.length" @click="openBest(it)"><ExternalLink :size="13"/> 打开页面</button>
     <button v-if="it.links?.length" :disabled="busyId===it.id" @click="pinToHome(it)">
      <Pin :size="13"/> {{pinnedIds.includes(it.id)?'同步到首页 ✓':'添加到首页'}}
     </button>
    </div>
   </article>
  </div>
 </details>

 <dialog ref="editorDlg" class="svc-dlg">
  <form v-if="draft" @submit.prevent="saveDraft">
   <h3>{{draft.id?'编辑纳管服务':'添加纳管服务'}}</h3>
   <div class="form-grid">
    <label>显示名称<input required maxlength="40" v-model="draft.name" placeholder="如 RF Probe Server"></label>
    <label>服务类型
     <select v-model="draft.kind">
      <option value="systemd">systemd 服务</option>
      <option value="docker">Docker 容器</option>
     </select>
    </label>
    <label>目标名称（unit 或容器名）
     <input required maxlength="120" v-model="draft.target" :placeholder="draft.kind==='systemd'?'例如 my-app.service':'例如 infra-kuma-1'">
    </label>
    <label>分组<input maxlength="24" v-model="draft.group_name" placeholder="业务服务 / 监控工具 / 运维面板"></label>
    <label class="full">备注说明<input maxlength="80" v-model="draft.note" placeholder="简短描述用途与端口"></label>
    <label class="chk full"><input type="checkbox" v-model="draft.readonly"> 仅只读查看（隐藏启停按钮，防误触）</label>
   </div>

   <div class="links-edit">
    <div class="disc-head">
     <b>访问页面链接（用于跳转与同步首页快捷方式）</b>
     <button type="button" v-if="draft.links.length<6" @click="addLink">+ 添加链接</button>
    </div>
    <div v-for="(l,i) in draft.links" :key="i" class="link-item">
     <input required v-model="l.url" placeholder="https:// 或 http://">
     <input maxlength="24" v-model="l.label" placeholder="标签，如 私网">
     <select v-model="l.scope">
      <option value="auto">自动</option>
      <option value="private">仅私网</option>
      <option value="public">仅公网</option>
     </select>
     <button type="button" @click="draft.links.splice(i,1)">删</button>
    </div>
   </div>

   <p v-if="formErr" class="msg err">{{formErr}}</p>
   <div class="dlg-foot">
    <button type="button" @click="editorDlg.close()">取消</button>
    <button class="primary" :disabled="saving">{{saving?'保存中…':'保存'}}</button>
   </div>
  </form>
 </dialog>

 <dialog ref="logsDlg" class="svc-dlg logs-dlg">
  <div class="disc-head">
   <b>日志 · {{logTarget?.name}} ({{logTarget?.target}})</b>
   <div class="svc-actions">
    <select v-model.number="logLines" @change="fetchLogs">
     <option :value="50">最近 50 行</option>
     <option :value="80">最近 80 行</option>
     <option :value="200">最近 200 行</option>
    </select>
    <button :disabled="logLoading" @click="fetchLogs">刷新</button>
    <button @click="logsDlg.close()">关闭</button>
   </div>
  </div>
  <pre class="log-pre">{{logText}}</pre>
 </dialog>
</div>
</template>

<style scoped>
.svc-page{display:flex;flex-direction:column;gap:14px}
.svc-bar{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px}
.svc-summary,.svc-actions,.title-wrap,.ctrl-row,.link-row,.disc-top{display:flex;align-items:center;flex-wrap:wrap;gap:6px}
.svc-search{min-width:180px;max-width:260px}
.pill{font-size:12px;padding:2px 8px;border-radius:999px;font-weight:600}
.st-ok{background:rgba(16,185,129,.15);color:#10b981}
.st-off{background:rgba(148,163,184,.18);color:var(--muted,#64748b)}
.st-err{background:rgba(239,68,68,.16);color:#ef4444}
.st-warn{background:rgba(245,158,11,.18);color:#d97706}
.tag{font-size:11px;padding:1px 6px;border-radius:4px;border:1px solid var(--line);color:var(--muted,#64748b)}
.tag.warn{color:#d97706;border-color:rgba(245,158,11,.4)}
.msg{margin:0;padding:8px 12px;border-radius:8px;font-size:13px}
.msg.err{background:rgba(239,68,68,.12);color:#ef4444}
.msg.ok{background:rgba(16,185,129,.12);color:#10b981}
.group-title{margin:4px 0 8px;font-size:14px;color:var(--muted,#64748b)}
.svc-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:12px}
.svc-card{display:flex;flex-direction:column;gap:8px;margin:0}
.svc-card.readonly{opacity:.92}
.card-head,.disc-head,.disc-foot{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap}
.icon-ops{display:flex;gap:4px}
.icon-ops button{padding:4px 6px}
.meta{display:flex;gap:8px;flex-wrap:wrap;align-items:center;font-size:12px;color:var(--muted,#64748b)}
.mono{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:12px;overflow-wrap:anywhere}
.port-badge{padding:1px 6px;border-radius:4px;background:rgba(99,102,241,.12)}
.note{margin:0;font-size:13px;color:var(--muted,#64748b)}
.metrics{display:flex;gap:12px;flex-wrap:wrap;font-size:12px;color:var(--muted,#64748b)}
.ctrl-row button,.link-row button{display:inline-flex;align-items:center;gap:4px;font-size:12px;padding:5px 9px}
.danger{border-color:rgba(239,68,68,.45);color:#ef4444}
.link-menu{display:flex;flex-direction:column;gap:4px;padding:6px 8px;border-radius:6px;border:1px solid var(--line);font-size:12px}
.link-menu a{display:flex;justify-content:space-between;gap:8px;text-decoration:none;overflow-wrap:anywhere}
.discover-box{border:1px dashed var(--line)}
.disc-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:10px;margin-top:10px}
.disc-item{display:flex;flex-direction:column;gap:5px;padding:10px;border:1px solid var(--line);border-radius:8px}
.core-sec summary{cursor:pointer;font-weight:600;display:flex;align-items:center;gap:6px;margin-bottom:10px}
.muted{color:var(--muted,#64748b);font-size:12px}
.chk{display:inline-flex;align-items:center;gap:6px;font-size:13px}
.svc-dlg{width:min(620px,94vw);max-height:90vh;border:1px solid var(--line);border-radius:12px;padding:16px}
.logs-dlg{width:min(860px,95vw)}
.form-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin:10px 0}
.form-grid label{display:flex;flex-direction:column;gap:4px;font-size:13px}
.form-grid .full{grid-column:1/-1}
.links-edit{display:flex;flex-direction:column;gap:8px;margin-top:10px}
.link-item{display:grid;grid-template-columns:minmax(0,2fr) minmax(0,1fr) 90px auto;gap:6px;align-items:center}
.dlg-foot{display:flex;justify-content:flex-end;gap:8px;margin-top:14px}
.log-pre{margin-top:10px;max-height:62vh;overflow:auto;padding:10px;border-radius:8px;border:1px solid var(--line);font-size:12px;line-height:1.45;white-space:pre-wrap;overflow-wrap:anywhere}
@media (max-width:640px){
 .svc-grid{grid-template-columns:1fr}
 .form-grid{grid-template-columns:1fr}
 .link-item{grid-template-columns:1fr}
 .svc-search{width:100%;max-width:none}
}
</style>
