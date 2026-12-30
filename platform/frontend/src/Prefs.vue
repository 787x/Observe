<script setup>
import {ref,watch} from 'vue'
import {Sun,Moon,Monitor,Download,Upload,RotateCcw,Settings,Shield} from 'lucide-vue-next'
import AiSettings from './AiSettings.vue'

const props=defineProps(['a','api','prefs'])
const emit=defineEmits(['updated'])

const PAGE_GROUPS=[
 {label:'总览',items:[
  ['#home','首页（综合总览）'],
  ['#dashboard','自定义看板'],
  ['#overview','运行总览（监控）']
 ]},
 {label:'监控运维',items:[
  ['#storage','存储健康'],
  ['#wifi','无线终端'],
  ['#links','链路质量'],
  ['#traffic','月度流量'],
  ['#events','告警日报'],
  ['#ddns','域名证书']
 ]},
 {label:'平台服务',items:[
  ['#projects','项目与应用'],
  ['#api','接口中心'],
  ['#business','数据与文件'],
  ['#notifications','事件与通知'],
  ['#execution','执行中心'],
  ['#workflows','工作流'],
  ['#mcp','MCP 工具'],
  ['#services','服务管理']
 ]},
 {label:'系统与偏好',items:[
  ['#security','登录与审计'],
  ['#settings','系统设置（邮箱与阈值）'],
  ['#prefs','偏好设置']
 ]}
]

const REFRESH_OPTS=[
 [15,'15 秒'],
 [30,'30 秒'],
 [60,'60 秒'],
 [0,'关闭']
]

const form=ref({...props.prefs})
const busy=ref(false)
const msg=ref('')
const err=ref('')
const fileInput=ref(null)

watch(()=>props.prefs,v=>{if(v)form.value={...v}},{deep:true})

function previewTheme(mode){
 form.value.theme=mode
 if(typeof window.applyTheme==='function')window.applyTheme(mode)
}

async function save(){
 busy.value=true;msg.value='';err.value=''
 try{
  const payload={
   ...form.value,
   default_project:Number(form.value.default_project)||0,
   refresh_sec:Number(form.value.refresh_sec)||0,
   shortcut_timeout:Number(form.value.shortcut_timeout)||2000
  }
  const res=await props.api('prefs',{op:'save',value:payload})
  emit('updated',res.prefs)
  msg.value='偏好设置已保存并同步'
 }catch(e){
  err.value=e.message||'保存失败，请检查配置项'
 }finally{
  busy.value=false
 }
}

async function resetAll(){
 if(!confirm('恢复所有控制台偏好为默认值？（不会删除首页自定义视图与快捷方式）'))return
 busy.value=true;msg.value='';err.value=''
 try{
  const res=await props.api('prefs',{op:'reset'})
  form.value={...res.prefs}
  emit('updated',res.prefs)
  msg.value='已恢复默认偏好'
 }catch(e){
  err.value=e.message
 }finally{
  busy.value=false
 }
}

async function exportJson(){
 msg.value='';err.value=''
 try{
  const data=await props.api('prefs',{op:'export'})
  const blob=new Blob([JSON.stringify(data,null,2)],{type:'application/json'})
  const url=URL.createObjectURL(blob)
  const a=document.createElement('a')
  a.href=url
  a.download='observe-prefs-'+new Date().toISOString().slice(0,10)+'.json'
  a.click()
  URL.revokeObjectURL(url)
  msg.value='已导出偏好配置（不含密码与密钥）'
 }catch(e){
  err.value=e.message
 }
}

async function onImportFile(e){
 const file=e.target.files?.[0]
 e.target.value=''
 if(!file)return
 msg.value='';err.value='';busy.value=true
 try{
  const text=await file.text()
  const parsed=JSON.parse(text)
  const res=await props.api('prefs',{op:'import',value:parsed})
  form.value={...res.prefs}
  emit('updated',res.prefs)
  msg.value='配置导入成功，已同步至云端'
 }catch(e){
  err.value='导入失败：请确认文件为有效的 Observe 偏好 JSON'
 }finally{
  busy.value=false
 }
}
</script>

<template>
<div class="prefs-wrap">
 <div class="prefs-head">
  <div>
   <b>控制台偏好设置</b>
   <small>保存在平台数据库中，电脑与手机登录后自动同步；主题与默认页同时缓存到本地防止首帧闪烁。</small>
  </div>
  <button class="primary" :disabled="busy" @click="save">{{busy?'保存中…':'保存设置'}}</button>
 </div>

 <p v-if="msg" role="status" class="good">{{msg}}</p>
 <p v-if="err" role="alert" class="red">{{err}}</p>

 <div class="prefs-grid">
  <article>
   <h3>启动与导航</h3>
   <div class="field">
    <label>默认进入页面
     <select v-model="form.default_page">
      <optgroup v-for="g in PAGE_GROUPS" :key="g.label" :label="g.label">
       <option v-for="[hash,label] in g.items" :key="hash" :value="hash">{{label}}</option>
      </optgroup>
     </select>
    </label>
    <small>访问根地址且未指定页面路径时自动打开的默认首屏。</small>
   </div>
   <div class="field">
    <label>默认项目筛选
     <select v-model.number="form.default_project">
      <option :value="0">全部项目</option>
      <option v-for="p in a.projects" :key="p.id" :value="p.id">{{p.name}} · #{{p.id}}</option>
     </select>
    </label>
    <small>打开首页时默认展示的项目范围（基础设施始终保持全局）。</small>
   </div>
  </article>

  <article>
   <h3>外观与主题</h3>
   <div class="field">
    <small>深色模式</small>
    <div class="seg">
     <button type="button" :class="{primary:form.theme==='system'}" @click="previewTheme('system')"><Monitor :size="14"/> 跟随系统</button>
     <button type="button" :class="{primary:form.theme==='light'}" @click="previewTheme('light')"><Sun :size="14"/> 浅色</button>
     <button type="button" :class="{primary:form.theme==='dark'}" @click="previewTheme('dark')"><Moon :size="14"/> 深色</button>
    </div>
    <small>点击立即预览；选择「跟随系统」时会随操作系统明暗主题自动切换。</small>
   </div>
   <div class="field">
    <label class="chk"><input type="checkbox" v-model="form.hide_footer"> 隐藏侧边栏底部旧版 3 个快捷方式</label>
    <small>可在首页自定义快捷方式。</small>
   </div>
  </article>

  <article>
   <h3>刷新与交互</h3>
   <div class="field">
    <small>首页与看板自动刷新频率</small>
    <div class="seg">
     <button v-for="[sec,label] in REFRESH_OPTS" :key="sec" type="button" :class="{primary:form.refresh_sec===sec}" @click="form.refresh_sec=sec">{{label}}</button>
    </div>
    <small>选择「关闭」可减少后台轮询流量，仍可随时手动刷新。</small>
   </div>
   <div class="field">
    <label class="chk"><input type="checkbox" v-model="form.hotkey_search"> 启用全局快速搜索热键（<code>/</code> 或 <code>Ctrl+K</code>）</label>
    <small>在首页按下快捷键直接聚焦搜索框并快速跳转到页面、设备或工具。</small>
   </div>
  </article>

  <article>
   <h3>快捷方式默认行为</h3>
   <div class="field">
    <label>默认探测超时（毫秒，300–5000）
     <input type="number" min="300" max="5000" step="100" v-model.number="form.shortcut_timeout">
    </label>
    <small>新增快捷方式时的默认超时时间，海外或高延迟链路可适当调大。</small>
   </div>
   <div class="field">
    <small>点击快捷方式的打开方式</small>
    <div class="seg">
     <button type="button" :class="{primary:form.shortcut_target==='blank'}" @click="form.shortcut_target='blank'">新标签页打开</button>
     <button type="button" :class="{primary:form.shortcut_target==='self'}" @click="form.shortcut_target='self'">当前标签页打开</button>
    </div>
   </div>
  </article>

  <AiSettings />

  <article class="wide">
   <h3>配置备份与重置</h3>
   <p>可导出当前控制台偏好、首页自定义视图和快捷方式为 JSON 文件用于备份或迁移。导出内容<strong>不包含任何密码、密钥或邮箱凭据</strong>。</p>
   <div class="actions">
    <button type="button" @click="exportJson"><Download :size="14"/> 导出配置 JSON</button>
    <button type="button" :disabled="busy" @click="fileInput.click()"><Upload :size="14"/> 导入配置 JSON</button>
    <input ref="fileInput" type="file" accept="application/json,.json" hidden @change="onImportFile">
    <button type="button" :disabled="busy" @click="resetAll"><RotateCcw :size="14"/> 恢复默认偏好</button>
   </div>
  </article>

  <article class="wide">
   <h3>其他系统设置入口</h3>
   <div class="links-row">
    <a href="#settings" class="ext-card">
     <b><Settings :size="15"/> 监控系统设置 →</b>
     <small>配置 SMTP 邮箱、每日报告时间、告警阈值与采样数据保留周期</small>
    </a>
    <a href="#security" class="ext-card">
     <b><Shield :size="15"/> 登录与安全策略 →</b>
     <small>配置 TOTP 验证器、公私网认证策略、在线会话、可信设备与操作审计</small>
    </a>
   </div>
  </article>
 </div>
</div>
</template>

<style scoped>
.prefs-wrap{display:flex;flex-direction:column;gap:12px}
.prefs-head{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;background:var(--surface);border:1px solid var(--line);border-radius:14px;padding:14px 16px}
.prefs-head>div{display:flex;flex-direction:column;gap:3px}
.prefs-grid{display:grid;gap:14px;grid-template-columns:repeat(2,minmax(0,1fr))}
.prefs-grid article{margin-top:0;display:flex;flex-direction:column;gap:12px}
.prefs-grid h3{margin:0;font-size:15px}
.wide{grid-column:1/-1}
.field{display:flex;flex-direction:column;gap:6px}
.field label{display:flex;flex-direction:column;gap:6px;margin:0}
.field label.chk{flex-direction:row;align-items:center;gap:8px;cursor:pointer}
.seg{display:flex;gap:6px;flex-wrap:wrap}
.seg button{display:inline-flex;align-items:center;gap:5px}
.actions{display:flex;gap:8px;flex-wrap:wrap}
.links-row{display:grid;gap:10px;grid-template-columns:repeat(2,minmax(0,1fr))}
.ext-card{display:flex;flex-direction:column;gap:4px;padding:12px 14px;border:1px solid var(--line);border-radius:10px;background:var(--surface2);color:var(--text)}
.ext-card:hover{border-color:var(--blue)}
.ext-card b{display:inline-flex;align-items:center;gap:6px}
.good{color:var(--green);margin:0}
.red{color:var(--red);margin:0}
@media(max-width:780px){
 .prefs-grid,.links-row{grid-template-columns:1fr}
}
</style>
