"""SQLite adapter and portable, credential-free table exports."""
import sqlite3,json,sys
from functools import wraps
from contextlib import closing
from pathlib import Path

def connect(path='business.db'):
 c=sqlite3.connect(path,isolation_level=None,timeout=8)
 c.row_factory=sqlite3.Row
 return c

def rollback_on_error(database):
 # A caller (notably MCP) can catch HTTPException before Flask tears down the request.
 def decorate(fn):
  @wraps(fn)
  def wrapped(*args,**kwargs):
   connection=database()
   owned=not connection.in_transaction
   try:
    return fn(*args,**kwargs)
   except BaseException:
    if owned and connection.in_transaction:connection.rollback()
    raise
  return wrapped
 return decorate

def backup(connection,destination):
 with closing(sqlite3.connect(destination)) as target:
  connection.backup(target)

def export_tables(c,out):
 c.execute('begin')
 try:
  for kind,stmt,field in [('table','select p,name,fields from tableset order by p,name','fields'),('row','select id,p,name,t,body from records order by id','body')]:
   for row in c.execute(stmt):
    item=dict(row);item[field]=json.loads(item[field])
    out.write(json.dumps(dict(kind=kind,**item),ensure_ascii=False,allow_nan=False)+'\n')
 finally:c.rollback()

def restore_empty(c,source):
 c.execute('begin immediate')
 try:
  if any(c.execute('select 1 from '+table+' limit 1').fetchone() for table in ('tableset','records')):raise ValueError('Destination is not empty')
  for line in source:
   x=json.loads(line)
   if x['kind']=='table':
    c.execute('insert into tableset values(?,?,?)',(x['p'],x['name'],json.dumps(x['fields'])))
   elif x['kind']=='row':
    if not c.execute('select 1 from tableset where p=? and name=?',(x['p'],x['name'])).fetchone():raise ValueError('Unknown table')
    c.execute('insert into records values(?,?,?,?,?)',(x['id'],x['p'],x['name'],x['t'],json.dumps(x['body'])))
   else:raise ValueError('Unknown record')
  c.commit()
 except Exception:
  c.rollback();raise

if __name__=='__main__':
 import os
 os.umask(0o077)
 with closing(connect(sys.argv[1])) as db:
  with Path(sys.argv[2]).open('x',encoding='utf8') as out:export_tables(db,out)
