import tempfile,os,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'platform'/'backend'))
import contextlib

def test_scenario():
 import subprocess
 subprocess.run([sys.executable, __file__], check=True)

if __name__ == '__main__':
 with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):
  os.environ['CREDENTIALS_DIRECTORY']=tmp;Path('observe').write_text('sample')
  import server,security,pyotp
  server.app.testing=True;c=server.app.test_client()
  private={'Origin':'http://127.0.0.1:13020'}
  public={'Origin':'https://public.example.org','X-Observe-Gateway':'external'}
  mail=[]
  security.deliver=mail.append
  def post(h,path='login',expect=200,**args):
   r=c.post('/api/'+path,json=args,headers=h)
   assert r.status_code==expect,(path,r.status_code,expect)
   return r.json
  def login(h,**kw):
   d=dict(password='sample',**kw)
   r=post(h,**d)
   if 'challenge' in r:r=post(h,**d,challenge=r['challenge'],code=mail[-1])
   h['X-Session']=r['token'];return r
  def verify(h):
   d=dict(password='sample',op='verify')
   r=post(h,'security',**d)
   if 'challenge' in r:post(h,'security',**d,challenge=r['challenge'],code=mail[-1])
  login(private);login(public)
  assert c.get('/api/monitor/settings',headers={**public,'X-Session':private['X-Session']}).status_code==401
  post(public,'action',428,op='project',name='test')
  verify(public)
  post(public,'action',op='project',name='test')
  post(public,'action',op='client',id=1,status=True,name='a')
  key=post(public,'action',op='issue',id=1)['secret']
  server.data=lambda:{'data':{}}
  def check(n):assert c.get('/api/v1/status?project=2',headers={'Authorization':'Bearer '+key}).status_code==n
  check(403);post(public,'security',op='share',id=1,project=2);check(200);post(public,'security',op='unshare',id=1,project=2);check(403)
  post(public,'security',op='policy',zone='public',policy=dict(method='email',days=1,hours=1,step=True))
  r=login(public,remember=True);before=len(mail);login(public,trusted=r['trusted']);assert len(mail)==before
  verify(public);post(public,'security',op='forget',id=server.digest(r['trusted']))
  assert c.get('/api/dashboard',headers=public).status_code==401
  verify(private);s=post(private,'action',op='enroll')['seed']
  codes=post(private,'action',op='confirm',code=pyotp.TOTP(s).now())['secret'].splitlines()
  login(private,code=codes[1]);post(private,expect=400,password='sample',code=codes[1])
  print('PASS challenge, trust revoke, step-up, sharing, recovery, isolation')

  with server.app.app_context():
   for _ in range(10):server.log('登录失败')
  r=c.post('/api/login',headers=private,json=dict(password='sample'))
  assert r.status_code==429 and 0<int(r.headers['Retry-After'])<=181
  print('PASS retry countdown')
