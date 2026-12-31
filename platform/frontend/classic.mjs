// Generate the private V2 shell from the unmodified production monitor.
import {readFileSync,writeFileSync,copyFileSync} from 'node:fs'
const html=readFileSync('../../collector/index.html','utf8')
const pick=re=>{const m=html.match(re);if(!m)throw Error('Observe source layout changed: '+re);return m[1]}
const css=pick(/<style>([\s\S]*?)<\/style>/)
let shell=pick(/(<dialog id="fleet"[\s\S]*?<\/main>)/)
const theme=pick(/<script>(.*?)<\/script>/)
let js=pick(/<script src="\/nacl.js"><\/script><script>([\s\S]*?)<\/script>/)
function patch(a,b){if(!js.includes(a))throw Error('Missing '+a);js=js.replace(a,b)}
patch("admin=false","admin=true")
patch("'域名证书']","'域名证书','自定义看板','项目与应用','登录与审计','接口中心','数据与文件','事件与通知','执行中心','工作流','MCP 工具','首页','偏好设置','服务管理']")
patch("'settings','ddns']","'settings','ddns','dashboard','projects','security','api','business','notifications','execution','workflows','mcp','home','prefs','services']")
patch("tab=Math.max(0,tabs.indexOf(location.hash.slice(1)))","tab=(h=>{const d=(localStorage.getItem('observe_default_page')||'#home').slice(1);const idx=tabs.indexOf(h||d);return idx>=0?idx:17})(location.hash.slice(1))")
patch("$('nav').innerHTML=pages.map((p,i)=>'<a class=\"'+(tab===i?'on':'')+'\" href=\"#'+tabs[i]+'\">'+icon(i===7?3:i)+p+'</a>').join('')","$('nav').innerHTML=[17,...Array.from({length:17},(_,k)=>k),19,18].map(i=>'<a class=\"'+(tab===i?'on':'')+'\" href=\"#'+tabs[i]+'\">'+icon(i<7?i:[3,0,1,6,3,1,5,0,3,6,0,6,5][i-7])+pages[i]+'</a>').join('')")
patch("function toggleTheme(){const dark=document.documentElement.dataset.theme!=='dark';if(dark)document.documentElement.dataset.theme='dark';else delete document.documentElement.dataset.theme;localStorage.setItem('observe_theme',dark?'dark':'light');syncThemeBtn()}","function toggleTheme(){window.applyTheme(document.documentElement.dataset.theme==='dark'?'light':'dark')}")
patch("$('h1').textContent=pages[tab]",`$('main h1').textContent=pages[tab]
$('#view').hidden=tab>=8
$('main > .foot').hidden=tab>=8
if(tab>=8){$('#view').replaceChildren();return}`)

js=js.replaceAll('await fetch(', 'await monitorFetch(')
patch("$('footer').innerHTML=", "$('footer').innerHTML=location.protocol==='https:'?'':")
// Compile the monitor's static handlers into the external bundle. Only
// numeric action IDs and escaped device data reach the HTML parser.
const handlers=[]
function actions(source){
 return source.replace(/ on(click|change|input|keydown)="([^"]+)"/g,(_,event,body)=>{
  let data=''
  if(body===String.raw`device=\''+k+'\';render()`){
   data=` data-device="'+E(k)+'"`
   body='device=this.dataset.device;render()'
  }
  if(body.includes("'+"))throw Error('Dynamic monitor handler: '+body)
  const id=handlers.push(body.replaceAll("\\'", "'").replaceAll('&quot;','"'))-1
  return data+' data-on'+event+'="'+id+'"'
 })
}
shell=actions(shell)
js=actions(js)
const bridge=`
function monitorFetch(path,init){
 return window.observeRequest('monitor'+path,init)
}
const monitorActions=[${handlers.map(body=>'function(event){'+body+'}').join(',')}]
for(const type of ['click','change','input','keydown']){
 document.getElementById('monitor').addEventListener(type,event=>{
  const key='data-on'+type
  const target=event.target.closest('['+key+']')
  if(target)monitorActions[Number(target.getAttribute(key))]?.call(target,event)
 })
}
`
const themeScript=`(()=>{const mq=matchMedia('(prefers-color-scheme:dark)');window.applyTheme=mode=>{const m=mode==='dark'||mode==='light'?mode:'system';localStorage.setItem('observe_theme',m);const dark=m==='dark'||(m==='system'&&mq.matches);if(dark)document.documentElement.dataset.theme='dark';else delete document.documentElement.dataset.theme;if(typeof syncThemeBtn==='function')syncThemeBtn()};mq.addEventListener('change',()=>{if((localStorage.getItem('observe_theme')||'system')==='system')window.applyTheme('system')});window.applyTheme(localStorage.getItem('observe_theme')||'system')})()`
export default function classic(){
 return {name:'classic-observe',writeBundle(){
 const file='dist/index.html'
 const page=readFileSync(file,'utf8').replace('<div id="app">',()=>'<link rel="stylesheet" href="/classic.css"><script src="/theme.js"></script><div id="monitor" hidden>'+shell+'</div><div id="app">')
 writeFileSync(file,page)
 writeFileSync('dist/classic.css',css)
 writeFileSync('dist/theme.js',themeScript)
 writeFileSync('dist/monitor.js',bridge+js)
 copyFileSync('node_modules/tweetnacl/nacl-fast.min.js','dist/nacl.js')
 }}
}

