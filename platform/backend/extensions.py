"""Trusted, locally deployed query extensions. Input is a sanitized snapshot."""
def health(snapshot):
 rows=snapshot['devices']
 return [dict(total=len(rows),online=sum(x['online'] for x in rows),paused=sum(x['paused'] for x in rows))]
SOURCES={'summary':(['total','online','paused'],health)}
