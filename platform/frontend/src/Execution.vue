<script setup>
import {ref,onMounted,onUnmounted,computed} from 'vue'
import AiConfigAssist from './AiConfigAssist.vue'
const props=defineProps(['a','api'])
const p=ref(1),page=ref(1),data=ref(),detail=ref(),current=ref(),dlg=ref(),msg=ref(''),busy=ref(false),name=ref(''),secret=ref(''),clock=ref(Date.now()/1000)
const options=ref({nodes:[],action:'system',timeout:30,retries:1,parallel:2,samples:1,gap:3})
const actions={system:'运行时间与核心数',load:'系统负载',memory:'内存与交换空间',disk:'根分区容量',traffic:'网卡累计收发'}
const statuses={queued:'排队',running:'执行中',retry:'等待重试',done:'完成',failed:'失败',cancelled:'已取消',resolved:'已人工核实',unknown:'结果未知，需核实'}
const labels={local:'本机',ssh:'SSH',agent:'Agent'}
const nums=[['samples','采样次数',1,10],['gap','间隔（秒）',1,30],['timeout','每次超时（秒）',5,300],['parallel','并发节点',1,4],['retries','重试上限',0,3]]
const active=j=>['queued','running','retry'].includes(j.state)
const fmt=t=>new Date(t*1000).toLocaleString('zh-CN',{hour12:false})
const nodeName=k=>data.value?.nodes.find(n=>n.id===k)?.name||k
const usable=n=>n.enabled&&(n.kind!=='agent'||n.issued)
const status=n=>!n.enabled?'已停用':n.kind==='agent'?(!n.issued?'已撤销':!n.seen||clock.value-n.seen>15?'离线':'在线'):!n.seen?'未检查':n.healthy?'上次成功':'上次失败'
const selected=computed(()=>data.value?.jobs.find(j=>j.id===current.value))
function display(action,i,n){
 if(action==='system'&&!i)return Math.floor(n/86400)+' 天 '+Math.floor(n%86400/3600)+' 小时 '+Math.floor(n%3600/60)+' 分'
 if(action==='traffic')return (n/1073741824).toFixed(2)+' GiB'
 return n.toLocaleString()
}
let timer
async function load(){
 const project=p.value,num=page.value
 try{
  const res=await props.api('execution?p='+project+'&page='+num)
  if(project!==p.value||num!==page.value)return
  data.value=res;clock.value=Date.now()/1000
  if(current.value)await details(current.value)
 }catch(e){msg.value=e.message}
}
async function details(i){
 const r=await props.api('execution?p='+p.value+'&job='+i)
 if(current.value===i)detail.value=r
}
async function open(j){
 detail.value=null;current.value=j.id;dlg.value.showModal()
 try{await details(j.id)}catch(e){msg.value=e.message}
}
async function run(op,x={}){
 if(busy.value)return
 if(['cancel_batch','resolve','remove','disable','rotate','revoke','pause','cancel'].includes(op)&&!confirm('此操作会影响任务或执行凭据，确认继续？'))return
 busy.value=true;msg.value='';secret.value=''
 try{
  const r=await props.api('execution',{op:op==='disable'?'enable':op,p:p.value,...x})
  if(r.secret)secret.value=r.secret
  if(r.jobs){page.value=1;msg.value='已提交任务 #'+r.jobs.join('、#')}
  else msg.value='操作成功'
  name.value='';await load()
 }catch(e){msg.value=e.message}finally{busy.value=false}
}
onMounted(()=>{load();timer=setInterval(()=>{if(!document.hidden&&!busy.value)load()},4000)})
onUnmounted(()=>clearInterval(timer))
function applyAiJob(aiDraft){
 if(!aiDraft)return
 options.value={...options.value,...aiDraft}
 msg.value='AI 巡检任务草稿已填入，请核对节点与参数后点击执行'
}
</script>
<template>
<article><section><label>任务项目 <select v-model="p" :disabled="busy" @change="page=1;secret=msg='';data=null;load()"><option v-for="v in a.projects" :value="v.id">{{v.name}}</option></select></label>
<div v-if="data"><button @click="load">刷新</button><button @click="run('pause',{paused:!data.paused})">{{data.paused?'恢复全局派发':'暂停全局派发'}}</button></div></section>
<p v-if="data?.paused" class="red">全局暂停中。已停止执行中的任务，排队任务会在恢复后继续。</p>
<p role="status">{{msg}}</p>
<div v-if="secret"><b>Agent 令牌仅显示一次，保存在节点的专用凭据文件中。</b><pre>{{secret}}</pre><button @click="secret=''">隐藏</button></div></article>
<template v-if="data">
<article><section><b>选择执行节点</b><small>全局节点 · 仅管理员可派发</small></section>
<AiConfigAssist :key="p" scene="execution_job" :context="{p}" compact apply-label="填入任务参数" @apply="applyAiJob"/>
<div class="targets"><label class="target" v-for="n in data.nodes" :class="{chosen:options.nodes.includes(n.id)}">
<input type="checkbox" v-model="options.nodes" :value="n.id" :disabled="!usable(n)&&!options.nodes.includes(n.id)">
<div><b>{{n.name}}</b><p>{{labels[n.kind]}} · <span :class="{good:usable(n)&&n.healthy&&status(n)!=='离线'}">{{status(n)}}</span></p><small>{{n.seen?fmt(n.seen):'等待首次回报'}}</small></div></label></div>
<form @submit.prevent="run('submit',options)">
<label>检查动作<select v-model="options.action"><option v-for="(title,k) in actions" :value="k">{{title}}</option></select></label>
<label v-for="[key,title,min,max] in nums">{{title}}<input required type="number" v-model.number="options[key]" :min="min" :max="max"></label>
<button class="primary" :disabled="busy||!options.nodes.length||!!data.paused">执行只读检查 · {{options.nodes.length}} 个节点</button></form>
<small>每节点一次只执行一个任务。超时需覆盖整组采样，网卡收发包含虚拟接口。暂停全局派发会取消执行中的任务。</small>
</article>
<article><section><b>任务记录 · {{data.total}}</b><div><button :disabled="page===1" @click="page--;load()">上一页</button>{{page}}<button :disabled="page*30>=data.total" @click="page++;load()">下一页</button></div></section>
<p v-if="!data.jobs.length">本项目暂无任务</p>
<section class="line" v-for="j in data.jobs" :key="j.id"><div><b>#{{j.id}} · {{nodeName(j.node)}}</b><p>{{actions[j.action]}} · {{fmt(j.created)}}</p></div>
<span :class="{good:j.state==='done',red:['unknown','failed'].includes(j.state)}">{{statuses[j.state]}} · {{j.finished}}/{{j.samples}}</span>
<div><button @click="open(j)">结果与日志</button><button v-if="j.state==='unknown'" @click="run('resolve',{id:j.id})">确认已核实</button>
<button v-if="!active(j)&&actions[j.action]" @click="options={nodes:[j.node],action:j.action,timeout:j.timeout,samples:j.samples,gap:j.gap,retries:j.retries,parallel:j.parallel};msg='参数已填入上方表单，请检查后执行'">复用参数</button>
<button v-if="active(j)" @click="run('cancel',{id:j.id})">取消</button><button v-if="active(j)" @click="run('cancel_batch',{batch:j.batch})">取消整批</button></div></section></article>
<article><details><summary>节点管理与 Agent 注册</summary>
<p>执行节点在所有项目共享。停用节点或撤销令牌会取消该节点未完成的任务。更新令牌后需在节点同步更换。</p>
<form @submit.prevent="run('register',{name})"><input v-model.trim="name" maxlength="48" required placeholder="新 Agent 名称"><button>注册 Agent</button></form>
<section v-for="n in data.nodes" class="line"><b>{{n.name}}</b><div><button @click="run(n.enabled?'disable':'enable',{node:n.id,enabled:!n.enabled})">{{n.enabled?'停用':'启用'}}</button>
<template v-if="n.kind==='agent'"><button @click="run('rotate',{node:n.id})">更换令牌</button><button v-if="n.issued" @click="run('revoke',{node:n.id})">撤销令牌</button><button v-else @click="run('remove',{node:n.id})">移除已撤销节点</button></template></div></section>
</details></article>
</template>
<dialog ref="dlg" @close="current=null;detail=null"><section><b>任务 #{{current}} · {{nodeName(selected?.node)}}</b><button @click="dlg.close()">关闭</button></section>
<template v-if="selected&&detail">
<p>{{actions[selected.action]}} · {{statuses[selected.state]}} · 已尝试 {{selected.attempt}} 次</p>
<p>批次 {{selected.batch}} · 超时 {{selected.timeout}} 秒 · 最多重试 {{selected.retries}} 次</p>
<div v-for="s in detail.samples" class="line"><small>{{fmt(s.t)}}</small>
<section v-for="(v,i) in s.values"><span>{{data.fields[selected.action][i]}}</span><b>{{display(selected.action,i,v)}}</b></section></div>
<b>执行日志</b><section v-for="line in detail.history"><small>{{fmt(line.t)}}</small>{{line.detail}}</section>
</template></dialog>
</template>
<style scoped>
.targets{display:grid;gap:10px;grid-template-columns:repeat(auto-fit,minmax(min(182px,100%),1fr))}
.targets .target{margin:0;border:1px solid var(--line);border-radius:12px;padding:13px;gap:10px;cursor:pointer;overflow-wrap:anywhere}
.targets .chosen{border-color:var(--blue);background:var(--th-bg)}
p{margin:6px 0;font-size:13px}
form label{flex-direction:column;align-items:start}
input[type=number]{width:96px}
.red{color:#db5340}
dialog{width:min(92vw,570px);max-height:85dvh;overflow:auto;border:1px solid var(--line);border-radius:15px;color:var(--text);background:var(--surface);padding:20px}
dialog::backdrop{background:#10203970}
pre{overflow-wrap:anywhere}
summary{cursor:pointer;font-weight:bold}
</style>
