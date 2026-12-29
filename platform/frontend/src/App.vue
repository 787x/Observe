<script setup lang="ts">
import Prefs from './Prefs.vue'
import Services from './Services.vue'
import Home from './Home.vue'
import Mcp from './Mcp.vue'
import Flows from './Flows.vue'
import Execution from './Execution.vue'
import Notifications from './Notifications.vue'
import Business from './Business.vue'
import Panel from './Panel.vue'
import ApiCenter from './ApiCenter.vue'
import {ref,computed,onMounted,onUnmounted,watch} from 'vue'
import {Activity,LogOut,Settings2} from 'lucide-vue-next'
const token=ref(sessionStorage.sid||''), a=ref<any>(),err=ref(''),pw=ref(''),code=ref(''),secret=ref(''),qr=ref<any>(),tab=ref(0),project=ref(0),name=ref(''),client=ref(''),allow=ref(false),edit=ref(false)
const widgets=['设备状态','网络质量','存储空间','最近事件','无线终端','本月流量'],layout=ref<any[]>([]),defaults=()=>widgets.map((name,id)=>({id,name,wide:id===0||id===5,show:true}))
const hosts=computed<any[]>(()=>Object.values(a.value?.data||{})),up=(d:any)=>d.enabled&&d.ok&&Date.now()/1000-d.t<Math.max(150,d.interval*2+30)
const remember=ref(false),draft=ref<any>(),zone=ref('private'),hint=ref('')
const busy=ref(false), stage=ref(''), wait=ref(0)
const prefs=ref<any>({default_page:localStorage.getItem('observe_default_page')||'#home',theme:localStorage.getItem('observe_theme')||'system',refresh_sec:30,default_project:0,hide_footer:false,hotkey_search:true,shortcut_timeout:2000,shortcut_target:'blank'})
let pollTimer:any
function applyPrefs(p:any,redirect=false){
 if(!p)return
 prefs.value=p
 localStorage.setItem('observe_default_page',p.default_page||'#home')
 if(typeof (window as any).applyTheme==='function')(window as any).applyTheme(p.theme||'system')
 const foot=document.querySelector('#monitor aside footer') as HTMLElement|null
 if(foot)foot.hidden=!!p.hide_footer
 clearInterval(pollTimer)
 if(p.refresh_sec>0)pollTimer=setInterval(()=>{if(token.value&&(tab.value===0||tab.value===9)&&!document.hidden)load()},p.refresh_sec*1000)
 if(redirect&&(!location.hash||location.hash==='#')&&p.default_page&&p.default_page!=='#home')location.hash=p.default_page
}
function countdown(seconds:number){
 wait.value=seconds
 const end=Date.now()+seconds*1000
 const timer=setInterval(()=>{wait.value=Math.max(0,Math.ceil((end-Date.now())/1000));if(!wait.value)clearInterval(timer)},1000)
}
async function api(path:string,x?:any,retry=true):Promise<any>{
 let r=await fetch('/api/'+path,{method:x?'POST':'GET',headers:{'Content-Type':'application/json','X-Session':token.value},body:x?JSON.stringify(x):undefined})
 if(r.status===428&&retry){await reauth();return api(path,x,false)}
 if(r.status===429 && path==='login'){
 const seconds=Number(r.headers.get('Retry-After'))
 if(seconds)countdown(seconds)
 throw Error(seconds?'':'请求频繁，请稍后重试')
 }
 if(!r.ok){if(r.status===401){sessionStorage.removeItem('sid');if(a.value)location.reload();token.value='';a.value=null}
 throw Error(({400:'密码、验证码或配置无效',503:'服务或验证邮件暂不可用',401:'请重新登录，检查密码和动态码',409:'名称重复或项目仍有应用',429:'请稍后再试',403:'当前入口不可操作'} as any)[r.status]||'操作失败，请检查输入或服务状态')}
 return r.json()
}
async function load(init=false){
 try{if(!token.value)return;let d=await api('dashboard');if(!token.value)return;a.value=d;if(init){zone.value=d.security.zone;draft.value=d.security.policies;try{const pr=await api('prefs');applyPrefs(pr.prefs,true)}catch{}}
 if(init)layout.value=d.layout?[...d.layout,...defaults().filter(w=>!d.layout.some((v:any)=>v.id===w.id))]:defaults()
 if(!d.projects.some((p:any)=>p.id===project.value))project.value=d.projects[0].id
 err.value=''
 }catch(e:any){err.value=e.message}
}
async function challenge(path:string,x:any){
 let res=await api(path,x)
 if(res.challenge||res.totp){
  let key=prompt(res.challenge?'验证码已发往管理员邮箱，5 分钟内有效':'输入验证器动态码或恢复码')
  if(!key)throw Error('已取消')
  res=await api(path,{...x,code:key.trim(),challenge:res.challenge})
 }
 return res
}
async function reauth(){
 const dlg=document.getElementById('reauth') as HTMLDialogElement
 const field=dlg.querySelector('input')!
 field.value='';dlg.showModal()
 await new Promise(resolve=>dlg.addEventListener('close',resolve,{once:true}))
 if(dlg.returnValue!=='ok')throw Error('已取消')
 let password=field.value;field.value=''
 await challenge('security',{op:'verify',password})
}
;(window as any).reauth=reauth
async function security(op:string,id?:any,p?:number){
 try{
 if(op==='policy'&&!confirm('将退出该入口全部会话并清除可信设备，是否保存？'))return
 await api('security',{op,id,project:p,zone:zone.value,policy:draft.value[zone.value]})
 hint.value='已更新';await load()
 }catch(e:any){alert(e.message)}
}
async function login(){
 if(busy.value||wait.value)return
 busy.value=true;err.value=''
 try{
 const x=await api('login',{password:pw.value,code:stage.value?code.value.trim():'',challenge:stage.value||undefined,trusted:localStorage.trusted,remember:remember.value})
 if(x.challenge||x.totp){stage.value=x.challenge||'totp';code.value='';return}
 if(!x.token)throw Error('验证未完成')
 if(x.trusted)localStorage.trusted=x.trusted
 token.value=sessionStorage.sid=x.token;pw.value=code.value=stage.value='';await load(true)
 }catch(e:any){err.value=e.message==='密码、验证码或配置无效'?(stage.value?'验证码无效或已过期，请检查后重试':'请检查 Observe 管理密码'):e.message}
 finally{busy.value=false}
}
async function act(op:string,id?:number){
 try{
 if(['issue','remove','drop','revoke'].includes(op)&&!confirm('确认操作？签发新密钥会立即替换旧密钥。'))return
 let x=await api('action',{op,id,name:op==='project'?name.value:client.value,status:allow.value,value:op==='layout'?layout.value:undefined,code:code.value})
 if(op==='logout'){sessionStorage.removeItem('sid');location.reload();return}
 if(x.secret)secret.value=x.secret
 if(x.qr)qr.value=x
 if(op==='confirm'){qr.value=null;code.value=''}
 if(op==='layout')edit.value=false
 name.value=client.value='';allow.value=false;await load()
 }catch(e:any){err.value=e.message}
}
let source=-1
function move(i:number,j:number){if(i>=0&&j>=0&&j<layout.value.length)layout.value.splice(j,0,layout.value.splice(i,1)[0]);source=-1}
function route(){
 const def=prefs.value?.default_page||localStorage.getItem('observe_default_page')||'#home'
 const h=!location.hash||location.hash==='#'?def:location.hash
 tab.value=['#dashboard','#projects','#security','#api','#business','#notifications','#execution','#workflows','#mcp','#home','#prefs','#services'].indexOf(h)
 secret.value='';qr.value=null;code.value='';if(a.value&&tab.value>=0)load()
}
function script(src:string){
 return new Promise((resolve,reject)=>{const el=document.createElement('script');el.src=src;el.onload=resolve;el.onerror=reject;document.body.append(el)})
}
let started=false
watch(a,async value=>{
 if(!value||started)return
 started=true
 try{
  await script('/nacl.js')
  await script('/monitor.js')
  document.getElementById('monitor')!.hidden=false
  const foot=document.querySelector('#monitor aside footer') as HTMLElement|null
  if(foot)foot.hidden=!!prefs.value.hide_footer
  route()
 }catch{err.value='监控组件加载失败，请刷新重试'}
})
onMounted(()=>{
 route();window.addEventListener('hashchange',route)
 applyPrefs(prefs.value,false)
 load(true)
})
onUnmounted(()=>{clearInterval(pollTimer);window.removeEventListener('hashchange',route)})
</script>
<template>
<dialog id="reauth" @cancel="($event.target as HTMLDialogElement).returnValue='cancel'"><form method="dialog"><b>重新验证管理员身份</b><input type="password" autocomplete="current-password" placeholder="管理员密码"><button value="ok">确认</button><button value="cancel">取消</button></form></dialog>
<form v-if="!a" @submit.prevent="login" class="login">
<h2><Activity/> Observe</h2><h1>登录控制台</h1><p>{{!stage?'请使用原版 Observe 管理密码':stage==='totp'?'输入验证器动态码或恢复码':'请输入本次登录邮件中的 8 位验证码，5 分钟内有效'}}</p>
<input v-if="!stage" type="password" autocomplete="current-password" v-model="pw" required placeholder="管理员密码">
<input v-else v-model="code" required autocomplete="one-time-code" placeholder="验证码">
<label><input type="checkbox" v-model="remember"> 信任本机（按入口策略）</label>
<button class="primary" :disabled="busy||wait>0">{{busy?'验证中…':wait?'请等待 '+wait+' 秒':stage?'验证并登录':'登录'}}</button>
<button type="button" v-if="stage" :disabled="busy" @click="stage=code=err=''">返回密码登录</button><p role="status">{{err}}</p></form>
<template v-else>
<Teleport to="main header .tools"><button @click="act('logout')"><LogOut :size="14"/> 退出</button></Teleport>
<Teleport to="main"><div class="platform" v-if="tab>=0">
<p v-if="err" class="red">{{err}}</p>
<section v-if="tab===0"><button @click="edit=!edit"><Settings2 :size="14"/> 自定义布局</button><button class="primary" v-if="edit" @click="act('layout')">保存</button></section>
<article v-if="secret"><b>请妥善保存，仅展示一次</b><pre>{{secret}}</pre><button @click="secret=''">已保存并关闭</button></article>
<template v-if="!tab">
<p>全局视图 · {{hosts.filter(up).length}} / {{hosts.length}} 台在线　·　每 30 秒刷新</p>
<article v-if="edit"><label v-for="w in layout"><input type="checkbox" v-model="w.show">{{w.name}}</label><button @click="layout=defaults()">重置</button><p>拖动卡片调整顺序，手机可使用上下箭头。</p></article>
<div class="grid">
<article v-for="(w,i) in layout" :key="w.id" v-show="w.show" :class="{wide:w.wide}" :draggable="edit" @dragstart="source=i" @dragover.prevent @drop.prevent="move(source,i)">
<section><b>{{w.name}}</b><div v-if="edit"><button @click="move(i,i-1)">↑</button><button @click="move(i,i+1)">↓</button><button @click="w.wide=!w.wide">{{w.wide?'半宽':'整行'}}</button></div></section>
<Panel :id="w.id" :a="a" :up="up"/>
</article></div></template>
<template v-if="tab===1">
<article><section><div class="tools"><b>当前项目</b><select v-model="project"><option v-for="p in a.projects" :value="p.id">{{p.name}} · #{{p.id}}</option></select></div><button v-if="project!==1" @click="act('drop',project)">删除空项目</button></section>
<form @submit.prevent="act('project')"><input required v-model="name" placeholder="新项目名称"><button>创建项目</button></form></article>
<article><b>应用与访问密钥</b><p>状态只读用于预置接口。请在接口中心为应用选择可访问的设备和链路。</p>
<form @submit.prevent="act('client',project)"><input required v-model="client" placeholder="应用名称"><label><input type="checkbox" v-model="allow">状态只读</label><button class="primary">添加应用</button></form>
<section class="line" v-for="c in a.clients.filter(x=>x.p===project)"><b>{{c.name}}</b><small>{{c.scope==='status'?'状态只读':'按接口授权'}} · {{c.active?'密钥生效中':'无密钥'}}</small><div><button @click="act('issue',c.id)">签发密钥</button><button @click="act(c.active?'revoke':'remove',c.id)">{{c.active?'撤销':'删除'}}</button></div></section>
<details><summary>跨项目授权 · 允许指定应用在其他项目查询全局状态</summary>
<template v-for="c in a.clients.filter(x=>x.p===project&&x.scope==='status')">
<section v-for="p in a.projects.filter(x=>x.id!==project)">{{c.name}} → {{p.name}}
<button v-if="a.security.grants.some(g=>g.client===c.id&&g.project===p.id)" @click="security('unshare',c.id,p.id)">取消共享</button><button v-else @click="security('share',c.id,p.id)">授权</button></section></template></details>
<pre>GET /api/v1/status?project={{project}}
Authorization: Bearer &lt;应用密钥&gt;</pre></article></template>
<Services v-if="tab===11 && a" :a="a" :api="api"/>
<Prefs v-if="tab===10 && a" :a="a" :api="api" :prefs="prefs" @updated="p=>applyPrefs(p,false)"/>
<Home v-if="tab===9 && a" :a="a" :api="api" :up="up" :prefs="prefs"/>
<Mcp v-if="tab===8 && a" :a="a" :api="api"/>
<Flows v-if="tab===7 && a" :a="a" :api="api"/>
<Execution v-if="tab===6 && a" :a="a" :api="api"/>
<Notifications v-if="tab===5 && a" :a="a" :api="api"/>
<Business v-if="tab===4 && a" :a="a" :api="api"/>
<ApiCenter v-if="tab===3 && a" :api="api" :a="a"/>
<template v-if="tab===2"><article><b>动态验证码 · {{a.otp?'已启用':'未启用'}}</b><p>验证器绑定后可用于两个入口。请离线保存恢复码。</p><button v-if="!a.otp&&!qr" @click="act('enroll')">设置验证器</button><div v-if="qr"><img :src="qr.qr"><pre>{{qr.seed}}</pre><input placeholder="六位动态码" v-model="code"><button @click="act('confirm')">验证并启用</button></div></article>
<article v-if="draft"><section><b>登录策略</b><select v-model="zone"><option value="private">私网</option><option value="public">公网 HTTPS</option></select></section>
<div class="grid"><label>密码后验证<select v-model="draft[zone].method"><option v-if="zone==='private'" value="auto">已绑定时验证 TOTP</option><option value="totp" :disabled="!a.otp">TOTP 验证器</option><option value="email">邮箱验证码</option></select></label>
<label>会话时长（1–720 小时）<input type="number" v-model="draft[zone].hours"></label>
<label>信任天数（0–30，0 关闭）<input type="number" v-model="draft[zone].days"></label>
<label><input type="checkbox" v-model="draft[zone].step">敏感操作二次验证（5 分钟）</label></div>
<p>保存策略后该入口需要重新登录。安全策略修改始终需要重新验证。</p><button @click="security('policy')">保存登录策略</button> {{hint}}</article>
<article v-for="bucket in ['sessions','trusted']"><b>{{bucket==='sessions'?'在线会话':'可信设备'}}</b>
<section class="line" v-for="item in a.security[bucket]"><small>{{item.zone==='private'?'私网':'公网'}} · {{item.ua}} · {{new Date((item.until||item.expires)*1000).toLocaleString()}} 到期</small>
<button @click="security(bucket==='sessions'?'end':'forget',item.id)">{{item.id===a.security.current?'退出本机':'撤销'}}</button></section></article>
<article><b>最近操作</b><section class="line" v-for="l in a.logs">{{l.event}}<small>{{new Date(l.t*1000).toLocaleString()}}</small></section></article></template>
</div></Teleport></template></template>
