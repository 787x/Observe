<script setup>
import {ref,computed,onMounted,onUnmounted} from 'vue'
const {a,api}=defineProps(['a','api'])
const page=ref(1),p=ref(1),data=ref(),repo=ref(''),topics=ref(''),notice=ref(''),secret=ref(''),busy=ref(false),filter=ref(''),now=ref(Date.now()/1000)
const endpoint=id=>window.location.origin+'/api/hooks/github/'+id
const date=t=>new Date(t*1000).toLocaleString('zh-CN',{hour12:false})
const states={pending:'排队中',done:'已投递',sending:'发送中',retry:'等待重试',failed:'重试耗尽'}
const actions={create:'新增订阅',update:'更新订阅',rotate:'更换密钥',replay:'手动重放',retry:'手动重试','邮件retry':'邮件等待重试','邮件failed':'邮件投递失败','事件retry':'事件等待重试','事件failed':'事件处理失败'}
const failed=e=>['failed','retry'].includes(e.state)||['failed','retry'].includes(e.mail)
const items=computed(()=>data.value?.events.filter(e=>!filter.value||(filter.value==='bad'?failed(e):e.sub===filter.value))||[])
let timer
async function load(quiet=false){
 const project=p.value,requested=page.value,scope=filter.value
 try{
  const r=await api('events?p='+project+'&page='+requested+'&filter='+encodeURIComponent(scope))
  if(project!==p.value||requested!==page.value||scope!==filter.value)return
  now.value=Date.now()/1000
  if(quiet&&data.value){Object.assign(data.value,{events:r.events,total:r.total,logs:r.logs,pulse:r.pulse});return}
  data.value={...r,subs:r.subs.map(s=>({...s,email:!!s.email,enabled:!!s.enabled,savedEnabled:!!s.enabled}))}
 }catch(e){notice.value=e.message}
}
onMounted(()=>{load();timer=setInterval(()=>{if(!document.hidden&&!busy.value)load(true)},15000)})
onUnmounted(()=>clearInterval(timer))
async function run(op,s={},event){
 if(busy.value)return
 if(op==='rotate'&&!confirm('旧密钥将立即失效。确认更换？'))return
 if(op==='remove'&&!confirm('确认移除此空订阅？'))return
 if(op==='replay'&&!confirm('这会再次投递站内通知，开启邮件后也可能再次发送。继续？'))return
 if(op==='update'&&s.email&&!confirm('启用后，符合条件的事件将发送至管理员邮箱，暂停的邮件队列也会恢复。确认保存？'))return
 busy.value=true;notice.value='';secret.value=''
 try{
  const r=await api('events',{op,p:p.value,id:s.id,repo:repo.value,topics:s.topics??topics.value,enabled:s.enabled??true,email:!!s.email,event})
  if(r.secret)secret.value=r.secret
  if(op==='create')repo.value=topics.value=''
  notice.value='操作成功';await load()
 }catch(e){notice.value=e.message}finally{busy.value=false}
}
</script>
<template>
<article><section><b>事件与通知</b><select :disabled="busy" v-model="p" @change="page=1;secret=notice=filter='';data=null;load()"><option v-for="x in a.projects" :value="x.id">{{x.name}}</option></select><button @click="load(true)">刷新动态</button></section>
<div v-if="data" class="cards">
<div class="node"><small>订阅启用</small><h2>{{data.subs.filter(s=>s.enabled).length}} / {{data.subs.length}}</h2></div>
<div class="node"><small>本页 · 站内已投递</small><h2>{{data.events.filter(e=>e.state==='done').length}}</h2></div>
<div class="node"><small>本页 · 重试或失败</small><h2 :class="data.events.some(failed)?'red':'good'">{{data.events.filter(failed).length}}</h2></div>
</div>
<p role="status">{{notice}}</p>
<div v-if="secret"><b>Webhook Secret · 仅显示一次</b><pre>{{secret}}</pre><button @click="secret=''">已保存，隐藏密钥</button></div>
</article>
<template v-if="data">
<article v-if="p===1"><b>HTTPS 心跳</b><section v-for="r in data.pulse" class="line"><b>{{r.site}}</b><span :class="now-r.received>150?'red':'good'">{{now-r.received>150?'超时':'正常'}}</span><small>{{date(r.received)}} · {{Math.max(0,Math.floor(now-r.received))}} 秒前</small></section></article>
<article><b>GitHub 订阅</b>
<form @submit.prevent="run('create')"><input v-model.trim="repo" placeholder="所有者/仓库名" required><input v-model.trim="topics" placeholder="push,issues（留空全收）"><button class="primary" :disabled="busy">创建订阅</button></form>
<p>在目标仓库的 Webhooks 中填写下方地址和创建时的密钥，选择 application/json 并启用 SSL 验证。默认仅站内通知，ping 不发送邮件。</p>
<div class="line" v-for="s in data.subs" :key="s.id"><section><b>{{s.repo}}</b><small>{{s.savedEnabled?'接收中':'已暂停'}}</small></section><pre>{{endpoint(s.id)}}</pre>
<input v-model="s.topics" placeholder="事件名用英文逗号分隔">
<label><input type="checkbox" v-model="s.enabled">启用</label><label><input type="checkbox" v-model="s.email">同时发邮件</label>
<section><button :disabled="busy" class="primary" @click="run('update',s)">保存设置</button><button :disabled="busy" @click="run('rotate',s)">更换密钥</button><button :disabled="busy" v-if="!s.received" @click="run('remove',s)">移除空订阅</button></section>
</div><small>暂停后拒收新事件，保留未处理队列。重新启用后继续。</small></article>
<article><section><b>通知收件箱</b><select v-model="filter" @change="page=1;load(true)"><option value="">全部事件</option><option value="bad">仅重试与失败</option><option v-for="s in data.subs" :value="s.id">{{s.repo}}</option></select></section>
<section><button :disabled="page<=1" @click="page--;load(true)">上一页</button><small>共 {{data.total}} 条 · 第 {{page}} 页</small><button :disabled="page*100>=data.total" @click="page++;load(true)">下一页</button></section>
<p v-if="!items.length">暂无匹配事件</p>
<details v-for="e in items" :key="e.id"><summary><b>{{e.summary||e.repo+' · '+e.topic}}</b>　<span :class="failed(e)?'red':'good'">{{states[e.state]}}</span> <small>{{date(e.created)}}</small></summary>
<p>投递编号 #{{e.id}} · 第 {{e.run}} 轮 · 站内失败 {{e.tries}} 次</p>
<p v-if="e.mail">邮件 {{states[e.mail]}} · 失败 {{e.attempts}} 次</p><p v-if="e.state==='retry'||e.mail==='retry'">计划重试 {{date(e.state==='retry'?e.due:e.mail_due)}}</p>
<pre>{{e.delivery}}</pre>
<button :disabled="busy" v-if="failed(e)" @click="run('retry',{id:e.sub},e.id)">立即重试</button>
<button :disabled="busy" v-if="e.state==='done'&&now-e.created<2592000" @click="run('replay',{id:e.sub},e.id)">重新投递</button></details></article>
<article><details><summary>操作与投递日志 · 最近 80 条</summary><section v-for="l in data.logs" class="line"><b>{{actions[l.action]||l.action}}</b><small>{{l.event?'#'+l.event:''}} · {{date(l.t)}}</small></section></details></article>
</template>
</template>
<style scoped>
.node h2{margin:6px 0 0}
details{padding:10px 0;border-top:1px solid var(--line);overflow-wrap:anywhere}
summary{cursor:pointer;line-height:1.8}
pre{overflow-wrap:anywhere}
.red{color:#da594f}
</style>
