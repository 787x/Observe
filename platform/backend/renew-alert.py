"""Append renewal failures to the existing notification outbox."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import observe_config as cfg_env
import sqlite3,time
from contextlib import closing
with closing(sqlite3.connect(Path(cfg_env.env.get('OBSERVE_DATA_DIR','/var/lib/observe'))/'metrics.db',timeout=10)) as c,c:
 title='Observe HTTPS 证书续签检查失败'
 now=int(time.time())
 if not c.execute('select 1 from events where msg=? and t>?',(title,now-86400)).fetchone():
  c.execute('insert into events values(?,?,?)',(now,'ecs',title))
  c.execute('insert into queue(t,title,body) values(?,?,?)',(now,title,'请检查 observe-renew.service 日志、80 端口及证书到期时间。'))
