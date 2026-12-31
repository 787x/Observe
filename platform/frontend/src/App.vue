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
import {canUsePasskey,createPasskey,getPasskey} from './webauthn'
import {ref,computed,onMounted,onUnmounted,watch,createApp} from 'vue'
import AiConfigAssist from './AiConfigAssist.vue'
import {Activity,Download,KeyRound,LogOut,Settings2} from 'lucide-vue-next'

const METHOD_LABELS:Record<string,string>={passkey:'通行密钥',totp:'TOTP 验证器',email:'邮箱验证码'}
const pkSupported=canUsePasskey()
import {configureRequest, request} from './request'
const oldSession=!!sessionStorage.getItem('sid')||!!localStorage.getItem('trusted')
const authChannel=typeof BroadcastChannel==='function'?new BroadcastChannel('observe-auth'):null
if(authChannel)authChannel.onmessage=()=>location.reload()
sessionStorage.removeItem('sid')
localStorage.removeItem('trusted')
const authenticated=ref(false), a=ref<any>(),err=ref(''),pw=ref(''),code=ref(''),secret=ref(''),secretFile=ref(''),qr=ref<any>(),tab=ref(0),project=ref(0),name=ref(''),client=ref(''),allow=ref(false),edit=ref(false)
const widgets=['设备状态','网络质量','存储空间','最近事件','无线终端','本月流量'],layout=ref<any[]>([]),defaults=()=>widgets.map((name,id)=>({id,name,wide:id===0||id===5,show:true}))
const hosts=computed<any[]>(()=>Object.values(a.value?.data||{})),up=(d:any)=>d.enabled&&d.ok&&Date.now()/1000-d.t<Math.max(150,(d.effective_interval||d.interval)*2+30)
const remember=ref(false),draft=ref<any>(),zone=ref('private'),hint=ref('')
const busy=ref(false), stage=ref(false), wait=ref(0)
const passkeyLogin=ref(false), loginMethods=ref<string[]>([]), loginMethod=ref(''), emailChallenge=ref('')
const pkName=ref(''), pkBusy=ref(false), pkMsg=ref('')
const reauthDlg=ref<HTMLDialogElement|null>(null)
const reauthState=ref({busy:false,err:'',pw:'',stage:false,methods:[] as string[],method:'',code:'',challenge:''})
let reauthResolve:(()=>void)|null=null, reauthReject:((e:Error)=>void)|null=null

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
 if(p.refresh_sec>0)pollTimer=setInterval(()=>{if(authenticated.value&&(tab.value===0||tab.value===9)&&!document.hidden)load()},p.refresh_sec*1000)
 if(redirect&&(!location.hash||location.hash==='#')&&p.default_page&&p.default_page!=='#home')location.hash=p.default_page
}

let countdownTimer:number|undefined
function countdown(seconds:number){
 wait.value=seconds
 const end=Date.now()+seconds*1000
 clearInterval(countdownTimer)
 countdownTimer=window.setInterval(()=>{wait.value=Math.max(0,Math.ceil((end-Date.now())/1000));if(!wait.value)clearInterval(countdownTimer)},1000)
}

async function api(path:string,x?:any,retry=true):Promise<any>{
 const r=await request(path,{method:x?'POST':'GET',headers:{'Content-Type':'application/json'},body:x?JSON.stringify(x):undefined},retry)
 if(r.status===429 && (path==='login'||path.startsWith('passkey/login'))){
  const seconds=Number(r.headers.get('Retry-After'))
  if(seconds)countdown(seconds)
  throw Error(seconds?'':'请求频繁，请稍后重试')
 }
 if(!r.ok){
  throw Error(({400:'密码、验证码或配置无效',503:'服务或验证邮件暂不可用',401:'请重新登录，检查密码和验证信息',409:'操作冲突（名称重复、项目非空或为唯一公网验证方式）',429:'请稍后再试',403:'当前入口不可操作'} as any)[r.status]||'操作失败，请检查输入或服务状态')
 }
 return r.json()
}

async function checkAuthMethods(){

 try{
  const r=await request('auth/methods')
  if(r.ok){const d=await r.json();passkeyLogin.value=pkSupported&&!!d.passkey_login;if(d.active&&!authenticated.value){authenticated.value=true;await load(true)}}
 }catch{passkeyLogin.value=false}
}

async function load(init=false){
 try{
  if(!authenticated.value)return
  let d=await api('dashboard')
  if(!authenticated.value)return
  a.value=d
  if(init){
   zone.value=d.security.zone
   draft.value=JSON.parse(JSON.stringify(d.security.policies))
   try{const pr=await api('prefs');applyPrefs(pr.prefs,true)}catch{}
  }else if(draft.value){
   for(const z of ['public','private']){
    if(!draft.value[z])draft.value[z]=JSON.parse(JSON.stringify(d.security.policies[z]))
   }
  }
  if(init)layout.value=d.layout?[...d.layout,...defaults().filter(w=>!d.layout.some((v:any)=>v.id===w.id))]:defaults()
  if(!d.projects.some((p:any)=>p.id===project.value))project.value=d.projects[0].id
  err.value=''
 }catch(e:any){err.value=e.message}
}

function resetReauth(){
 reauthState.value={busy:false,err:'',pw:'',stage:false,methods:[],method:'',code:'',challenge:''}
}

function closeReauth(ok:boolean){
 reauthDlg.value?.close()
 const res=reauthResolve, rej=reauthReject
 reauthResolve=null; reauthReject=null
 resetReauth()
 if(ok)res?.()
 else rej?.(Error('已取消'))
}

function reauth():Promise<void>{
 resetReauth()
 return new Promise((resolve,reject)=>{
  reauthResolve=resolve; reauthReject=reject
  reauthDlg.value?.showModal()
 })
}
configureRequest(reauth,()=>{
 authenticated.value=false
 if(reauthResolve)closeReauth(false)
 if(a.value)location.reload()
 a.value=null
})
;(window as any).observeRequest=request
;(window as any).observeAiMount=(el:HTMLElement,opts:any)=>{
 const sub=createApp(AiConfigAssist,{
  scene:opts.scene,
  context:opts.context||{},
  compact:opts.compact??true,
  applyLabel:opts.applyLabel||'应用到表单',
  onApply:(draft:any,res:any)=>opts.onApply?.(draft,res),
 })
 sub.mount(el)
 return ()=>{try{sub.unmount()}catch{}}
}

async function reauthWithPasskeyDirect(){
 const s=reauthState.value
 if(s.busy)return
 s.busy=true; s.err=''
 try{
  const b=await api('security',{op:'passkey_step_begin'},false)
  const credential=await getPasskey(b.webauthn)
  await api('security',{op:'passkey_step_complete',challenge:b.challenge,credential},false)
  if(s===reauthState.value)closeReauth(true)
 }catch(e:any){s.err=e.message||'通行密钥验证失败'}
 finally{s.busy=false}
}

async function reauthSendEmail(){
 const s=reauthState.value
 if(s.busy)return
 s.busy=true; s.err=''
 try{
  const r=await api('security',{op:'verify',password:s.pw,method:'email'},false)
  if(r.challenge){s.challenge=r.challenge; s.code=''}
 }catch(e:any){s.err=e.message}
 finally{s.busy=false}
}

async function reauthVerifyPasskey(){
 const s=reauthState.value
 if(s.busy)return
 s.busy=true; s.err=''
 try{
  const b=await api('security',{op:'verify',password:s.pw,method:'passkey'},false)
  const credential=await getPasskey(b.webauthn)
  await api('security',{op:'verify',password:s.pw,method:'passkey',challenge:b.challenge,credential},false)
  if(s===reauthState.value)closeReauth(true)
 }catch(e:any){s.err=e.message||'通行密钥验证失败'}
 finally{s.busy=false}
}

async function submitReauth(){
 const s=reauthState.value
 if(s.busy)return
 s.busy=true; s.err=''
 try{
  if(!s.stage){
   const r=await api('security',{op:'verify',password:s.pw},false)
   if(r.ok){if(s===reauthState.value)closeReauth(true);return}
   s.stage=true
   s.methods=r.methods||(r.totp?['totp']:['email'])
   s.method=r.method||s.methods[0]
   s.challenge=r.challenge||''
   s.code=''
   return
  }
  if(s.method==='passkey'){s.busy=false; await reauthVerifyPasskey(); return}
  if(s.method==='email'&&!s.challenge){s.busy=false; await reauthSendEmail(); return}
  const r=await api('security',{op:'verify',password:s.pw,method:s.method,code:s.code.trim(),challenge:s.challenge||undefined},false)
  if(r.ok&&s===reauthState.value)closeReauth(true)
 }catch(e:any){s.err=e.message}
 finally{s.busy=false}
}

function selectReauthMethod(m:string){
 const s=reauthState.value
 s.method=m; s.code=''; s.err=''
 if(m!=='email')s.challenge=''
}

function togglePolicyMethod(m:string,checked:boolean){
 const p=draft.value[zone.value]
 const list=new Set<string>(p.methods||[])
 if(checked)list.add(m); else list.delete(m)
 p.methods=['passkey','totp','email'].filter(k=>list.has(k))
}

const switchingProfile=ref(false)
async function switchProfile(profile:'strict'|'personal'|'inherit'){
 const current=a.value.security
 const personal=(profile==='inherit'?current.profile_default:profile)==='personal'
 const warning=personal?'个人模式允许管理普通容器并访问本机模型和内网 AI、SSH 服务。仅适合可信环境。':'严格模式可能中断内网采集、模型调用和容器管理。'
 if(switchingProfile.value||!confirm(warning+' 此操作影响所有入口，确认切换？'))return
 switchingProfile.value=true
 try{
  await api('security',{op:'profile',profile,previous:current.profile_choice})
  await load()
 }catch(e:any){alert(e.message);await load()}
 finally{switchingProfile.value=false}
}

async function security(op:string,id?:any,p?:number){
 try{
  if(op==='policy'){
   if(zone.value==='public'&&(!draft.value.public.methods||!draft.value.public.methods.length)){
    alert('公网 HTTPS 入口至少需要启用一种验证方式')
    return
   }
   if(!confirm('将退出该入口全部会话并清除可信设备，是否保存？'))return
  }
  await api('security',{op,id,project:p,zone:zone.value,policy:draft.value[zone.value]})
  hint.value='已更新'
  await load()
  if(a.value?.security?.policies)draft.value=JSON.parse(JSON.stringify(a.value.security.policies))
 }catch(e:any){alert(e.message)}
}

async function registerPasskey(){
 if(pkBusy.value)return
 pkBusy.value=true; pkMsg.value=''; err.value=''
 try{
  const b=await api('security',{op:'passkey_register_begin'})
  const credential=await createPasskey(b.webauthn)
  await api('security',{op:'passkey_register_complete',challenge:b.challenge,credential,name:pkName.value.trim()||'当前设备'})
  pkName.value=''; pkMsg.value='通行密钥已添加'
  await load()
 }catch(e:any){err.value=e.message||'通行密钥注册失败'}
 finally{pkBusy.value=false}
}

async function deletePasskey(id:string,label:string){
 if(!confirm(`确认删除通行密钥「${label}」？`))return
 pkMsg.value=''; err.value=''
 try{
  await api('security',{op:'passkey_delete',id})
  pkMsg.value='已删除通行密钥'
  await load()
 }catch(e:any){err.value=e.message}
}

function resetLoginStage(){
 stage.value=false; loginMethods.value=[]; loginMethod.value=''; emailChallenge.value=''; code.value=''; err.value=''
}

function selectLoginMethod(m:string){
 loginMethod.value=m; code.value=''; err.value=''
 if(m!=='email')emailChallenge.value=''
}

async function finishLogin(x:any){
 if(!x.ok)throw Error('验证未完成')
 authChannel?.postMessage('login')
 authenticated.value=true
 pw.value=code.value=''; resetLoginStage()
 await load(true)
}

async function loginWithPasskey(){
 if(busy.value||wait.value)return
 busy.value=true; err.value=''
 try{
  const b=await api('passkey/login/begin',{})
  const credential=await getPasskey(b.webauthn)
  const x=await api('passkey/login/complete',{challenge:b.challenge,credential,remember:remember.value})
  await finishLogin(x)
 }catch(e:any){err.value=e.message||'通行密钥登录失败'}
 finally{busy.value=false}
}

async function sendLoginEmail(){
 if(busy.value||wait.value)return
 busy.value=true; err.value=''
 try{
  const x=await api('login',{password:pw.value,method:'email'})
  if(x.challenge){emailChallenge.value=x.challenge; code.value=''}
 }catch(e:any){err.value=e.message}
 finally{busy.value=false}
}

async function verifyLoginPasskey(){
 if(busy.value||wait.value)return
 busy.value=true; err.value=''
 try{
  const b=await api('login',{password:pw.value,method:'passkey'})
  const credential=await getPasskey(b.webauthn)
  const x=await api('login',{password:pw.value,method:'passkey',challenge:b.challenge,credential,remember:remember.value})
  await finishLogin(x)
 }catch(e:any){err.value=e.message||'通行密钥验证失败'}
 finally{busy.value=false}
}

async function login(){
 if(busy.value||wait.value)return
 if(stage.value&&loginMethod.value==='passkey'){await verifyLoginPasskey();return}
 if(stage.value&&loginMethod.value==='email'&&!emailChallenge.value){await sendLoginEmail();return}
 busy.value=true; err.value=''
 try{
  const payload:any=stage.value
   ?{password:pw.value,method:loginMethod.value,code:code.value.trim(),challenge:emailChallenge.value||undefined,remember:remember.value}
   :{password:pw.value,remember:remember.value}
  const x=await api('login',payload)
  if(x.choose||x.challenge||x.totp){
   stage.value=true
   loginMethods.value=x.methods||(x.totp?['totp']:['email'])
   loginMethod.value=x.method||loginMethods.value[0]
   emailChallenge.value=x.challenge||''
   code.value=''
   return
  }
  await finishLogin(x)
 }catch(e:any){
  err.value=e.message==='密码、验证码或配置无效'
   ?(stage.value?'验证码无效或已过期，请检查后重试':'请检查 Observe 管理密码')
   :e.message
 }finally{busy.value=false}
}

const logoutDialog=ref<HTMLDialogElement|null>(null)
const forgetDevice=ref(false)
function requestLogout(){
 if(!a.value.security.device_trusted)return act('logout')
 forgetDevice.value=false
 logoutDialog.value?.showModal()
}

async function act(op:string,id?:number){
 try{
  if(op==='remove'){
   const impact=await api('action',{op:'remove_preview',id})
   const choice=prompt('关联文件 '+impact.files+' 个。保留数据可让应用保持撤销状态，原文件到期规则继续生效。永久删除会使关联文件立即过期，并清理 NAS / S3 副本，本地回滚无法恢复。输入应用编号 '+id+' 确认永久删除。','保留数据')
   if(choice!==String(id))return
  }
  if(['issue','drop','revoke'].includes(op)&&!confirm('确认操作？签发新密钥会立即替换旧密钥。'))return
  let x=await api('action',{op,id,forget_device:op==='logout'?forgetDevice.value:undefined,name:op==='project'?name.value:client.value,status:allow.value,value:op==='layout'?layout.value:undefined,code:code.value})
  if(op==='logout'){authChannel?.postMessage('logout');location.reload();return}
  if(x.secret){
   secret.value=x.secret
   secretFile.value=op==='confirm'?'observe-recovery-codes-'+new Date().toISOString().slice(0,10)+'.txt':''
  }
  if(x.qr)qr.value=x
  if(op==='confirm'){qr.value=null;code.value=''}
  if(op==='layout')edit.value=false
  name.value=client.value='';allow.value=false;await load()
 }catch(e:any){err.value=e.message}
}

function downloadSecret(){
 if(!secret.value||!secretFile.value)return
 const content=`Observe 恢复码\n生成时间：${new Date().toLocaleString()}\n\n${secret.value}\n`
 const blob=new Blob([content],{type:'text/plain;charset=utf-8'})
 const url=URL.createObjectURL(blob)
 const link=document.createElement('a')
 link.href=url
 link.download=secretFile.value
 link.click()
 URL.revokeObjectURL(url)
}

let source=-1
function move(i:number,j:number){if(i>=0&&j>=0&&j<layout.value.length)layout.value.splice(j,0,layout.value.splice(i,1)[0]);source=-1}

function route(){
 const def=prefs.value?.default_page||localStorage.getItem('observe_default_page')||'#home'
 const h=!location.hash||location.hash==='#'?def:location.hash
 tab.value=['#dashboard','#projects','#security','#api','#business','#notifications','#execution','#workflows','#mcp','#home','#prefs','#services'].indexOf(h)
 secret.value='';secretFile.value='';qr.value=null;code.value='';if(a.value&&tab.value>=0)load()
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
 if(oldSession)err.value='登录方式已升级，请重新登录并按需信任此设备。'
 checkAuthMethods()
})
onUnmounted(()=>{authChannel?.close();clearInterval(countdownTimer);if(reauthResolve)closeReauth(false);clearInterval(pollTimer);window.removeEventListener('hashchange',route)})
</script>
<template>
<dialog ref="reauthDlg" id="reauth" @cancel.prevent="closeReauth(false)">
 <form @submit.prevent="submitReauth" class="reauth-form">
  <b>重新验证管理员身份</b>
  <template v-if="!reauthState.stage">
   <button v-if="a?.security?.step_passkey && pkSupported" type="button" class="primary" :disabled="reauthState.busy" @click="reauthWithPasskeyDirect"><KeyRound :size="14"/> 使用通行密钥验证</button>
   <input type="password" autocomplete="current-password" v-model="reauthState.pw" placeholder="管理员密码" required>
  </template>
  <template v-else>
   <div v-if="reauthState.methods.length>1" class="method-tabs">
    <button v-for="m in reauthState.methods" :key="m" type="button" :class="{primary:reauthState.method===m}" :disabled="reauthState.busy" @click="selectReauthMethod(m)">{{METHOD_LABELS[m]||m}}</button>
   </div>
   <template v-if="reauthState.method==='totp'">
    <small>输入验证器 6 位动态码或恢复码</small>
    <input v-model="reauthState.code" autocomplete="one-time-code" placeholder="动态码或恢复码" required>
   </template>
   <template v-else-if="reauthState.method==='email'">
    <small>{{reauthState.challenge?'验证码已发往管理员邮箱，5 分钟内有效':'点击发送一次性验证码至管理员邮箱'}}</small>
    <input v-if="reauthState.challenge" v-model="reauthState.code" autocomplete="one-time-code" placeholder="8 位邮箱验证码" required>
    <button v-if="reauthState.challenge" type="button" :disabled="reauthState.busy" @click="reauthSendEmail">重新发送</button>
   </template>
   <template v-else-if="reauthState.method==='passkey'">
    <small>请点击下方按钮使用本机生物识别或安全密钥完成验证</small>
   </template>
  </template>
  <p v-if="reauthState.err" class="red" role="alert">{{reauthState.err}}</p>
  <div class="dlg-actions">
   <button type="submit" class="primary" :disabled="reauthState.busy">{{reauthState.busy?'验证中…':!reauthState.stage?'确认':reauthState.method==='passkey'?'使用通行密钥验证':reauthState.method==='email'&&!reauthState.challenge?'发送邮箱验证码':'验证'}}</button>
   <button type="button" :disabled="reauthState.busy" @click="closeReauth(false)">取消</button>
  </div>
 </form>
</dialog>

<form v-if="!a" @submit.prevent="login" class="login">
 <h2><Activity/> Observe</h2>
 <h1>登录控制台</h1>
 <template v-if="!stage">
  <p>请使用管理员密码或通行密钥登录</p>
  <input type="password" autocomplete="current-password" v-model="pw" required placeholder="管理员密码">
  <label><input type="checkbox" v-model="remember"> 信任本机（按入口策略）</label>
  <button class="primary" :disabled="busy||wait>0">{{busy?'验证中…':wait?'请等待 '+wait+' 秒':'密码登录'}}</button>
  <button v-if="passkeyLogin && pkSupported" type="button" :disabled="busy||wait>0" @click="loginWithPasskey"><KeyRound :size="15"/> 使用通行密钥一键登录</button>
 </template>
 <template v-else>
  <div v-if="loginMethods.length>1" class="method-tabs">
   <button v-for="m in loginMethods" :key="m" type="button" :class="{primary:loginMethod===m}" :disabled="busy" @click="selectLoginMethod(m)">{{METHOD_LABELS[m]||m}}</button>
  </div>
  <template v-if="loginMethod==='totp'">
   <p>输入验证器动态码或恢复码</p>
   <input v-model="code" required autocomplete="one-time-code" placeholder="6 位动态码或恢复码">
   <button class="primary" :disabled="busy||wait>0">{{busy?'验证中…':wait?'请等待 '+wait+' 秒':'验证并登录'}}</button>
  </template>
  <template v-else-if="loginMethod==='email'">
   <p>{{emailChallenge?'请输入本次登录邮件中的 8 位验证码，5 分钟内有效':'点击下方按钮向管理员邮箱发送 8 位一次性验证码'}}</p>
   <input v-if="emailChallenge" v-model="code" required autocomplete="one-time-code" placeholder="8 位邮箱验证码">
   <button class="primary" :disabled="busy||wait>0">{{busy?'处理中…':wait?'请等待 '+wait+' 秒':emailChallenge?'验证并登录':'发送邮箱验证码'}}</button>
   <button v-if="emailChallenge" type="button" :disabled="busy||wait>0" @click="sendLoginEmail">重新发送验证码</button>
  </template>
  <template v-else-if="loginMethod==='passkey'">
   <p>使用本机生物识别（指纹/面容）或安全密钥完成验证</p>
   <button class="primary" type="submit" :disabled="busy||wait>0"><KeyRound :size="15"/> {{busy?'验证中…':wait?'请等待 '+wait+' 秒':'使用通行密钥验证'}}</button>
  </template>
  <label><input type="checkbox" v-model="remember"> 信任本机（按入口策略）</label>
  <button type="button" :disabled="busy" @click="resetLoginStage">返回密码登录</button>
 </template>
 <p role="status">{{err}}</p>
</form>

<template v-else>
<dialog ref="logoutDialog">
 <form @submit.prevent="act('logout')">
  <h2>退出登录</h2>
  <label><input type="checkbox" v-model="forgetDevice"> 同时取消信任此设备</label>
  <p>取消信任后，此设备上使用该信任记录的会话将退出，下次登录需重新验证。</p>
  <p v-if="err" role="alert">{{err}}</p>
  <button type="button" @click="logoutDialog?.close()">取消</button>
  <button type="submit" class="primary">确认退出</button>
 </form>
</dialog>
<Teleport to="main header .tools"><button @click="requestLogout"><LogOut :size="14"/> 退出</button></Teleport>
<Teleport to="main"><div class="platform" v-if="tab>=0">
<p v-if="err" class="red">{{err}}</p>
<section v-if="tab===0"><button @click="edit=!edit"><Settings2 :size="14"/> 自定义布局</button><button class="primary" v-if="edit" @click="act('layout')">保存</button></section>
<article v-if="secret"><b>请妥善保存，仅展示一次</b><pre>{{secret}}</pre><div><button v-if="secretFile" type="button" class="primary" @click="downloadSecret"><Download :size="14"/> 下载保存</button><button type="button" @click="secret='';secretFile=''">已保存并关闭</button></div></article>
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
<section class="line" v-for="c in a.clients.filter((x:{p:number,scope:string})=>x.p===project)"><b>{{c.name}}</b><small>{{c.scope==='status'?'状态只读':'按接口授权'}} · {{c.active?'密钥生效中':'无密钥'}}</small><div><button @click="act('issue',c.id)">签发密钥</button><button @click="act(c.active?'revoke':'remove',c.id)">{{c.active?'撤销':'保留数据或删除'}}</button></div></section>
<details><summary>跨项目授权 · 允许指定应用在其他项目查询全局状态</summary>
<template v-for="c in a.clients.filter((x:{p:number,scope:string})=>x.p===project&&x.scope==='status')">
<section v-for="p in a.projects.filter((x:{id:number})=>x.id!==project)">{{c.name}} → {{p.name}}
<button v-if="a.security.grants.some((g:{client:number,project:number})=>g.client===c.id&&g.project===p.id)" @click="security('unshare',c.id,p.id)">取消共享</button><button v-else @click="security('share',c.id,p.id)">授权</button></section></template></details>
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
<template v-if="tab===2">
 <article>
  <section class="line">
   <b>个人模式 · {{a.security.profile==='personal'?'已开启':'已关闭'}}</b>
   <button role="switch" :aria-checked="a.security.profile==='personal'" aria-label="个人模式"
    :disabled="switchingProfile||!a.security.profile_enabled"
    @click="switchProfile(a.security.profile==='personal'?'strict':'personal')">{{a.security.profile==='personal'?'关闭个人模式':'开启个人模式'}}</button>
  </section>
  <p>全局生效。个人模式放宽普通容器、内网 SSH 和 AI 访问。单项配置优先，设备令牌读取仍需单独授权。</p>
  <small>部署默认值为{{a.security.profile_default==='personal'?'个人模式':'严格模式'}} · {{!a.security.profile_enabled?'部署未启用网页切换':a.security.profile_choice==='inherit'?'跟随部署配置':'使用网页设置'}}</small>
  <button v-if="a.security.profile_enabled&&a.security.profile_choice!=='inherit'" :disabled="switchingProfile" @click="switchProfile('inherit')">跟随部署配置</button>
 </article>
 <article>
  <b>动态验证码（TOTP）· {{a.otp?'已启用':'未启用'}}</b>
  <p>验证器绑定后可用于公网与私网入口。请离线保存或下载恢复码。</p>
  <button v-if="!a.otp&&!qr" @click="act('enroll')">设置验证器</button>
  <div v-if="qr"><img :src="qr.qr"><pre>{{qr.seed}}</pre><input placeholder="六位动态码" v-model="code"><button @click="act('confirm')">验证并启用</button></div>
 </article>

 <article>
  <b>通行密钥（Passkey）· {{a.security.passkeys?.length||0}} 把</b>
  <p>支持通过设备指纹、面容或安全密钥进行免密一键登录、二次验证与敏感操作确认。通行密钥按访问域名独立绑定。</p>
  <p v-if="!pkSupported" class="red">当前访问地址不支持通行密钥（需通过 HTTPS 域名或 localhost 访问）。</p>
  <form v-else @submit.prevent="registerPasskey">
   <input v-model="pkName" maxlength="48" placeholder="设备名称（如 MacBook / Windows Hello）">
   <button class="primary" :disabled="pkBusy"><KeyRound :size="14"/> {{pkBusy?'等待设备确认…':'添加通行密钥'}}</button>
  </form>
  <p v-if="pkMsg" class="good">{{pkMsg}}</p>
  <section class="line" v-for="pk in (a.security.passkeys||[])" :key="pk.id">
   <div>
    <b>{{pk.name}}</b>
    <small> · {{pk.rp_id}} · 创建于 {{new Date(pk.created*1000).toLocaleString()}}{{pk.last_used?' · 最近使用 '+new Date(pk.last_used*1000).toLocaleString():''}}</small>
   </div>
   <button type="button" @click="deletePasskey(pk.id,pk.name)">删除</button>
  </section>
 </article>

 <article v-if="draft">
  <section><b>登录策略</b><select v-model="zone"><option value="private">私网</option><option value="public">公网 HTTPS</option></select></section>
  <div class="policy-methods">
   <span>允许的验证方式：</span>
   <label><input type="checkbox" :checked="draft[zone].methods?.includes('email')" @change="togglePolicyMethod('email',($event.target as HTMLInputElement).checked)"> 邮箱验证码</label>
   <label><input type="checkbox" :disabled="!a.otp" :checked="draft[zone].methods?.includes('totp')" @change="togglePolicyMethod('totp',($event.target as HTMLInputElement).checked)"> TOTP 验证器{{!a.otp?'（未绑定）':''}}</label>
   <label><input type="checkbox" :disabled="!(a.security.passkeys?.length)" :checked="draft[zone].methods?.includes('passkey')" @change="togglePolicyMethod('passkey',($event.target as HTMLInputElement).checked)"> 通行密钥{{!(a.security.passkeys?.length)?'（未注册）':''}}</label>
  </div>
  <div class="grid">
   <label>会话时长（1–720 小时）<input type="number" v-model="draft[zone].hours"></label>
   <label>信任天数（0–30，0 关闭）<input type="number" v-model="draft[zone].days"></label>
   <label><input type="checkbox" v-model="draft[zone].step">敏感操作二次验证（5 分钟）</label>
  </div>
  <p>公网 HTTPS 至少启用一种验证方式；多选时登录和敏感操作可自由切换。保存策略后该入口需要重新登录。</p>
  <button @click="security('policy')">保存登录策略</button> {{hint}}
 </article>

 <article v-for="bucket in ['sessions','trusted']"><b>{{bucket==='sessions'?'在线会话':'可信设备'}}</b>
 <section class="line" v-for="item in a.security[bucket]"><small>{{item.zone==='private'?'私网':'公网'}} · {{item.ua}} · {{new Date((item.until||item.expires)*1000).toLocaleString()}} 到期</small>
 <button @click="security(bucket==='sessions'?'end':'forget',item.id)">{{item.id===a.security.current?'退出本机':'撤销'}}</button></section></article>
 <article><b>最近操作</b><section class="line" v-for="l in a.logs">{{l.event}}<small>{{new Date(l.t*1000).toLocaleString()}}</small></section></article>
</template>
</div></Teleport></template></template>
