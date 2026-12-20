"""Conservative, shared identifiers for business cards and the local database."""
import re
from urllib.parse import urlsplit

def norm(value):
    return re.sub(r'\W+', '', str(value or '').casefold().replace('ё','е'))

def parts(value):
    return [x.strip() for x in re.split(r'\s*•\s*|[;,|\n]', str(value or '')) if x.strip()]

def phones(value):
    result=set()
    for part in re.split(r'\s*•\s*|[;,/|\n]',str(value or '')):
        n=re.sub(r'\D','',part)
        if len(n)==11 and n[0] in '78': n=n[1:]
        if 7<=len(n)<=15:result.add(n)
    return result

SOCIAL={'vk.com':'vk.com','vk.ru':'vk.com','vk.me':'vk.com',
        't.me':'t.me','telegram.me':'t.me','wa.me':'wa.me',
        'ok.ru':'ok.ru','max.ru':'max.ru','instagram.com':'instagram.com',
        'whatsapp.com':'wa.me','api.whatsapp.com':'wa.me'}

def url(value):
    v=str(value or '').strip()
    if not v:return None
    try:
        p=urlsplit(v if '://' in v else 'https://'+v)
        host=(p.hostname or '').casefold().removeprefix('www.').removeprefix('m.')
        if p.scheme not in ('http','https') or '.' not in host:return None
        return host,p.path.rstrip('/')
    except ValueError:return None

def source_key(value):
    if not str(value or '').startswith(('http://','https://')):return None
    p=url(value)
    if not p:return None
    host,path=p
    if host=='2gis.ru' or host.startswith('2gis.'):
        m=re.search(r'/firm/(\d+)(?:/|$)',path)
        if m:return 'gis:'+m[1]
    if host in ('yandex.ru','yandex.com','ya.ru'):
        m=re.search(r'/org/(?:[^/]+/)?(\d+)(?:/|$)',path)
        if m:return 'ym:'+m[1]
    if host=='openstreetmap.org' and re.fullmatch(r'/(node|way|relation)/\d+',path):
        return 'osm:'+path.lstrip('/')
    return None

def contact_value(value,kind=''):
    s=str(value or '').strip()
    if not s or s.casefold() in ('нет','—','-','n/a','null'):return ''
    if kind in ('telegram','телеграм','telegram-бот','бот','vk','вконтакте','вк'):
        if re.fullmatch(r'@?[a-zA-Z0-9_.-]+',s):
            return ('https://vk.com/' if kind in ('vk','вконтакте','вк') else 'https://t.me/')+s.lstrip('@')
    return s

def site_contacts(value):
    sites=[];contacts=[]
    for part in parts(value):
        p=url(part)
        if not p:continue
        host,path=p
        if host in SOCIAL:
            if path:contacts.append('https://'+SOCIAL[host]+path)
        elif not source_key(part):
            sites.append(part)
    return join(sites),join(contacts)

def join(values):
    out={}
    for v in values:
        for x in parts(v):
            out.setdefault(x.casefold(),x)
    return ' • '.join(out.values())

def strong(row):
    result=set()
    src=source_key(row.get('src'))
    if src:result.add(src)
    if all(norm(row.get(k)) for k in ('name','city','addr')):
        result.add('addr:'+repr(tuple(norm(row.get(k)) for k in ('name','city','addr'))))
    return result

def weak(row):
    ids={'p'+n for n in phones(row.get('phone'))}
    for c in parts(row.get('chat')):
        p=url(c)
        if p and p[0] in SOCIAL and p[1]:
            ids.add('c:'+SOCIAL[p[0]]+p[1].casefold())
        elif re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+',c):
            ids.add('c:'+c.casefold())
    return ids

def compatible(a,b):
    # A shared phone/profile alone does not establish that different branches
    # or businesses are one entity. Missing data can be filled, not contradicted.
    for field in ('city','addr','name'):
        left,right=norm(a.get(field)),norm(b.get(field))
        if left and right and left!=right:return False
    return True

def record(row):
    return dict(zip(('name','city','addr','phone','site','chat','src'),row[:7]))
