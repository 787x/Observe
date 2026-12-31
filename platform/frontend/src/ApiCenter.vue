<script setup>
import Grants from './Grants.vue'
import AiConfigAssist from './AiConfigAssist.vue'
import {ref,onMounted} from 'vue'
const props=defineProps(['api','a']), db=ref(), p=ref(1), d=ref(), msg=ref(''), result=ref(''), filter=ref(''), origin=location.origin
const labels={missing:"缺测",scheduled_off:"计划关机",devices:'设备状态',links:'链路质量',summary:'设备汇总',id:'标识',online:'在线',paused:'暂停',sample:'采样时间',cpu:'CPU',ram:'内存',disk:'磁盘',temperature:'温度',rx:'接收',tx:'发送',avg:'平均延迟',loss:'丢包率',count:'发送次数',received:'收到次数',total:'设备总数'}
const editorVersion=ref(0)
function edit(r){
 editorVersion.value++
 d.value=r?{...r,fields:JSON.parse(r.fields),clients:JSON.parse(r.clients),active:!!r.active}:{p:p.value,slug:'',fields:['id','online'],clients:[],source:'devices',rpm:60,active:false}
 d.value.options={aliases:{},ids:[],anonymous:false,...JSON.parse(r?.options||"{}")}
 result.value=filter.value=msg.value=''
}
async function refresh(){
 try{db.value=await props.api('catalog')}catch(e){msg.value=e.message}
}
onMounted(refresh)
async function run(op,r){
 if(op==='save'&&r.options.anonymous&&!confirm('任何人均可读取勾选的公开资源，确认继续？'))return
 if(['delete','rollback'].includes(op)&&!confirm(op==='delete'?'永久删除接口及历史版本？':'恢复上一版字段、授权和发布状态？'))return
 try{
 const data=await props.api('catalog',{...r,op,filter:filter.value})
 if(op==='preview'){result.value=JSON.stringify(data,null,2);return}
 d.value=null;msg.value='操作成功';await refresh()
 }catch(e){msg.value=e.message+' 请检查名称、授权和版本。'}
}
function applyAiRoute(aiDraft){
 if(!d.value||!aiDraft)return
 if(!d.value.id && aiDraft.slug)d.value.slug=aiDraft.slug
 if(aiDraft.source)d.value.source=aiDraft.source
 if(Array.isArray(aiDraft.fields))d.value.fields=[...aiDraft.fields]
 if(Array.isArray(aiDraft.clients))d.value.clients=[...aiDraft.clients]
 if(aiDraft.rpm!=null)d.value.rpm=aiDraft.rpm
 if(typeof aiDraft.active==='boolean')d.value.active=aiDraft.active
 if(aiDraft.options)d.value.options={aliases:{},ids:[],anonymous:false,...aiDraft.options}
 msg.value='AI 接口草稿已填入表单，请核对字段与权限后保存版本'
}
</script>
<template>
<article><section><b>查询接口</b><select v-model="p" @change="d=null"><option v-for="x in a.projects" :value="x.id">{{x.name}}</option></select><button class="primary" @click="edit()">新增接口</button></section>
<p>预置状态查询 GET /api/v1/status?project={{p}} · 在「项目与应用」中勾选状态只读并签发密钥。</p>
<p role="status">{{msg}}</p>
<template v-if="db">
<section class="line" v-for="r in db.routes.filter(x=>x.p===p)" :key="r.id"><b>{{r.slug}}</b><small :class="{good:r.active}">{{r.active?'已发布':'已停用'}} · v{{r.version}} · {{r.rpm}} 次/分钟</small>
<div><button @click="edit(r)">配置与测试</button><button v-if="r.version>1" @click="run('rollback',r)">回退</button><button v-if="!r.active" @click="run('delete',r)">删除</button></div></section>
</template></article>
<Grants v-if="db" :db="db" :p="p" :a="a" :api="api"/>
<article v-if="d&&db" class="editor">
<section><b>{{d.id?'修改接口':'新增接口'}}</b><button @click="d=null">关闭</button></section>
<AiConfigAssist :key="editorVersion" scene="api_route" :context="{p}" apply-label="应用到接口表单" @apply="applyAiRoute"/>
<form @submit.prevent="run('save',d)">
<label>路径名 <input required pattern="[a-z][a-z0-9\-]{0,47}" placeholder="如 home-health" :disabled="!!d.id" v-model="d.slug"></label>
<label>数据来源 <select v-model="d.source" @change="d.fields=[];d.options={aliases:{},anonymous:false,ids:[]}"><option v-for="(_,k) in db.fields" :value="k">{{labels[k]||k}}</option></select></label>
<p>返回字段 · 预览使用全局数据，正式调用受应用授权限制</p>
<label v-for="k in db.fields[d.source]"><input type="checkbox" v-model="d.fields" :value="k">{{labels[k]||k}}</label>
<details style="width:100%"><summary>自定义返回字段名</summary><label v-for="k in d.fields">{{k}}<input :placeholder="k" :value="d.options.aliases[k]" @input="e=>{if(e.target.value)d.options.aliases[k]=e.target.value;else delete d.options.aliases[k]}"></label></details>
<label><input type="checkbox" v-model="d.options.anonymous">允许匿名读取（默认关闭）</label>
<div v-if="d.options.anonymous">公开资源<label v-for="(item,k) in (d.source==='links'?a.links:a.data)"><input type="checkbox" v-model="d.options.ids" :value="k">{{item.name}}</label></div>
<p>允许调用的应用 · 如列表为空，请先在「项目与应用」中创建。</p>
<label v-for="c in a.clients.filter(x=>x.p===p)"><input type="checkbox" v-model="d.clients" :value="c.id">{{c.name}}{{c.active?'':'（无密钥）'}}</label>
<hr><label>每应用每分钟 <input type="number" required min="1" :max="db.max_rpm || 600" v-model.number="d.rpm"></label>
<label><input type="checkbox" v-model="d.active">发布</label>
<button class="primary" :disabled="!d.fields.length">保存版本</button></form>
<template v-if="d.id"><h3>调用示例 · 可选参数 ?id=标识</h3>
<pre>curl -H "Authorization: Bearer $TOKEN" "{{origin}}/api/v1/{{p}}/{{d.slug}}"</pre>
<p>也可使用 X-API-Key 请求头。管理员预览读取已保存版本，跳过应用授权和限流。</p>
<input placeholder="可选标识" v-model="filter"><button @click="run('preview',d)">预览响应</button><pre>{{result}}</pre></template>
</article>
<article v-if="db"><section><b>调用记录</b><button @click="refresh">刷新</button></section>
<p v-if="!db.calls.some(x=>x.p===p)">近期暂无调用</p>
<section class="line" v-for="x in db.calls.filter(x=>x.p===p)"><small>{{new Date(x.t*1000).toLocaleString()}}</small><span>{{db.routes.find(r=>r.id===x.route)?.slug||(x.route?'#'+x.route:'预置或未知路径')}} · {{x.client?'应用 #'+x.client:'匿名或认证失败'}}</span><b :class="{good:x.status===200}">{{x.status}} · {{x.ms}} ms</b></section></article>
</template>
<style scoped>
.editor label{display:inline-flex;align-items:center;gap:6px;margin:6px 12px 6px 0;max-width:100%}
.editor input[type=checkbox]{width:16px;height:16px}
.editor input[type=number]{width:85px}
.editor pre{white-space:pre-wrap;overflow-wrap:anywhere;max-height:330px;overflow:auto}
.editor hr{opacity:.2}
</style>
