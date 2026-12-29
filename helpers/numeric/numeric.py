"""Numeric scripts. Syntax check in controller, execution only inside the socket service."""
import ast,json,math,sys
FUNCTIONS=dict(abs=abs,round=round,min=min,max=max,sum=sum,len=len,range=range,int=int,float=float,sqrt=math.sqrt)
ALLOWED=(ast.Module,ast.Assign,ast.AugAssign,ast.If,ast.IfExp,ast.For,ast.Break,ast.Continue,
 ast.Compare,ast.Lt,ast.LtE,ast.Gt,ast.GtE,ast.Eq,ast.NotEq,ast.Name,ast.Load,ast.Store,ast.Constant,
 ast.BinOp,ast.Add,ast.Sub,ast.Mult,ast.Div,ast.Mod,ast.FloorDiv,ast.UnaryOp,ast.USub,ast.UAdd,
 ast.Not,ast.BoolOp,ast.And,ast.Or,ast.Call,ast.List,ast.Subscript,ast.Tuple)
def validate(source):
 if not isinstance(source,str) or not 1<=len(source)<=4096:raise ValueError()
 tree=ast.parse(source)
 if len(list(ast.walk(tree)))>400:raise ValueError()
 for n in ast.walk(tree):
  if not isinstance(n,ALLOWED):raise ValueError()
  if isinstance(n,ast.Name) and (n.id.startswith('_') or isinstance(n.ctx,ast.Store) and n.id in FUNCTIONS):raise ValueError()
  if isinstance(n,ast.Call) and (not isinstance(n.func,ast.Name) or n.func.id not in FUNCTIONS):raise ValueError()
  if isinstance(n,ast.Constant) and type(n.value) not in (int,float,bool):raise ValueError()
 if not any(isinstance(n,ast.Name) and n.id=='result' and isinstance(n.ctx,ast.Store) for n in ast.walk(tree)):raise ValueError()
 return compile(tree,'workflow','exec')
if __name__=='__main__':
 try:
  req=json.loads(sys.stdin.buffer.readline(32768))
  scope={'__builtins__':FUNCTIONS,'x':float(req['x'])}
  exec(validate(req['source']),scope)
  v=scope['result']
  if type(v) not in (int,float) or not math.isfinite(v) or abs(v)>1e25:raise ValueError()
  print(json.dumps(dict(result=v)))
 except Exception:print('{}')
