const [project,slug,token]=location.hash.slice(1).split('/')
history.replaceState(null,'',location.pathname)
const out=document.querySelector('pre')
if(/^\d+$/.test(project)&&/^[a-z][a-z0-9-]*$/.test(slug)&&token)
 fetch('/api/v1/'+project+'/'+slug,{headers:{Authorization:'Bearer '+token}}).then(async r=>out.textContent=r.ok?JSON.stringify(await r.json(),null,2):'链接已失效或访问受限 · '+r.status).catch(()=>out.textContent='网络异常')
else out.textContent='请重新打开完整链接'
