<script setup>
import {ref,computed,onMounted,onUnmounted} from 'vue'
import AiConfigAssist from './AiConfigAssist.vue'
const props=defineProps(['a','api'])
const p=ref(1),data=ref(),draft=ref(),busy=ref(false),msg=ref(''),detail=ref(),run=ref(),dialog=ref(),drag=ref(-1),actor=ref('trigger')
const kinds={check:'节点检查',condition:'条件分支',approval:'人工审批',http:'HTTP 健康检查',python:'算术表达式',script:'Python 脚本',deploy:'发布计算服务',release:'测试版本标记',notify:'站内通知'}
const actions={system:'系统信息',memory:'内存',disk:'根分区',load:'负载',traffic:'累计流量'}
const modes={manual:'手动 / API',event:'GitHub 事件',timer:'定时间隔'}
const states={ready:'执行中',job:'等待节点',approval:'待审批',done:'已完成',failed:'失败',denied:'已拒绝',cancelled:'已取消',rolled_back:'已回滚',blocked:'授权失效'}
const cfg=computed(()=>draft.value?.config)
const clients=computed(()=>props.a.clients.filter(c=>c.p===p.value))
const date=t=>new Date(t*1000).toLocaleString('zh-CN',{hour12:false})
const active=r=>['ready','job','approval'].includes(r.state)
const title=id=>data.value?.flows.find(x=>x.id===id)?.name
const cap=s=>s.kind==='check'?'check:'+s.node+':'+s.action:s.kind==='http'?'http:'+s.target:s.kind
const permissions=computed(()=>Array.from(new Map((cfg.value?.steps||[]).map(s=>[cap(s),describe(s)])).entries()))
const node=id=>data.value.nodes.find(n=>n.id===id)?.name||'节点已停用'
const describe=s=>s.kind==='check'?node(s.node)+' · '+actions[s.action]:s.kind==='http'?(s.target==='console'?'控制台':'心跳服务'):kinds[s.kind]
const who=r=>r.actor==='admin'?'管理员':r.actor==='trigger'?'自动触发':('应用 #'+r.actor.slice(4))
let timer
async function load(){
 const project=p.value
 try{const x=await props.api('flows?p='+project);if(project===p.value)data.value=x}catch(e){msg.value=e.message}
}
onMounted(()=>{load();timer=setInterval(()=>{if(!document.hidden&&!busy.value)load()},5000)})
onUnmounted(()=>clearInterval(timer))
const editorVersion=ref(0)
function edit(w){
 editorVersion.value++
 actor.value='trigger';msg.value=''
 draft.value=w?JSON.parse(JSON.stringify(w)):{name:'',config:{mode:'manual',minutes:60,sub:'',topic:'release',steps:[],grants:{}}}
 if(!w){add('check');add('approval');add('http');add('notify')}
}
function add(k){
 const defaults={script:{source:'result = 0\nfor i in range(5):\n    result += x + i'},deploy:{source:'result = x * 2',probe:3,expected:6},check:{node:'ecs',action:'system',field:0},python:{expr:'x / 3600'},http:{target:'heartbeat'},condition:{op:'gt',limit:0,otherwise:-1},approval:{text:'核实上一步结果后继续'},release:{text:'test-v1'},notify:{text:'执行完成，结果为 {x}'}}
 if(k==='deploy'&&cfg.value.steps.at(-1)?.kind!=='approval')cfg.value.steps.push({kind:'approval',text:'确认发布计算服务'})
 cfg.value.steps.push({kind:k,...defaults[k]})
}
function move(i,j){
 const a=cfg.value.steps
 if(i>=0&&j>=0&&j<a.length)a.splice(j,0,a.splice(i,1)[0])
 drag.value=-1
}
function grant(k,checked){
 const g=cfg.value.grants
 const items=new Set(g[actor.value]||[])
 if(checked)items.add(k);else items.delete(k)
 g[actor.value]=[...items]
}
async function send(op,x={}){
 if(busy.value)return
 if(['revert_service','offline','bypass','restore','remove','cancel','approve','deny'].includes(op)&&!confirm(op==='bypass'?'此设置影响所有项目新到达的审批步骤，已有待审批任务仍需处理。确认修改？':'确认执行此操作？'))return
 if(op==='save'&&x.id&&!confirm('发布新版本会停止旧版未完成的执行。保存后需重新启用。请确认条件跳转编号和权限。'))return
 if(op==='save'){
  const caps=new Set(permissions.value.map(v=>v[0]))
  for(const key of Object.keys(x.config.grants)){
   if(key!=='trigger'&&!clients.value.some(c=>'app:'+c.id===key))delete x.config.grants[key]
   else x.config.grants[key]=x.config.grants[key].filter(s=>caps.has(s))
  }
 }
 busy.value=true;msg.value=''
 try{
  await props.api('flows',{...x,p:p.value,op})
  if(op==='save')draft.value=null
  if(dialog.value?.open)dialog.value.close()
  msg.value=op==='save'?'版本已保存，请检查后启用':'操作成功'
  await load()
 }catch(e){msg.value=op==='enable'?'无法启用，请检查触发器授权及项目配置':e.message}
 finally{busy.value=false}
}
async function show(r){
 try{detail.value=await props.api('flows?p='+p.value+'&run='+r.id);run.value=r;dialog.value.showModal()}catch(e){msg.value=e.message}
}
function applyAiWorkflow(aiDraft){
 if(!draft.value||!aiDraft)return
 if(aiDraft.name)draft.value.name=aiDraft.name
 if(aiDraft.config)draft.value.config=JSON.parse(JSON.stringify(aiDraft.config))
 msg.value='AI 工作流草稿已填入表单，请核对步骤与权限后再保存'
}
</script>
<template>
<article><section><label>项目<select :disabled="busy||!!draft" v-model="p" @change="data=null;load()"><option v-for="x in a.projects" :value="x.id">{{x.name}}</option></select></label><button @click="load">刷新</button><button class="primary" v-if="data&&!draft" @click="edit()">新建工作流</button></section>
<p role="status">{{msg}}</p>
<template v-if="data"><p v-if="data.paused" class="warn">执行中心已全局暂停，恢复后继续处理。</p>
<section><span :class="data.bypass?'warn':'good'">{{data.bypass?'全局免审批 · 仍校验权限':'按流程设置审批'}}</span><button @click="send('bypass',{enabled:!data.bypass})">{{data.bypass?'恢复审批':'开启全局免审批'}}</button></section></template>
</article>
<template v-if="data">
<article v-if="draft">
<section><b>{{draft.id?'编辑 v'+draft.version:'新工作流'}}</b><button @click="draft=null">放弃编辑</button></section>
<AiConfigAssist :key="editorVersion" scene="workflow" :context="{p}" apply-label="应用到工作流表单" @apply="applyAiWorkflow"/>
<section><input maxlength="60" placeholder="工作流名称" v-model.trim="draft.name"><select v-model="cfg.mode" @change="cfg.grants.trigger=[]"><option v-for="(name,key) in modes" :value="key">{{name}}</option></select></section>
<label v-if="cfg.mode==='timer'">每隔 <input type="number" min="1" max="43200" v-model.number="cfg.minutes"> 分钟</label>
<section v-if="cfg.mode==='event'"><select v-model="cfg.sub" @change="cfg.grants.trigger=[]"><option value="">选择已配置的订阅</option><option v-for="s in data.subs" :value="s.id">{{s.repo}}</option></select><input placeholder="如 release" @input="cfg.grants.trigger=[]" v-model.trim="cfg.topic"></section>
<p>点击添加步骤。拖动序号或使用上下箭头排序。x 表示上一步的数值，初始为 0。</p>
<div class="palette"><button v-for="(label,key) in kinds" @click="add(key)" :disabled="cfg.steps.length>=30">＋ {{label}}</button></div>
<div class="chain">
<div class="step" v-for="(s,i) in cfg.steps" :key="i" @dragover.prevent @drop.prevent="move(drag,i)">
<section><b draggable="true" @dragstart="drag=i" @dragend="drag=-1">{{i+1}} · {{kinds[s.kind]}}</b><div><button @click="move(i,i-1)">↑</button><button @click="move(i,i+1)">↓</button><button @click="cfg.steps.splice(i,1)">移除</button></div></section>
<template v-if="s.kind==='check'">
<select v-model="s.node"><option v-for="n in data.nodes" :value="n.id">{{n.name}}</option></select>
<select v-model="s.action" @change="s.field=0"><option v-for="(v,k) in actions" :value="k">{{v}}</option></select>
<select v-model="s.field"><option v-for="(v,k) in data.fields[s.action]" :value="k">{{v}}</option></select></template>
<template v-else-if="s.kind==='condition'">x <select v-model="s.op"><option v-for="(v,k) in {gt:'>',lt:'<',eq:'=',ge:'≥',le:'≤'}" :value="k">{{v}}</option></select>
<input type="number" v-model.number="s.limit"><label>不满足时<select v-model="s.otherwise"><option :value="-1">失败并回滚标记</option><option :value="0">结束</option><option v-for="(_,j) in cfg.steps.slice(i+1)" :value="i+j+2">跳到第 {{i+j+2}} 步</option></select></label></template>
<template v-else-if="s.kind==='http'"><select v-model="s.target"><option value="heartbeat">GET · 本机心跳服务</option><option value="console">GET · 公网控制台</option></select><small>非 2xx 时中止，成功时输出状态码。</small></template>
<template v-else-if="['script','deploy'].includes(s.kind)">
<textarea rows="6" spellcheck="false" v-model="s.source" maxlength="4096"></textarea>
<small>输入 x，输出 result。可用变量、if、for、range、列表、sum、sqrt 等。禁止导入、文件及网络。</small>
<template v-if="s.kind==='deploy'"><label>验收输入<input type="number" v-model.number="s.probe"></label><label>预期结果<input type="number" v-model.number="s.expected"></label>
<small>前一步必须为审批。仅在 ECS 本机发布 HTTP 计算接口，检查失败自动恢复旧版。</small></template></template>
<template v-else-if="s.kind==='python'"><input v-model="s.expr"><small>仅支持 x、数字、括号及 + − * / % 算术运算。</small></template>
<template v-else><input v-model="s.text" maxlength="160"><small v-if="s.kind==='release'">仅更新此工作流的测试标记。失败时恢复原值，不改动服务器部署。</small></template>
</div></div>
<b>调用方授权</b><p>管理员可手动运行。自动触发和应用调用必须获得全部步骤的授权。更换触发来源时请重新检查权限。</p>
<select v-model="actor"><option value="trigger">本版本的自动触发器</option><option v-for="c in clients" :value="'app:'+c.id">{{c.name}} · #{{c.id}}</option></select>
<div><label v-for="[key,label] in permissions"><input type="checkbox" :checked="cfg.grants[actor]?.includes(key)" @change="grant(key,$event.target.checked)">{{label}}</label></div>
<section><small>保存后保持停用。重新排序后请确认分支目标。</small><button class="primary" :disabled="busy||!draft.name||!cfg.steps.length" @click="send('save',draft)">保存新版本</button></section>
</article>
<template v-else>
<article><b>工作流 · {{data.flows.length}}</b><p v-if="!data.flows.length">暂无流程。新建后可从节点检查、审批和健康检查开始。</p>
<div v-for="w in data.flows" class="line"><section><b>#{{w.id}} {{w.name}} · v{{w.version}}</b><span :class="{good:w.enabled}">{{w.enabled?'已启用':'已停用'}} · {{modes[w.config.mode]}}</span></section>
<p>{{w.config.steps.map(describe).join(' → ')}}</p>
<div v-if="w.active||w.prior" class="line"><b>{{w.active?'计算服务 v'+w.active:'已下线'}}</b>
<pre v-if="w.active">http://127.0.0.1:13142/compute/{{w.id}}?x=3</pre>
<button :disabled="!!w.owner" v-if="w.prior" @click="send('revert_service',{id:w.id})">切换至 v{{w.prior}}</button><button v-if="w.active" :disabled="!!w.owner" @click="send('offline',{id:w.id})">下线计算服务</button></div>
<small v-if="w.tag">测试版本 {{w.tag}}</small><small v-if="w.enabled&&w.config.mode==='timer'">下次 {{date(w.due)}}</small>
<div><button @click="edit(w)">编辑</button><button @click="send('enable',{id:w.id,enabled:!w.enabled})">{{w.enabled?'停用并取消未完成任务':'启用'}}</button>
<button class="primary" v-if="w.enabled" :disabled="busy||data.paused" @click="send('run',{id:w.id})">立即运行</button>
<button v-if="w.version>1" @click="send('restore',{id:w.id,version:w.version})">恢复上一版</button>
<button v-if="!w.enabled&&!w.has_runs" @click="send('remove',{id:w.id})">移除未运行流程</button></div></div></article>
<article><b>审批与运行记录</b><p v-if="!data.runs.length">暂无执行记录</p>
<section v-for="r in data.runs" class="line"><div><b>#{{r.id}} · {{r.name}} v{{r.v}}</b><p>{{who(r)}} · {{date(r.created)}}</p></div>
<span :class="r.state==='done'?'good':r.state==='approval'?'warn':''">{{states[r.state]}}</span><button @click="show(r)">{{r.state==='approval'?'查看并审批':'查看日志'}}</button></section></article>
<article><b>工作流通知</b><section v-for="m in data.messages" class="line"><b>{{m.name}} · #{{m.run}}</b><span>{{m.body}}</span><small>{{date(m.t)}}</small></section></article>
</template></template>
<dialog ref="dialog"><section><b>{{title(run?.flow)}} · #{{run?.id}}</b><button @click="dialog.close()">关闭</button></section>
<template v-if="detail&&run"><p>{{who(run)}} · {{states[run.state]}} · 当前数值 {{run.value}}</p>
<div v-for="(s,i) in detail.steps" class="log" :class="{warn:i===run.pc}">{{i+1}} · {{describe(s)}} {{s.text||s.expr||''}}<pre v-if="s.source">{{s.source}}</pre><small v-if="s.kind==='deploy'">{{s.probe}} → {{s.expected}}</small><small v-if="s.kind==='condition'">x {{s.op}} {{s.limit}} · 不满足时 {{s.otherwise===-1?'失败':s.otherwise===0?'结束':'跳到 '+s.otherwise}}</small></div>
<section v-for="l in detail.logs" class="line"><small>{{date(l.t)}}</small>{{l.note}}</section>
<template v-if="run.state==='approval'"><button class="primary" @click="send('approve',{id:run.flow,run:run.id})">批准继续</button><button @click="send('deny',{id:run.flow,run:run.id})">拒绝</button></template>
<button v-else-if="active(run)" @click="send('cancel',{id:run.flow,run:run.id})">取消执行</button></template>
</dialog>
</template>
<style scoped>
textarea{width:100%;padding:10px;border:1px solid var(--line);background:var(--th-bg);color:var(--text);font:14px/1.5 monospace;border-radius:8px}pre{overflow-wrap:anywhere}
article,dialog{overflow-wrap:anywhere}
.palette{padding:8px;background:var(--th-bg);border-radius:10px}
.chain{margin:16px 0;padding-left:16px;border-left:2px solid var(--line)}
.step{position:relative;border:1px solid var(--line);padding:6px 14px 14px;border-radius:12px;margin-bottom:14px}
.step:before{content:'';position:absolute;top:30px;left:-23px;width:10px;height:10px;background:var(--blue);border-radius:50%}
.step b{cursor:grab}
select,input{max-width:100%;margin:3px 0}
input[type=number]{width:100px}
small{display:block;margin:6px 0}
.warn{color:#bd7511;font-weight:600}
dialog{width:min(92vw,560px);max-height:85dvh;overflow:auto;background:var(--surface);color:var(--text);border:1px solid var(--line);border-radius:16px;padding:18px}
dialog::backdrop{background:#10203970}
.log{margin:8px 0}
</style>
