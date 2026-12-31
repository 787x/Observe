<script setup>
import {ref,computed,onMounted} from 'vue'
import AiConfigAssist from './AiConfigAssist.vue'
const props=defineProps(['a','api'])
const p=ref(1),data=ref(),draft=ref(),busy=ref(false),msg=ref(''),origin=location.origin
const methodLabels={key:'API Key / Bearer',oauth:'OAuth 只读',hmac:'HMAC 签名'}
const writeTools=new Set(['insert','run'])
const clients=computed(()=>props.a.clients.filter(c=>c.p===p.value))
const toolKeys=computed(()=>Object.keys(data.value?.tools||{}))
const readOnlyKeys=computed(()=>toolKeys.value.filter(k=>!writeTools.has(k)))
const date=t=>new Date(t*1000).toLocaleString('zh-CN',{hour12:false})
const slugOf=id=>data.value?.instances.find(x=>x.id===id)?.slug||(id?'#'+id:'未匹配')
async function load(){
 const project=p.value
 try{
  const x=await props.api('mcp-admin?p='+project)
  if(project===p.value)data.value=x
 }catch(e){msg.value=e.message}
}
onMounted(load)
const editorVersion=ref(0)
function edit(r){
 editorVersion.value++
 msg.value=''
 if(r){
  const grants={}
  for(const c of clients.value)grants[String(c.id)]=[...(r.grants[String(c.id)]||[])]
  draft.value={id:r.id,version:r.version,slug:r.slug,rpm:r.rpm,enabled:!!r.enabled,methods:[...r.methods],grants}
 }else{
  const grants={}
  for(const c of clients.value)grants[String(c.id)]=[]
  draft.value={slug:'',rpm:60,enabled:true,methods:['key'],grants}
 }
}
function toggleTool(cid,tool,checked){
 const key=String(cid),list=new Set(draft.value.grants[key]||[])
 if(checked)list.add(tool);else list.delete(tool)
 draft.value.grants[key]=[...list]
}
function setPreset(cid,items){
 draft.value.grants[String(cid)]=[...items]
}
function cleanGrants(grants){
 const out={}
 for(const c of clients.value){
  const list=(grants[String(c.id)]||[]).filter(t=>toolKeys.value.includes(t))
  if(list.length)out[String(c.id)]=list
 }
 return out
}
async function send(op,item){
 if(busy.value)return
 if(op==='remove'&&!confirm('永久删除该 MCP 实例？调用日志将保留。'))return
 if(op==='toggle'&&item.enabled&&!confirm('停用后客户端将立即无法通过该实例调用工具，确认停用？'))return
 busy.value=true;msg.value=''
 try{
  let payload={p:p.value,op}
  if(op==='remove')payload={...payload,id:item.id,version:item.version}
  else if(op==='toggle')payload={p:p.value,op:'save',id:item.id,version:item.version,slug:item.slug,rpm:item.rpm,enabled:!item.enabled,methods:item.methods,grants:cleanGrants(item.grants)}
  else payload={p:p.value,op:'save',id:item.id,version:item.version,slug:item.slug.trim(),rpm:Number(item.rpm),enabled:!!item.enabled,methods:item.methods,grants:cleanGrants(item.grants)}
  await props.api('mcp-admin',payload)
  if(op==='save')draft.value=null
  msg.value='操作成功'
  await load()
 }catch(e){msg.value=e.message+' 请检查实例名、认证方式与授权配置。'}
 finally{busy.value=false}
}
function applyAiMcp(aiDraft){
 if(!draft.value||!aiDraft)return
 if(!draft.value.id && aiDraft.slug)draft.value.slug=aiDraft.slug
 if(aiDraft.rpm!=null)draft.value.rpm=aiDraft.rpm
 if(typeof aiDraft.enabled==='boolean')draft.value.enabled=aiDraft.enabled
 if(Array.isArray(aiDraft.methods)&&aiDraft.methods.length)draft.value.methods=[...aiDraft.methods]
 const nextGrants={}
 for(const c of clients.value){
  nextGrants[String(c.id)]=[...((aiDraft.grants&&aiDraft.grants[String(c.id)])||[])]
 }
 draft.value.grants=nextGrants
 msg.value='AI MCP 实例草稿已填入表单，请核对工具权限后保存'
}
</script>
<template>
<article>
<section>
 <label>项目<select :disabled="busy||!!draft" v-model="p" @change="data=null;draft=null;load()"><option v-for="x in a.projects" :value="x.id">{{x.name}}</option></select></label>
 <div><button @click="load">刷新</button><button class="primary" v-if="data&&!draft" @click="edit()">新建 MCP 实例</button></div>
</section>
<p>统一入口 <code>POST {{origin}}/mcp</code>（工具名带 <code>实例__</code> 前缀）；独立实例 <code>POST {{origin}}/mcp/&lt;实例名&gt;</code>。支持无状态 Streamable HTTP（JSON-RPC 2.0）。</p>
<p role="status">{{msg}}</p>
<template v-if="data">
 <p v-if="!data.instances.length">该项目暂无 MCP 实例。创建实例并为应用勾选工具后即可接入。</p>
 <section class="line" v-for="r in data.instances" :key="r.id">
  <div>
   <b>{{r.slug}}</b>
   <small :class="{good:r.enabled}"> · {{r.enabled?'已启用':'已停用'}} · v{{r.version}} · {{r.rpm}} 次/分</small>
   <div><small>认证：{{r.methods.map(m=>methodLabels[m]||m).join(' / ')}} · 已授权 {{Object.values(r.grants).filter(v=>v.length).length}} 个应用</small></div>
  </div>
  <div>
   <button @click="edit(r)">配置</button>
   <button @click="send('toggle',r)">{{r.enabled?'停用':'启用'}}</button>
   <button v-if="!r.enabled" @click="send('remove',r)">删除</button>
  </div>
 </section>
</template>
</article>

<article v-if="draft&&data" class="editor">
<section><b>{{draft.id?'配置实例 · '+draft.slug:'新建 MCP 实例'}}</b><button @click="draft=null">关闭</button></section>
<AiConfigAssist :key="editorVersion" scene="mcp_instance" :context="{p}" apply-label="应用到实例表单" @apply="applyAiMcp"/>
<form @submit.prevent="send('save',draft)">
 <label>实例名 <input required pattern="[a-z][a-z0-9\-]{0,23}" placeholder="如 ops-read" :disabled="!!draft.id" v-model="draft.slug"></label>
 <label>限流（次/分）<input type="number" required min="1" max="600" v-model.number="draft.rpm"></label>
 <label><input type="checkbox" v-model="draft.enabled">启用实例</label>
 <div class="full">
  <b>允许认证方式</b>
  <label v-for="(label,k) in methodLabels" :key="k"><input type="checkbox" v-model="draft.methods" :value="k">{{label}}</label>
  <small>OAuth 令牌自动限制为只读工具；设备令牌与临时链接不可访问 MCP。</small>
 </div>
 <div class="full">
  <b>应用工具授权</b>
  <p v-if="!clients.length">当前项目尚无应用，请先在「项目与应用」中创建并签发密钥。</p>
  <div class="grant" v-for="c in clients" :key="c.id">
   <section>
    <span><b>{{c.name}}</b> <small>#{{c.id}}{{c.active?'':'（未签发密钥）'}}</small></span>
    <div>
     <button type="button" @click="setPreset(c.id,readOnlyKeys)">全选只读</button>
     <button type="button" @click="setPreset(c.id,[])">清空</button>
    </div>
   </section>
   <div class="tools">
    <label v-for="k in toolKeys" :key="k" :title="data.tools[k]">
     <input type="checkbox" :checked="(draft.grants[String(c.id)]||[]).includes(k)" @change="toggleTool(c.id,k,$event.target.checked)">
     <span>{{k}}</span>
     <small :class="writeTools.has(k)?'warn':'good'">{{writeTools.has(k)?'写':'读'}}</small>
    </label>
   </div>
  </div>
 </div>
 <button class="primary" :disabled="busy||!draft.methods.length">保存实例</button>
</form>
<details class="full"><summary>工具说明</summary>
 <p v-for="k in toolKeys" :key="k"><code>{{k}}</code>（{{writeTools.has(k)?'写入/执行':'只读'}}）：{{data.tools[k]}}</p>
</details>
<div v-if="draft.slug" class="full">
 <small>客户端接入示例（请求头携带 Authorization: Bearer $TOKEN 或 X-API-Key / HMAC）</small>
 <pre>POST {{origin}}/mcp/{{draft.slug}}
Content-Type: application/json
MCP-Protocol-Version: 2025-11-25
Authorization: Bearer &lt;应用密钥&gt;

{"jsonrpc":"2.0","id":1,"method":"tools/list"}</pre>
</div>
</article>

<article v-if="data">
<section><b>工具调用审计</b><button @click="load">刷新</button></section>
<p v-if="!data.calls.length">近期暂无 MCP 工具调用记录</p>
<section class="line" v-for="(x,idx) in data.calls" :key="idx">
 <small>{{date(x.t)}}</small>
 <span>{{slugOf(x.instance)}} · 应用 #{{x.c}} · <code>{{x.tool}}</code></span>
 <b :class="{good:x.status===200}">{{x.status}} · {{x.ms}} ms</b>
</section>
</article>
</template>
<style scoped>
.editor .full{width:100%}
.editor input[type=number]{width:90px}
.grant{border:1px solid var(--line);border-radius:10px;padding:10px 12px;margin:10px 0}
.tools{display:flex;flex-wrap:wrap;gap:6px 12px}
.warn{color:var(--yellow,#d97706)}
code{font-family:monospace}
</style>
