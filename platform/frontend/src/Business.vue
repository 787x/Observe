<script setup>
import {request} from './request'
import {ref,computed,onMounted,watch} from 'vue'
import AiConfigAssist from './AiConfigAssist.vue'
const {a,api}=defineProps(['a','api'])
const p=ref(1),data=ref(),name=ref(''),c=ref(),view=ref('table'),err=ref(''),res=ref({items:[]}),page=ref(1),field=ref(''),value=ref(''),form=ref(),newName=ref(''),cols=ref([{name:'',type:'text'}]),policy=ref({}),cloud=ref({}),role=ref('off'),loading=ref(false)
const filePage=ref(1)
const mib=n=>((n||0)/1048576).toFixed(2)
const clients=computed(()=>a.clients.filter(x=>x.p===p.value))
const table=computed(()=>data.value?.tables.find(t=>t.name===name.value))
const stores={ecs:'ECS 本地',nas:'远端 NAS',s3:'Amazon S3'}
const states={ready:'已同步',staged:'已暂存',retry:'待补传',expired:'到期待清理',damaged:'无可用副本'}
const date=t=>t?new Date(t*1000).toLocaleString():'长期'
function settings(){
 const cfg=data.value?.buckets[c.value]
 policy.value=cfg?{...cfg}:{primary:'nas',mode:'stage',replica:'',fallback:'ecs',quota:256,stage:64,days:0,cache:0,enabled:false}
 role.value=data.value?.roles.find(r=>r.name===name.value&&r.c===c.value)?.role||'off'
}
async function guard(fn){
 if(loading.value)return
 loading.value=true;err.value=''
 try{await fn()}catch(e){err.value=e.message}finally{loading.value=false}
}
const post=(op,x={})=>api('business',{op,p:p.value,name:name.value,c:c.value,...x})
async function list(){
 if(!table.value){res.value={items:[]};return}
 res.value=await post('list',{field:field.value,value:value.value,page:page.value,limit:10})
}
async function reset(){
 form.value=null;page.value=1;field.value=value.value='';settings();await list()
}
async function load(){
 data.value=await api('business?p='+p.value+'&page='+filePage.value)
 if(!table.value)name.value=data.value.tables[0]?.name||''
 if(!clients.value.some(i=>i.id===c.value))c.value=clients.value[0]?.id
 await reset()
}
onMounted(()=>guard(load))
function create(){
 guard(async()=>{
  const fields=Object.fromEntries(cols.value.map(x=>[x.name,x.type]))
  if(cols.value.length!==Object.keys(fields).length)throw Error('字段名重复')
  await post('create',{name:newName.value,fields})
  name.value=newName.value;newName.value='';cols.value=[{name:'',type:'text'}];await load()
 })
}
function edit(item){
 form.value=item?{id:item.id,body:{...item.body}}:{body:Object.fromEntries(Object.entries(table.value.fields).map(([k,t])=>[k,t==='bool'?false:'']))}
}
function save(op,x){
 if(op==='delete'&&!confirm('确认删除这一行？'))return
 if(op==='bucket'&&policy.value.days&&!confirm('仅新上传的文件会在指定天数后自动删除，确认保存？'))return
 guard(async()=>{
  await post(op,x)
  if(op==='s3')cloud.value={}
  if(['edit','delete','add'].includes(op)){form.value=null;await list()}else await load()
  err.value='操作成功'
 })
}
async function download(o){
 await guard(async()=>{
  const r=await request('object/'+encodeURIComponent(o.id))
  if(!r.ok)throw Error('下载失败，请检查存储连接及副本完整性')
  const a=document.createElement('a');a.href=URL.createObjectURL(await r.blob());a.download=o.id+'.bin';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000)
 })
}
function applyAiTable(aiDraft){
 if(!aiDraft)return
 if(aiDraft.name)newName.value=aiDraft.name
 if(Array.isArray(aiDraft.cols)&&aiDraft.cols.length){
  cols.value=aiDraft.cols.map(x=>({name:x.name,type:x.type||'text'}))
 }
 err.value='AI 数据表草稿已填入，请核对字段后点击「创建并生成 API」'
}
function applyAiBucket(aiDraft){
 if(!aiDraft)return
 policy.value={...policy.value,...aiDraft}
 err.value='AI 存储策略草稿已填入，请核对参数后点击「保存策略」'
}
</script>
<template>
<article><section><select v-model="p" :disabled="loading" @change="filePage=1;data=null;guard(load)"><option v-for="project in a.projects" :value="project.id">{{project.name}}</option></select>
<div><button :class="{primary:view==='table'}" @click="view='table'">数据表</button><button :class="{primary:view==='files'}" @click="view='files'">文件存储</button><button @click="guard(load)">刷新</button></div></section>
<section><label>应用 <select v-if="clients.length" v-model="c" @change="settings"><option v-for="client in clients" :value="client.id">{{client.name}} · #{{client.id}}</option></select><small v-else>请先在「项目与应用」添加调用方</small></label>
<small>项目 #{{p}} · {{data?.tables.length||0}} 张表</small></section>
<p role="status">{{loading?'正在处理…':err}}</p></article>
<template v-if="data">
<template v-if="view==='table'">
<article><details><summary>新建数据表</summary>
<AiConfigAssist :key="p" scene="business_table" :context="{p}" compact apply-label="填入表结构" @apply="applyAiTable"/>
<form @submit.prevent="create"><input required pattern="[a-z][a-z0-9_]{0,39}" v-model="newName" placeholder="表名，如 readings">
<div class="stretch" v-for="(col,i) in cols"><input v-model="col.name" required pattern="[a-z][a-z0-9_]{0,39}" placeholder="字段名">
<select v-model="col.type"><option value="text">文本</option><option value="number">数值</option><option value="bool">布尔值</option></select>
<button type="button" v-if="cols.length>1" @click="cols.splice(i,1)">移除</button></div>
<button type="button" v-if="cols.length<32" @click="cols.push({name:'',type:'text'})">添加字段</button><button class="primary">创建并生成 API</button></form>
<p>名称以小写字母开头，可含数字及下划线，最长 40 位。字段保留名为 id、created。</p></details>
<template v-if="table">
<section><select v-model="name" @change="guard(reset)"><option v-for="t in data.tables" :value="t.name">{{t.name}}</option></select>
<b>{{res.total}} 条记录</b><button class="primary" @click="edit()">新增记录</button></section>
<form @submit.prevent="page=1;guard(list)"><select v-model="field"><option value="">全部字段</option><option v-for="(_,k) in table.fields">{{k}}</option></select><input v-if="field" v-model="value" placeholder="精确匹配"><button>筛选</button></form>
<form v-if="form" @submit.prevent="save(form.id?'edit':'add',form)">
<label v-for="(t,k) in table.fields">{{k}}<input v-if="t==='bool'" type="checkbox" v-model="form.body[k]"><input v-else-if="t==='number'" type="number" step="any" required v-model.number="form.body[k]"><input v-else required maxlength="2000" v-model="form.body[k]"></label>
<button class="primary">保存记录</button><button type="button" @click="form=null">取消</button></form>
<div class="scroll"><table><thead><tr><th>ID</th><th v-for="(t,k) in table.fields">{{k}} · {{t}}</th><th>创建时间</th><th>操作</th></tr></thead>
<tbody><tr v-for="item in res.items"><td>{{item.id}}</td><td v-for="(_,k) in table.fields">{{item.body[k]}}</td><td>{{date(item.created)}}</td><td><button @click="edit(item)">编辑</button><button @click="save('delete',{id:item.id})">删除</button></td></tr></tbody></table></div>
<section><button :disabled="page===1" @click="page--;guard(list)">上一页</button><small>第 {{page}} 页</small><button :disabled="page*10>=res.total" @click="page++;guard(list)">下一页</button></section>
<section v-if="c"><label>当前应用对本表 <select v-model="role"><option value="off">禁止访问</option><option value="reader">只读</option><option value="writer">仅追加</option><option value="editor">增删改查</option></select></label><button @click="save('role',{role})">保存权限</button></section>
<details><summary>接口说明</summary>
<pre>/api/v1/{{p}}/tables/{{name}}</pre>
<p>GET 支持 page、limit、field 和 value 参数。POST 提交 JSON，须包含全部字段。路径末尾加 /记录编号，可用 GET、PATCH、DELETE。设备令牌仅允许追加，OAuth 仅允许读取。</p></details>
</template></article></template>
<template v-else>
<article><section><b>存储目标</b><small>ECS 本地 · NAS 独立密钥 · S3 {{data.s3?'已配置':'未配置'}}</small></section>
<p>NAS 对象存储（需配置 SSH）</p>
<details><summary>配置全局 Amazon S3</summary>
<form @submit.prevent="save('s3',cloud)">
<input required v-model="cloud.bucket" placeholder="Bucket"><input required v-model="cloud.region" placeholder="Region"><input required v-model="cloud.access" placeholder="Access Key ID"><input required type="password" autocomplete="new-password" v-model="cloud.secret" placeholder="Secret Access Key"><button>保存</button></form>
<p>使用专用账号，仅授权 observe/ 前缀。已有 S3 文件时不能更换存储桶。</p></details></article>
<article v-if="c"><section><b>应用 #{{c}} · 上传策略</b><label><input type="checkbox" v-model="policy.enabled">启用文件 API</label></section>
<AiConfigAssist :key="p+'-'+c" scene="business_bucket" :context="{p,c}" compact apply-label="填入存储策略" @apply="applyAiBucket"/>
<p>已用 {{mib(data.usage[c]?.used)}} MiB · 暂存 {{mib(data.usage[c]?.staged)}} MiB · 缓存 {{mib(data.usage[c]?.cached)}} MiB · 共 {{data.usage[c]?.count||0}} 个文件</p>
<progress v-if="data.buckets[c]" :max="data.buckets[c].quota*1048576" :value="data.usage[c]?.used||0"/>
<form @submit.prevent="save('bucket',policy)">
<label>主存储 <select v-model="policy.primary"><option v-for="(s,k) in stores" :value="k">{{s}}</option></select></label>
<label>副本 <select v-model="policy.replica"><option value="">不复制</option><option v-for="(s,k) in stores" :disabled="k===policy.primary" :value="k">{{s}}</option></select></label>
<label>主存储离线 <select v-model="policy.mode"><option value="stage">限额暂存后补传</option><option value="fallback">写入备用后补传</option><option value="reject">拒绝上传</option></select></label>
<label v-if="policy.mode==='fallback'">备用 <select v-model="policy.fallback"><option v-for="(s,k) in stores" :disabled="k===policy.primary" :value="k">{{s}}</option></select></label>
<label v-for="[k,title,max] in [['quota','容量 MiB',2048],['stage','暂存 MiB',512],['cache','缓存分钟',1440],['days','保留天数',3650]]">{{title}} <input style="width:88px" required type="number" :min="k==='quota'?1:0" :max="max" v-model.number="policy[k]"></label>
<button class="primary">保存策略</button></form>
<p>保留 0 天表示长期保存，缓存 0 分钟表示关闭。副本与保留期仅对新文件生效。</p>
<pre>POST /api/v1/{{p}}/files
Content-Type: application/octet-stream</pre>
<p>单次最多 8 MiB。GET 同一路径列出本应用最近 100 个对象，追加 /对象编号 可下载。</p></article>
<article><b>项目文件 · 第 {{filePage}} 页</b><button :disabled="filePage===1||loading" @click="filePage--;guard(load)">上一页</button><button :disabled="loading||Object.values(data.usage).reduce((n,u)=>n+u.count,0)<=filePage*100" @click="filePage++;guard(load)">下一页</button><p v-if="!data.objects.length">暂无文件</p>
<details v-for="o in data.objects" :key="o.id"><summary>{{states[o.state]}} · #{{o.c}} · {{o.size}} B · {{date(o.t)}}</summary>
<pre>{{o.id}}
SHA-256 {{o.sha}}</pre>
<p>副本 {{JSON.parse(o.copies).join(' / ')||'暂存'}} · 失败 {{o.tries}} 次 · 到期 {{date(o.expires)}}</p>
<button @click="download(o)">下载并校验</button><button v-if="o.state!=='ready'" @click="save('sync',{id:o.id})">重试同步</button></details></article>
</template></template>
</template>
<style scoped>
.scroll{overflow:auto;margin-top:18px}
table{width:100%;font-size:13px;text-align:left}
th,td{min-width:90px;max-width:220px;white-space:normal;overflow-wrap:anywhere;padding:10px;border-bottom:1px solid var(--line)}
details{padding:10px 0;overflow-wrap:anywhere}
summary{cursor:pointer;font-weight:600}
.stretch{width:100%;display:flex;gap:6px;flex-wrap:wrap}
pre{overflow-wrap:anywhere}
</style>
