"""Export only link aggregates from V1, never SSH or device configuration."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import observe_config as cfg_env
import json,sqlite3,time,os
from contextlib import closing
def aggregate(rows,now):
 result={}
 for hours in (1,6,24,168):
  width=hours*60
  start=now-60*width
  bins=[[start+i*width,0,0,0] for i in range(60)]
  for t,n,r,ms in rows:
   if start<=t<=now:
    b=bins[min(59,(t-start)//width)]
    b[1]+=n;b[2]+=r;b[3]+=r*ms
  for b in bins:b[3]=round(b[3]/b[2],2) if b[2] else None
  result[str(hours)]=bins
 return result
if __name__=='__main__':
 now=int(time.time())
 with closing(sqlite3.connect((Path(cfg_env.env.get('OBSERVE_DATA_DIR','/var/lib/observe'))/'metrics.db').resolve().as_uri()+'?mode=ro',uri=True)) as c:
  out={'time':now,'links':{}}
  for key,(source,_) in cfg_env.LINKS.items():
   rows=c.execute('select t,json_extract(data,?) from samples where k=? and t>=? order by t',('$.links.'+key,source,now-604800))
   out['links'][key]=aggregate([(t,*json.loads(x)) for t,x in rows if x],now)
 dest=Path('/run/observe-history/history.json')
 tmp=dest.with_suffix('.tmp')
 tmp.write_text(json.dumps(out))
 os.chmod(tmp,0o640);tmp.replace(dest)
