<script setup>
import {ref,computed,watch} from 'vue'
const props=defineProps(['a','db','p','api']),id=ref(),cfg=ref(),note=ref(''),secret=ref('')
const clients=computed(()=>props.a.clients.filter(c=>c.p===props.p))
function reset(){
 secret.value=note.value=''
 cfg.value=JSON.parse(JSON.stringify(props.db.permissions[id.value]||null))
}
watch(()=>props.p,()=>{id.value=clients.value[0]?.id;reset()},{immediate:true})
watch(id,reset)
watch(clients,()=>{if(!clients.value.some(c=>c.id===id.value))id.value=clients.value[0]?.id})
async function send(op,route){
 if(['save','clear'].includes(op)&&!confirm('此次操作将撤销当前应用的设备令牌、签名密钥、OAuth 令牌和临时链接，确认继续？'))return
 if(op==='device_read'&&!confirm('将立即对现有设备令牌'+(route?'开放':'关闭')+'已保存资源范围的监控读取权限。未保存的更改将丢弃。'))return
 try{
 secret.value=''
 const clientId=id.value
 let r=await props.api('access',op==='device_read'?{op,id:id.value,read:route}:{...cfg.value,id:id.value,op,route})
 if(r.config)props.db.permissions[clientId]=r.config
 if(id.value!==clientId)return
 if(r.config)reset()
 if(op==='save')props.db.permissions[id.value]=JSON.parse(JSON.stringify(cfg.value))
 secret.value=r.secret||'';note.value=r.secret?'仅展示一次，请安全保存':'操作成功'
 }catch(e){note.value=e.message}
}
</script>
<template>
<article><section><b>应用认证与资源范围</b><select v-model="id"><option v-for="c in clients" :value="c.id">{{c.name}} · #{{c.id}}</option></select></section>
<template v-if="cfg">
<label>认证方式 <select v-model="cfg.method"><option value="key">API Key / Bearer</option><option value="oauth">OAuth 2.0 客户端凭据</option><option value="device">设备令牌</option><option value="hmac">HMAC-SHA256</option></select></label>
<label>状态接口每分钟 <input style="width:80px" type="number" v-model.number="cfg.rpm" min="1" :max="db.max_rpm || 600"></label>
<p>未选择的资源不会返回，也不参与汇总。自定义接口还需单独勾选应用。</p>
<div><label v-for="(d,k) in a.data"><input type="checkbox" v-model="cfg.devices" :value="k">{{d.name}}</label></div>
<div><label v-for="(d,k) in a.links"><input type="checkbox" v-model="cfg.links" :value="k">{{d.name}}</label></div>
<section><button class="primary" @click="send('save')">保存授权</button><button @click="send('clear')">撤销派生凭据</button></section>
<template v-if="db.permissions[id]?.method===cfg.method">
<p v-if="cfg.method==='oauth'">POST /api/oauth/token · Basic 使用应用编号和应用密钥，表单 grant_type=client_credentials。返回只读 Bearer，有效 1 小时。</p>
<p v-if="cfg.method==='device'">请求头 X-Device-Token · 有效 90 天，可追加记录和上传文件。监控读取{{db.permissions[id].device_read?'已开启':'已关闭'}}。
<button @click="send('device_read',!db.permissions[id].device_read)">{{db.permissions[id].device_read?'关闭':'开启'}}监控读取（保留现有令牌）</button></p>
<p v-if="cfg.method==='hmac'">Authorization 使用 HMAC {{id}}:小写十六进制签名。方法、路径、原始查询串、X-Time 秒、X-Nonce 随机串、原始正文用换行连接后签名。时差限 120 秒，随机串 16–80 位。</p>
<button v-if="['device','hmac'].includes(cfg.method)" @click="send(cfg.method)">签发并替换凭据</button>
<button v-for="r in db.routes.filter(r=>r.p===p&&r.active&&JSON.parse(r.clients).includes(id))" @click="send('link',r.id)">生成 {{r.slug}} 临时链接 · 10 分钟</button>
</template><p>{{note}}</p><pre v-if="secret" style="overflow-wrap:anywhere">{{secret}}</pre><button v-if="secret" @click="secret=''">隐藏</button>
</template><p v-else>请先在「项目与应用」创建应用并签发密钥。</p></article>
</template>
