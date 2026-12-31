"""Restricted SSH command installed on the NAS, no arbitrary paths."""
import os,re,sys,hashlib,stat,tempfile
op,key=os.environ.get('SSH_ORIGINAL_COMMAND','').split()
if op not in ('get','put','delete') or not re.fullmatch('[0-9a-f]{32}-[0-9a-f]{64}',key):sys.exit(1)
root=os.environ['OBSERVE_NAS_STORE_ROOT']
if root=='/' or not os.path.isabs(root):sys.exit(1)
if os.path.realpath(root)!=root:sys.exit(1)
os.chdir(root)
os.umask(0o077)
checksum=key[33:]
def valid(data):
 return len(data)<=8388608 and hashlib.sha256(data).hexdigest()==checksum
if op=='put':
 data=sys.stdin.buffer.read(8388609)
 if not valid(data):sys.exit(2)
 with tempfile.NamedTemporaryFile(dir='.',delete=False) as tmp:
  tmp.write(data);tmp.flush();os.fsync(tmp.fileno())
 try:
  try:os.link(tmp.name,key)
  except FileExistsError:pass
 finally:os.unlink(tmp.name)
try:fd=os.open(key,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
except FileNotFoundError:sys.exit(0 if op=='delete' else 3)
if not stat.S_ISREG(os.fstat(fd).st_mode):sys.exit(4)
if op=='delete':
 os.close(fd);os.unlink(key);sys.exit(0)
with os.fdopen(fd,'rb') as file:data=file.read(8388609)
if not valid(data):sys.exit(5)
if op=='get':sys.stdout.buffer.write(data)
else:print(checksum)
