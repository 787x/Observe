"""Linux pull agent. Only runs built-in read-only inspections."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import observe_config as cfg_env
import json,os,time,subprocess,urllib.request,urllib.error
class NoRedirect(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,*args):return None
client=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
token=(Path(os.environ['CREDENTIALS_DIRECTORY'])/'token').read_text().strip()
report={};delay=2
endpoint=os.getenv('OBSERVE_AGENT_ENDPOINT') or cfg_env.PUBLIC+'/api/agent/poll'
if not endpoint.startswith('https://'):raise SystemExit('HTTPS agent endpoint required')
while True:
 try:
  req=urllib.request.Request(endpoint,data=json.dumps(report).encode(),headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
  with client.open(req,timeout=8) as res:reply=json.loads(res.read(2048))
  if not isinstance(reply,dict):raise ValueError()
  job=reply['job']
  if job is not None and not isinstance(job,dict):raise ValueError()
  report={};delay=2
  if job and job['action'] in ('system','load','memory','disk','traffic'):
   report={'lease':job['lease']}
   result=subprocess.run(['/bin/sh',str(Path(__file__).with_name('inspect.sh')),job['action']],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=4)
   if result.returncode==0:report['values']=result.stdout[:512].decode('ascii').split()
   continue
 except (OSError,ValueError,KeyError,subprocess.TimeoutExpired):
  delay=min(30,delay*2)
 time.sleep(delay)
