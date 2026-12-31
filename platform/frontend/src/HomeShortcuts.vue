<script setup>
import {safeUrl} from './request'
import {ref,computed} from 'vue'
import {ExternalLink,Plus,RefreshCw,ChevronDown,Settings2,ArrowUp,ArrowDown,Trash2} from 'lucide-vue-next'

const props=defineProps(['items','dense','api','prefs'])
const emit=defineEmits(['saved'])

const DEFAULT_SHORTCUTS=()=>[]

const list=computed(()=>Array.isArray(props.items)&&props.items.length?props.items:DEFAULT_SHORTCUTS())
const isHttps=location.protocol==='https:'
const status=ref({})
const expanded=ref('')
const probing=ref(false)
const dialog=ref()
const draft=ref(null)
const err=ref('')
const saving=ref(false)

function canProbe(lnk){
 if(!safeUrl(lnk.url))return false
 if(lnk.scope==='private'&&isHttps)return false
 if(lnk.scope==='public'&&!isHttps)return false
 if(isHttps&&safeUrl(lnk.url)?.startsWith('http://'))return false
 return true
}

async function probeOne(url,timeout){
 const t0=performance.now()
 let worker,timer
 try{
  worker=new Worker('/shortcut-probe.js')
  const ok=await new Promise(resolve=>{
   timer=setTimeout(()=>resolve(false),timeout||1200)
   worker.onmessage=e=>resolve(e.data===true)
   worker.onerror=()=>resolve(false)
   worker.postMessage(url)
  })
  return {ok,ms:Math.max(1,Math.round(performance.now()-t0))}
 }catch{
  return {ok:false,ms:0}
 }finally{
  clearTimeout(timer)
  worker?.terminate()
 }
}

async function resolveBest(item){
 const results=[]
 let winner=null
 for(let i=0;i<item.links.length;i++){
  const lnk=item.links[i]
  if(!canProbe(lnk)){
   results.push({idx:i+1,skipped:true,ok:false,reason:isHttps&&safeUrl(lnk.url)?.startsWith('http://')?'HTTPS 页跳过 HTTP 探测':'环境不匹配'})
   continue
  }
  status.value={...status.value,[item.id]:{busy:true,text:`探测 ${i+1}/${item.links.length}…`}}
  const res=await probeOne(lnk.url,item.timeout)
  results.push({idx:i+1,ok:res.ok,ms:res.ms})
  if(res.ok&&!winner){
   winner={idx:i+1,url:safeUrl(lnk.url),label:lnk.label||`链接 #${i+1}`,ms:res.ms}
   break
  }
 }
 const probedCount=results.filter(r=>!r.skipped).length
 const st=winner
  ?{ok:true,url:winner.url,label:winner.label,idx:winner.idx,ms:winner.ms,results}
  :{ok:false,text:probedCount?'当前网络未探测到可达链接，请点开 ▾ 手动选择':'HTTPS 页无法静默探测内网 HTTP，点开 ▾ 可直接打开',results}
 status.value={...status.value,[item.id]:st}
 return winner
}

function openUrl(url){
 if(!safeUrl(url))return
 if(props.prefs?.shortcut_target==='self'){location.href=url;return}
 window.open(url,'_blank','noopener,noreferrer')
}
async function launch(item){
 if(item.links.length===1){
  openUrl(item.links[0].url)
  return
 }
 const probeable=item.links.filter(canProbe)
 if(!probeable.length){
  openUrl(item.links[0].url)
  status.value={...status.value,[item.id]:{ok:true,url:item.links[0].url,label:(item.links[0].label||'链接 #1')+'（直开）',idx:1,ms:0}}
  return
 }
 const sameTab=props.prefs?.shortcut_target==='self'
 const win=sameTab?null:window.open('about:blank','_blank')
 if(win){
  try{
   win.document.title='正在检测可达链接…'
   win.document.body.innerHTML='<p style="font-family:system-ui,sans-serif;padding:24px;color:#334155">正在按优先级探测最高可达链接，请稍候…</p>'
  }catch{}
 }
 const best=await resolveBest(item)
 if(best){
  if(sameTab){location.href=best.url;return}
  if(win&&!win.closed){
   try{win.opener=null}catch{}
   win.location.href=best.url
  }else{
   window.open(best.url,'_blank','noopener,noreferrer')
  }
 }else{
  if(win&&!win.closed)win.close()
  expanded.value=item.id
 }
}

async function probeAll(){
 if(probing.value)return
 probing.value=true
 try{
  await Promise.all(list.value.map(item=>resolveBest(item)))
 }finally{
  probing.value=false
 }
}

function openEditor(item){
 err.value=''
 draft.value=item
  ?JSON.parse(JSON.stringify(item))
  :{id:'sc-'+Date.now().toString(36),name:'',group:'常用服务',note:'',timeout:props.prefs?.shortcut_timeout||2000,links:[{url:'https://',label:'主地址',scope:'auto'}]}
 dialog.value.showModal()
}

function addLink(){
 if(draft.value.links.length>=6)return
 draft.value.links.push({url:'https://',label:`备选 ${draft.value.links.length+1}`,scope:'auto'})
}

function moveLink(i,j){
 const a=draft.value.links
 if(i>=0&&j>=0&&j<a.length)a.splice(j,0,a.splice(i,1)[0])
}

async function persist(nextList){
 saving.value=true;err.value=''
 try{
  const res=await props.api('home',{op:'save_shortcuts',value:nextList})
  emit('saved',res.shortcuts)
  if(dialog.value?.open)dialog.value.close()
 }catch(e){
  err.value=e.message+' 请检查名称、链接格式（需 http:// 或 https://）与超时范围。'
 }finally{
  saving.value=false
 }
}

async function saveDraft(){
 const d=draft.value
 const next=JSON.parse(JSON.stringify(list.value))
 const idx=next.findIndex(x=>x.id===d.id)
 const clean={...d,name:d.name.trim(),group:d.group.trim(),note:d.note.trim(),timeout:Number(d.timeout)||1200,links:d.links.map(l=>({url:l.url.trim(),label:l.label.trim(),scope:l.scope||'auto'}))}
 if(idx>=0)next[idx]=clean;else next.push(clean)
 await persist(next)
}

async function removeItem(id){
 if(!confirm('删除该快捷方式？'))return
 const next=list.value.filter(x=>x.id!==id)
 await persist(next)
}

async function moveItem(idx,delta){
 const j=idx+delta
 if(j<0||j>=list.value.length)return
 const next=JSON.parse(JSON.stringify(list.value))
 next.splice(j,0,next.splice(idx,1)[0])
 await persist(next)
}

async function resetDefaults(){
 if(!confirm('清空所有快捷方式？'))return
 await persist(DEFAULT_SHORTCUTS())
}
</script>

<template>
<div class="sc-wrap" :class="{dense}">
 <div class="sc-head">
  <div class="sc-title">
   <b>快捷方式</b>
   <small>支持多链接按优先级自动探测跳转</small>
  </div>
  <div class="sc-actions">
   <button class="sm" :disabled="probing" @click="probeAll"><RefreshCw :size="13"/> {{probing?'探测中…':'一键测速'}}</button>
   <button class="sm" @click="openEditor(null)"><Plus :size="13"/> 添加</button>
   <button class="sm" @click="resetDefaults">恢复默认</button>
  </div>
 </div>

 <div class="sc-grid">
  <div v-for="(item,idx) in list" :key="item.id" class="sc-card">
   <div class="sc-main" role="button" tabindex="0" @click="launch(item)" @keydown.enter="launch(item)">
    <div class="sc-row">
     <span class="sc-name">{{item.name}} <ExternalLink :size="13"/></span>
     <span v-if="item.group" class="sc-pill">{{item.group}}</span>
    </div>
    <small v-if="item.note && !dense" class="sc-note">{{item.note}}</small>
    <div class="sc-meta">
     <small>{{item.links.length}} 条候选链接</small>
     <small v-if="status[item.id]?.busy" class="blue">{{status[item.id].text}}</small>
     <small v-else-if="status[item.id]?.ok" class="good">● #{{status[item.id].idx}} {{status[item.id].label}}{{status[item.id].ms?' · '+status[item.id].ms+'ms':''}}</small>
     <small v-else-if="status[item.id] && !status[item.id].ok" class="amber">{{status[item.id].text}}</small>
    </div>
   </div>
   <div class="sc-bar">
    <button class="sm" :title="'展开全部 '+item.links.length+' 条链接'" @click="expanded=expanded===item.id?'':item.id"><ChevronDown :size="13"/> 链接</button>
    <button class="sm" title="编辑" @click="openEditor(item)"><Settings2 :size="13"/></button>
    <button class="sm" title="前移" :disabled="idx===0" @click="moveItem(idx,-1)">←</button>
    <button class="sm" title="后移" :disabled="idx===list.length-1" @click="moveItem(idx,1)">→</button>
   </div>
   <div v-if="expanded===item.id" class="sc-drop">
    <a v-for="(lnk,li) in item.links" :key="li" :href="safeUrl(lnk.url)" target="_blank" rel="noopener noreferrer" class="sc-link">
     <span><b>#{{li+1}}</b> {{lnk.label||'未命名'}} <small v-if="lnk.scope!=='auto'">({{lnk.scope==='private'?'私网':'公网'}})</small></span>
     <small class="sc-url">{{lnk.url}}</small>
    </a>
   </div>
  </div>
 </div>

 <dialog ref="dialog" class="sc-dlg">
  <form v-if="draft" @submit.prevent="saveDraft">
   <div class="sc-row">
    <b>{{list.some(x=>x.id===draft.id)?'编辑快捷方式':'新增快捷方式'}}</b>
    <button type="button" class="sm" @click="dialog.close()">关闭</button>
   </div>
   <div class="sc-fields">
    <label>名称<input required maxlength="40" placeholder="如 文件服务器" v-model="draft.name"></label>
    <label>分组<input maxlength="24" placeholder="如 家庭服务" v-model="draft.group"></label>
    <label>说明<input maxlength="80" placeholder="简短描述（可选）" v-model="draft.note"></label>
    <label>探测超时（ms）<input type="number" min="300" max="5000" v-model.number="draft.timeout"></label>
   </div>
   <div class="sc-row" style="margin-top:12px">
    <b>候选链接（按优先级从高到低）</b>
    <button type="button" class="sm" :disabled="draft.links.length>=6" @click="addLink">+ 添加备选链接</button>
   </div>
   <small>点击快捷方式时，按顺序探测并跳转至第一个可达链接。公网 HTTPS 页面会自动跳过内网 HTTP 静默探测。</small>
   <div v-for="(lnk,i) in draft.links" :key="i" class="sc-link-edit">
    <div class="sc-row">
     <b>优先级 #{{i+1}}</b>
     <div>
      <button type="button" class="sm" :disabled="i===0" @click="moveLink(i,i-1)"><ArrowUp :size="12"/></button>
      <button type="button" class="sm" :disabled="i===draft.links.length-1" @click="moveLink(i,i+1)"><ArrowDown :size="12"/></button>
      <button type="button" class="sm" :disabled="draft.links.length<=1" @click="draft.links.splice(i,1)"><Trash2 :size="12"/></button>
     </div>
    </div>
    <div class="sc-link-inputs">
     <input required placeholder="https:// 或 http://..." v-model="lnk.url">
     <input maxlength="24" placeholder="标签（如 内网/公网）" v-model="lnk.label">
     <select v-model="lnk.scope">
      <option value="auto">自动环境</option>
      <option value="private">仅私网探测</option>
      <option value="public">仅公网探测</option>
     </select>
    </div>
   </div>
   <p v-if="err" class="red">{{err}}</p>
   <div class="sc-row" style="margin-top:14px">
    <button v-if="list.some(x=>x.id===draft.id)" type="button" @click="removeItem(draft.id)">删除该快捷方式</button>
    <span v-else></span>
    <button class="primary" :disabled="saving">{{saving?'保存中…':'保存快捷方式'}}</button>
   </div>
  </form>
 </dialog>
</div>
</template>

<style scoped>
.sc-head{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:12px}
.sc-title{display:flex;align-items:baseline;gap:8px;flex-wrap:wrap}
.sc-actions{display:flex;gap:6px;flex-wrap:wrap}
.sc-grid{display:grid;gap:10px;grid-template-columns:repeat(auto-fill,minmax(min(240px,100%),1fr))}
.dense .sc-grid{gap:8px;grid-template-columns:repeat(auto-fill,minmax(min(210px,100%),1fr))}
.sc-card{border:1px solid var(--line);border-radius:12px;background:var(--surface2);display:flex;flex-direction:column;overflow:hidden;transition:border-color .15s}
.sc-card:hover{border-color:var(--blue)}
.sc-main{padding:12px 14px;cursor:pointer;display:flex;flex-direction:column;gap:5px;flex:1}
.dense .sc-main{padding:9px 11px;gap:3px}
.sc-row{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.sc-name{font-weight:600;display:inline-flex;align-items:center;gap:5px;color:var(--text)}
.sc-pill{font-size:11px;padding:2px 7px;border-radius:12px;background:var(--th-bg);color:var(--muted-text)}
.sc-note{color:var(--muted-text);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.sc-meta{display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap;margin-top:2px}
.sc-bar{display:flex;gap:4px;padding:6px 10px;border-top:1px solid var(--line);background:var(--surface);flex-wrap:wrap}
.sc-bar button{padding:3px 7px;font-size:12px}
.sc-drop{border-top:1px solid var(--line);padding:8px 10px;display:flex;flex-direction:column;gap:6px;background:var(--th-bg)}
.sc-link{display:flex;flex-direction:column;padding:6px 8px;border-radius:8px;background:var(--surface);border:1px solid var(--line);color:var(--text)}
.sc-link:hover{border-color:var(--blue)}
.sc-url{color:var(--muted-text);word-break:break-all}
.sc-dlg{width:min(94vw,560px);border:1px solid var(--line);border-radius:14px;padding:18px;background:var(--surface);color:var(--text)}
.sc-dlg::backdrop{background:rgba(15,23,42,.55)}
.sc-fields{display:grid;gap:10px;grid-template-columns:repeat(2,minmax(0,1fr));margin-top:10px}
.sc-link-edit{border:1px solid var(--line);border-radius:10px;padding:10px;margin-top:8px;background:var(--th-bg)}
.sc-link-inputs{display:grid;gap:8px;grid-template-columns:2fr 1fr 1fr;margin-top:6px}
.good{color:var(--green)}
.blue{color:var(--blue)}
.amber{color:var(--yellow,#d97706)}
.red{color:var(--red)}
@media(max-width:650px){
 .sc-fields,.sc-link-inputs{grid-template-columns:1fr}
}
</style>
