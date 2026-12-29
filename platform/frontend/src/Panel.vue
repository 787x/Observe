<script setup>
import {computed,ref} from 'vue'
const props=defineProps(['a','id','up'])
const range=ref(0),dialog=ref(),selected=ref(''),index=ref(0)
const fmt=t=>t?new Date(t*1000).toLocaleString('zh-CN',{hour12:false}):'—'
const num=(n,u='')=>n==null?'—':Number(Number(n).toFixed(1))+u
function bytes(n){
 if(n==null)return '—'
 let i=0;while(n>=1024&&i<4){i++;n/=1024}
 return num(n,[' B',' KiB',' MiB',' GiB',' TiB'][i])
}
const loss=x=>x?.[1]?100*(1-x[2]/x[1]):null
function grade(x){
 if(!x?.[1])return 0
 const l=props.a.limits
 return !x[2]||loss(x)>=l.loss||x[3]>=l.latency?3:loss(x)>0||x[3]>=.7*l.latency?2:1
}
const labels=['缺测','正常','注意','异常']
const desc=x=>x&&!x[1]?fmt(x[0])+' · 缺测':x?fmt(x[0])+' · '+labels[grade(x)]+' · '+(x[2]?num(x[3],' ms'):'无响应')+' · 丢包 '+num(loss(x),'%'):'缺测'
const d=computed(()=>[props.a.data,props.a.links,props.a.data,props.a.events,props.a.data,props.a.data][props.id][selected.value])
const series=computed(()=>props.id===1?(d.value?.history?.[range.value]||d.value?.points||[]):d.value?.hist||[])
const summary=computed(()=>{
 let n=0,r=0,total=0
 for(const x of series.value){n+=x[1];r+=x[2];total+=x[2]*x[3]}
 return n?'发包 '+n+' · 均值 '+num(r?total/r:null,' ms')+' · 丢包 '+(100*(n-r)/n).toFixed(2)+'%':'此时段暂无数据'
})
function selectAt(e){
 let rect=e.currentTarget.getBoundingClientRect()
 index.value=Math.max(0,Math.min(series.value.length-1,Math.round((e.clientX-rect.left)/rect.width*(series.value.length-1))))
}
function open(k){
 range.value=0;selected.value=k;index.value=Math.max(0,series.value.length-1)
 dialog.value.showModal()
}
function path(arr,col,max){
 const peak=max||Math.max(1,...arr.map(x=>+x[col]||0))
 let pen=false
 return arr.map((x,i)=>{
 if(x[col]==null||props.id===1&&!x[2]){pen=false;return ''}
 const point=(pen?'L':'M')+i*500/Math.max(1,arr.length-1)+' '+(98-95*x[col]/peak)
 pen=true;return point
 }).join(' ')
}
const charts=computed(()=>props.id===1?[[3,'往返延迟',' ms',0]]:[[1,'CPU','%',100],[2,'内存','%',100],[3,'接收',' B/s',0],[4,'发送',' B/s',0]])
const traffic=computed(()=>{
 const month=new Date(Date.now()+28800000).toISOString().slice(0,7)
 const totals=Object.fromEntries(Object.keys(props.a.data).map(k=>[k,{rx:0,tx:0,days:[]}]))
 for(const row of props.a.traffic||[]){
  const v=totals[row[1]]
  if(v&&row[0].startsWith(month)){v.rx+=row[2];v.tx+=row[3];v.days.push(row)}
 }
 return totals
})
const radios=computed(()=>Object.entries(props.a.data).filter(([k,v])=>v.kind==='OpenWrt'||v.wifi?.length))
const metrics=[['busy','CPU','%'],['ram','内存','%'],['used','磁盘','%'],['hot','温度','°C']]
const bars=l=>l.history?.[1]||Array(60-l.points.length).fill(null).concat(l.points)
</script>
<template>
<div v-if="id===0" class="fleet">
<div v-for="(h,k) in a.data" class="tile" role="button" tabindex="0" @keydown.enter="open(k)" @click="open(k)">
<div class="row"><b>{{h.name}} ›</b><strong :class="'g'+(!h.enabled?0:up(h)?1:(h.scheduled_off||h.power_state==='scheduled_off'||h.power_state==='on_demand_off')?0:3)">{{!h.enabled?'暂停':up(h)?'● 在线':(h.power_state==='scheduled_off'||(h.scheduled_off&&h.schedule_mode==='scheduled'))?'计划关机':(h.power_state==='on_demand_off'||(h.scheduled_off&&h.schedule_mode==='on_demand'))?'按需离线':'离线'}}</strong></div>
<small>{{h.group}} · {{h.kind}} · {{h.ip}}</small>
<svg viewBox="0 0 500 100" preserveAspectRatio="none" class="mini"><path :d="path(h.hist,1,100)" /></svg>
<div class="stats"><div v-for="[field,name,unit] in metrics"><div class="row"><small>{{name}}</small><b>{{num(h[field],unit)}}</b></div>
<meter :max="field==='hot'?110:100" :value="+h[field]||0"></meter></div></div>
<div class="row"><span>↓ {{bytes(h.rx)}}/s</span><span>↑ {{bytes(h.tx)}}/s</span></div>
<small>{{h.uptime?.length?'运行 '+Math.floor(h.uptime[0]/86400)+' 天 '+Math.floor(h.uptime[0]%86400/3600)+' 小时 · ':''}}采样 {{fmt(h.t).split(' ').pop()}}</small>
</div></div>
<template v-else-if="id===1">
<div class="row key"><small>{{Object.values(a.links)[0]?.history?.[1]?"近 1 小时":"最近 60 次"}} · 旧 → 新</small><span v-for="i in [1,2,3,0]" :class="'g'+i">▮ {{labels[i]}}</span></div>
<div v-for="(l,k) in a.links" class="strip" role="button" tabindex="0" @click="open(k)" @keydown.enter="open(k)">
<div class="row"><b>{{l.name}} ›</b><span>24h 均值 {{num(l.avg,' ms')}} · 丢包 {{l.loss??'—'}}%</span></div>
<div class="bars"><i v-for="x in bars(l)" :class="'g'+grade(x)" :title="desc(x)"></i></div>
<small>{{l.points.length?(Date.now()/1000-l.points.at(-1)[0]>150?"已缺测 · 上次 ":"")+desc(l.points.at(-1)):'暂无探测'}}</small></div>
</template>
<template v-else-if="id===2">
<div v-for="(h,k) in a.data" class="strip" role="button" tabindex="0" @click="open(k)" @keydown.enter="open(k)">
<div class="row"><b>{{h.name}} ›</b><small>{{Object.keys(h.disk||{}).length}} 卷 · 最高占用</small><b>{{num(h.used,'%')}}</b></div>
<progress max="100" :value="h.used||0"/></div>
</template>
<template v-else-if="id===4">
<div v-for="[k,h] in radios" class="strip" role="button" tabindex="0" @click="open(k)" @keydown.enter="open(k)">
<div class="row"><b>{{h.name}} ›</b><b>{{up(h)?h.wifi.length+' 台':'离线'}}</b></div>
<div class="row" v-if="up(h)"><small>{{[...new Set(h.wifi.map(x=>x[7]))].join(' · ')||'无终端'}}</small><span class="g2" v-if="h.wifi.some(x=>x[2]<-70)">{{h.wifi.filter(x=>x[2]<-70).length}} 台信号偏弱</span></div></div>
</template>
<div v-else-if="id===5" class="fleet"><div v-for="(v,k) in traffic" class="tile" role="button" tabindex="0" @click="open(k)" @keydown.enter="open(k)">
<div class="row"><b>{{a.data[k].name}} ›</b><small>{{v.days.length}} 天</small></div><div class="row" v-if="v.days.length"><strong>↓ {{bytes(v.rx)}}</strong><span>↑ {{bytes(v.tx)}}</span></div><small v-else>暂无数据</small></div></div>
<template v-else><p v-if="!a.events.length">暂无事件</p>
<div v-for="(e,k) in a.events" class="strip row" role="button" tabindex="0" @keydown.enter="open(k)" @click="open(k)"><span>{{e[1].slice(0,60)}} ›</span><small>{{fmt(e[0])}}</small></div></template>
<dialog ref="dialog" class="insight" @close="selected=''">
<div class="row"><b>{{d?.name||'事件详情'}}</b><button @click="dialog.close()">关闭</button></div>
<template v-if="d">
<template v-if="id===4">
<p v-if="!up(d)">设备离线</p><template v-else>
<div v-for="x in d.wifi" class="strip">
<div class="row"><b>{{a.aliases?.[x[1].toLowerCase()]||x[6]}}</b><b :class="x[2]<-70?'g2':'g1'">{{x[2]}} dBm</b></div>
<div class="row"><span>{{x[7]}} · {{x[5]}}</span><small>{{x[1]}}</small></div>
<small>协商速率 ↓ {{x[3]}} / ↑ {{x[4]}} Mbps</small>
</div></template><a href="#wifi" @click="dialog.close()">查看全部终端 →</a></template>
<template v-else-if="id===5"><p>本月已采样 {{traffic[selected].days.length}} 天 · 包含内网和隧道流量</p>
<div class="row strip" v-for="x in traffic[selected].days"><b>{{x[0]}}</b><span>↓ {{bytes(x[2])}} · ↑ {{bytes(x[3])}}</span></div>
<a href="#traffic" @click="dialog.close()">查看其他月份 →</a></template>
<template v-else-if="id===3"><p>{{fmt(d[0])}}</p><pre>{{d[1]}}</pre><a href="#events" @click="dialog.close()">查看告警日报 →</a></template>
<template v-else>
<template v-if="id===1"><p>24 小时 · 发送 {{d.count}} / 收到 {{d.received}} · 平均 {{num(d.avg,' ms')}} · 丢包 {{d.loss??'—'}}%</p>
<small>红色表示丢包 ≥ {{a.limits.loss}}% 或延迟 ≥ {{a.limits.latency}} ms。黄色表示有丢包或延迟达到阈值的 70%。灰色不计为丢包。</small>
<div v-if="d.history?.[1]"><button v-for="[n,label] in [[0,'原始'],[1,'1 小时'],[6,'6 小时'],[24,'24 小时'],[168,'7 天']]" :class="{primary:range===n}" @click="range=n;index=Math.max(0,series.length-1)">{{label}}</button></div>
<p>{{summary}}</p>
<small>{{range?'每格 '+range+' 分钟，显示区间起点，灰色为缺测':'最近 60 次原始采样'}} · 拖动滑块查看</small>
<p>{{desc(series[index])}}</p>
<input v-if="series.length" type="range" aria-label="选择探测时间" min="0" :max="series.length-1" v-model.number="index">
</template>
<template v-else>
<p>{{d.group}} · {{d.ip}} · {{d.host?.join(' / ')}}</p>
<div class="row"><span>最近采样 {{fmt(d.t)}}</span><span>采集周期 {{d.interval}} 秒</span></div>
<p>{{d.cpu?.join?.(' ')||''}} · 负载 {{d.load?.slice(0,3).join(' / ')}} · 无线终端 {{d.wifi?.length||0}} 台</p>
</template>
<template v-if="id!==2 && series.length">
<template v-if="id===0"><small>拖动查看历史 · {{fmt(series[index]?.[0])}}</small>
<input type="range" aria-label="选择设备采样时间" min="0" :max="series.length-1" v-model.number="index"></template>
<div v-for="[col,title,unit,max] in charts" class="plot">
<div class="row"><b>{{title}}</b><span v-if="id===0">{{col>2?bytes(series[index]?.[col])+'/s':num(series[index]?.[col],unit)}}</span><small>峰值 {{num(Math.max(...series.filter(x=>x[col]!=null&&(id!==1||x[2])).map(x=>x[col]),0),unit)}}</small></div>
<svg viewBox="0 0 500 100" preserveAspectRatio="none" @pointermove="selectAt($event)" @click="selectAt($event)"><path :d="path(series,col,max)"/><template v-if="id===1"><rect v-for="(x,i) in series" :x="i*500/Math.max(1,series.length-1)-4" width="8" height="100" :fill="x[1]?'transparent':'#94a3b826'"/><circle v-for="(x,i) in series" :cx="i*500/Math.max(1,series.length-1)" :cy="x[2]?98-95*x[3]/Math.max(1,...series.map(y=>y[3]||0)):-5" r="2.4" fill="var(--blue)"/></template><line :x1="index*500/Math.max(1,series.length-1)" :x2="index*500/Math.max(1,series.length-1)" y2="100" stroke="currentColor"/></svg></div>
<template v-if="id===1"><b>丢包率 · 0–100%</b><div class="bars detail"><i v-for="(x,i) in series" :class="'g'+grade(x)" :style="{height:(x[1]?Math.max(3,loss(x)):12)+'%'}" :title="desc(x)" @click="index=i"></i></div></template>
<div class="row"><small>{{fmt(series[0][0])}}</small><small>{{fmt(series.at(-1)[0])}}</small></div>
</template>
<template v-if="id!==1"><h3>存储卷</h3><div v-for="(v,k) in d.disk" class="strip"><div class="row"><b>{{k}}</b><span>{{bytes(v[1]*1024)}} / {{bytes(v[0]*1024)}} · {{v[2]}}%</span></div><progress :value="v[2]" max="100"/></div>
<h3 v-if="d.smart?.length">SMART 健康</h3>
<div v-for="disk in d.smart" class="row"><b>{{disk.dev}}</b><span :class="disk.passed===false?'g3':disk.baseline_warn?'g2':'g0'">{{disk.passed===false?'未通过':disk.baseline_warn?'历史异常':disk.passed?'通过':'暂无结果'}}</span></div>
<div v-for="pool in d.pool"><h3>{{pool.pool}} · ZFS Scrub</h3><p>{{pool.scan||'暂无记录'}}</p></div>
<a href="#storage" @click="dialog.close()">查看 SMART 和存储池 →</a></template>
</template></template>
</dialog>
</template>
<style scoped>
.fleet,.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(225px,100%),1fr));gap:10px}
.stats{grid-template-columns:1fr 1fr;margin-bottom:10px;gap:5px 18px}
.tile,.strip,.insight{font-size:13px;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
.tile,.strip{cursor:pointer;transition:background .15s}
.tile:hover,.strip:hover,.plot{background:var(--th-bg)}
.tile{border:1px solid var(--line);border-radius:12px;padding:14px}
.strip{border-top:1px solid var(--line);padding:10px 0}
.row{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:5px;margin:4px 0}
.row>b:first-child{font-size:15px}
.key{font-size:12px;padding-bottom:7px}
.bars{display:flex;gap:2px;height:19px;margin:7px 0}
.bars i{flex:1;background:currentColor;border-radius:2px}
.g0{color:#94a3b8}.g1{color:#16a470}.g2{color:#e9a41c}.g3{color:#e65052}
.detail{height:70px;align-items:end;cursor:pointer}
.insight{width:min(650px,94vw);max-height:85dvh;overflow:auto;color:var(--text);background:var(--surface);padding:20px;border:1px solid var(--line);border-radius:16px}
.insight::backdrop{background:#10203970}
.insight input,meter,svg{width:100%;display:block}
meter{height:9px}
svg{height:95px}
.mini{height:38px;margin:6px 0;background:linear-gradient(transparent,#3781df10)}
path{stroke:var(--blue);fill:none;stroke-width:2;vector-effect:non-scaling-stroke}
.insight p{margin:10px 0}.insight button{padding:7px 9px}.plot{margin:10px 0;padding:8px;border-radius:8px}
</style>
