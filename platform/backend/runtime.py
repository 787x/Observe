"""Local versioned numeric services and the isolated script client."""
import os,socket,json,math,threading,re,http.client,urllib.parse,sys
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
RUNTIME_PORT=int(os.getenv('OBSERVE_RUNTIME_PORT','13142'))
_numeric_dir=Path(__file__).resolve().parents[2]/'helpers'/'numeric'
if _numeric_dir.is_dir() and str(_numeric_dir) not in sys.path:sys.path.insert(0,str(_numeric_dir))
import numeric
from execution import q,now
def calculate(source,x):
 numeric.validate(source)
 with socket.socket(socket.AF_UNIX) as s:
  s.settimeout(4);s.connect('/run/observe-numeric.sock')
  s.sendall(json.dumps(dict(source=source,x=x),ensure_ascii=False).encode()+b'\n')
  value=json.loads(s.makefile('rb').readline(200))['result']
  if type(value) not in (int,float) or not math.isfinite(value):raise ValueError()
  return value
def init(app,serve):
 q('''create table if not exists artifacts(flow integer,v integer,source text,probe real,expected real,primary key(flow,v))''')
 q('''create table if not exists services(flow integer primary key,active integer,prior integer,owner integer,updated integer)''')
 q('create table if not exists deployment_history(owner integer primary key,prior integer)')
 if serve:
  class Handler(BaseHTTPRequestHandler):
   def log_message(self,*args):pass
   def setup(self):
    self.request.settimeout(5);super().setup()
   def do_GET(self):
    url=urllib.parse.urlsplit(self.path)
    m=re.fullmatch(r'/compute/([0-9]{1,15})(/health)?',url.path)
    if not m:return self.send_error(404)
    with app.app_context():
     flow=int(m[1])
     row=active(flow)
     if not row:return self.send_error(404)
     try:
      x=row['probe'] if m[2] else float(urllib.parse.parse_qs(url.query)['x'][0])
      if not math.isfinite(x) or abs(x)>1e25:raise ValueError()
      v=calculate(row['source'],x)
      if m[2] and not math.isclose(v,row['expected'],rel_tol=1e-9,abs_tol=1e-9):return self.send_error(503)
      payload=json.dumps(dict(version=row['v'],result=v)).encode()
     except Exception:return self.send_error(503)
     self.send_response(200);self.send_header('Content-Type','application/json')
     self.send_header('Content-Length',str(len(payload)));self.end_headers();self.wfile.write(payload)
  httpd=ThreadingHTTPServer(('127.0.0.1',RUNTIME_PORT),Handler)
  threading.Thread(target=httpd.serve_forever,daemon=True).start()
def active(i):
 return q('select a.* from services s join artifacts a on a.flow=s.flow and s.active=a.v where s.flow=?',i).fetchone()
def deploy(r,s):
 i=r['flow'];v=r['v']
 old=q('select * from services where flow=?',i).fetchone()
 if old and old['owner']:raise ValueError()
 q('insert or ignore into artifacts values(?,?,?,?,?)',i,v,s['source'],s['probe'],s['expected'])
 q('insert or replace into deployment_history values(?,?)',r['id'],old['prior'] if old else None)
 q('insert or replace into services values(?,?,?,?,?)',i,v,old['active'] if old else None,r['id'],now())
def probe(i,v):
 c=http.client.HTTPConnection('127.0.0.1',RUNTIME_PORT,timeout=5)
 try:
  c.request('GET','/compute/'+str(i)+'/health');res=c.getresponse()
  if res.status!=200:raise ValueError()
  body=json.loads(res.read(512))
  if body['version']!=v:raise ValueError()
  return body['result']
 finally:c.close()
def settle(r,success):
 saved=q('delete from deployment_history where owner=? returning prior',r['id']).fetchone()
 if success:
  q('update services set owner=null where flow=? and owner=?',r['flow'],r['id'])
  return False
 return bool(q('update services set active=prior,prior=?,owner=null,updated=? where flow=? and owner=?',saved[0] if saved else None,now(),r['flow'],r['id']).rowcount)
def revert(i):
 if not q('update services set active=prior,prior=active,updated=? where flow=? and owner is null and prior is not null',now(),i).rowcount:
  import flask
  flask.abort(409)
