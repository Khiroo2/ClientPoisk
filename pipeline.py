from collections import Counter
from datetime import datetime
import shutil
import json,os,subprocess,re,time
from pathlib import Path
from queue import Queue,Empty
from threading import Thread,Event
from urllib.parse import urlsplit
import engine as e
from social import profiles
from archive_view import map_links

ROOT=Path(__file__).resolve().parent

SOURCES=['2ГИС','Яндекс Карты','OpenStreetMap']
DEFAULT={'cities':'Самара','services':'Клининг','limit':50,'providers':[0,1],
         'site':True,'bot':True,'contact':True,'new':True,'night':False,'social':True}

def parts(value):
    out={}
    for s in re.split('[,;\n]+',value):
        s=' '.join(s.split())
        if s:out.setdefault(s.casefold(),s)
    return list(out.values())

def tasks(opts):
    cities,services=parts(opts['cities']),parts(opts['services'])
    if not cities or not services:raise ValueError('Укажите города и услуги через запятую.')
    if any(len(s)>85 for s in cities+services):raise ValueError('Слишком длинное название города или услуги.')
    if not opts['providers']:raise ValueError('Выберите источник.')
    if not str(opts['limit']).isdecimal() or not 1<=int(opts['limit'])<=2000:
        raise ValueError('Лимит на источник — от 1 до 2000.')
    return [(c,s) for c in cities for s in services]

def keys(row):
    ids=set()
    for net,name,_,_ in profiles(row['chat']):
        ids.add('social:'+net+':'+name.casefold())
    for number in re.split('[•;,/]',row['phone']):
        num=re.sub(r'\D','',number)
        if len(num)==10 or len(num)==11 and num[0] in '78':ids.add('p'+num[-10:])
    for contact in row['chat'].split(' • '):
        token=contact.strip().casefold().split('?')[0].rstrip('/')
        if token and token not in ('https://t.me','https://vk.com','https://wa.me'):
            ids.add('c'+token)
    if row.get('src'):ids.add('url:'+row['src'])
    if row.get('city') and row.get('addr') and row.get('name'):
        ids.add('a:'+str(tuple(e.norm(row[k]) for k in ('city','name','addr'))))
    return ids

def exclusions():
    db=e.connect()
    blocked={}
    try:
        for name,city,addr,phone,chat,site,src,status in db.execute('select name,city,address,phone,chat,site,source,status from firms'):
            causes=set()
            if site:causes.add('site')
            if e.has_bot(chat):causes.add('bot')
            if status!='Новый':causes.add('new')
            if status=='Не связываться':causes.add('ban')
            if not causes:continue
            for key in keys(dict(name=name,city=city,addr=addr,phone=phone,chat=chat,src=src if src.startswith('https://www.openstreetmap.org/') else '')):
                blocked.setdefault(key,set()).update(causes)
    finally:db.close()
    return blocked

def evaluate(records,blocked,opts):
    parent=list(range(len(records)))
    def find(i):
        while parent[i]!=i:
            parent[i]=parent[parent[i]]
            i=parent[i]
        return i
    seen={};groups={};identity=[]
    for i,r in enumerate(records):
        ids=keys(r)
        identity.append(ids)
        for k in ids:
            if k in seen:parent[find(seen[k])]=find(i)
            seen[k]=i
    for i in range(len(records)):groups.setdefault(find(i),[]).append(i)
    counts=Counter(duplicates=len(records)-len(groups))
    out=[]
    names=Counter((records[g[0]].get('city'),e.norm(records[g[0]]['name'])) for g in groups.values())
    for g in groups.values():
        items=[records[i] for i in g]
        ids=set().union(*(identity[i] for i in g))
        causes=set()
        for k in ids:
            if k in blocked:causes.update(blocked[k] if isinstance(blocked,dict) else {'ban'})
        if 'ban' in causes or opts['new'] and 'new' in causes:counts['old']+=1;continue
        if opts['site'] and ('site' in causes or any(x['site'] for x in items)):counts['site']+=1;continue
        if opts['site'] and any(x.get('uncertain') for x in items):counts['unknown']+=1;continue
        if opts['bot'] and ('bot' in causes or any(e.has_bot(x['chat']) for x in items)):counts['bot']+=1;continue
        if opts['contact'] and not any(x['phone'] or x['chat'] for x in items):counts['contact']+=1;continue
        if opts.get('social') and not any(profiles(x['chat']) for x in items):counts['social']+=1;continue
        def combine(k):
            return ' • '.join(dict.fromkeys(v for r in items for v in r.get(k,'').split(' • ') if v))
        row=items[0]
        if names[(row.get('city'),e.norm(row['name']))]>1:counts['similar']+=1
        out.append((row['name'],combine('phone'),combine('chat'),combine('addr'),
            ' + '.join(sorted({SOURCES[x['provider']] for x in items})),items))
    def priority(row):
        return (-max(int(v['reviews']) if str(v.get('reviews','')).isdigit() else 0 for v in row[5]),row[0].casefold())
    counts['found']=len(out)
    return sorted(out,key=priority),counts

def candidates(records,blocked):
    return evaluate(records,blocked,dict(DEFAULT,social=False))[0]

def save_json(path,value):
    temp=path.with_suffix('.tmp')
    temp.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8')
    temp.replace(path)

def osm_cards(city,service):
    db=e.connect()
    try:
        for name,place,address,phone,site,chat,src in db.execute('SELECT name,city,address,phone,site,chat,source FROM firms JOIN matches ON firms.id=matches.firm WHERE matches.q=?',(e.tag(city,service),)):
            yield dict(name=name,city=place,addr=address,phone=phone,site=bool(site),sites=[site] if site else [],chat=chat,src=src,provider=2)
    finally:db.close()

class Worker:
    def __init__(self,opts,notify,resume=None):
        self.opts=opts.copy()
        self.send=notify
        self.stop=Event()
        self.blocked=set()
        self.path=e.DB.parent/'queue-v4.json'
        self.state=resume or dict(options=self.opts,index=0,log=[],complete=False)
        self.plan=tasks(opts)

    def maps(self,city,service,active):
        args=[url if i in active else '-' for i,url in enumerate(map_links(city,service))]
        exe=shutil.which('node') or 'node'
        proc=subprocess.Popen([exe,str(ROOT/'maps.cjs'),*args],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
            env={**os.environ,'CLIENT_NIGHT':str(int(self.opts['night'])),'CLIENT_LIMIT':str(self.opts['limit'])},
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        q=Queue()
        def read():
            try:
                for line in proc.stdout:
                    try:q.put(json.loads(line))
                    except ValueError:pass
            finally:q.put(None)
        Thread(target=read,daemon=True).start()
        last=time.monotonic()
        try:
            while not self.stop.is_set():
                try:event=q.get(timeout=.25)
                except Empty:
                    if time.monotonic()-last>165:raise TimeoutError('Нет ответа Chrome')
                    continue
                if event is None:break
                last=time.monotonic()
                yield event
        finally:
            if proc.poll() is None:
                try:proc.stdin.close()
                except OSError:pass
                try:proc.wait(5)
                except subprocess.TimeoutExpired:proc.terminate();proc.wait()
            proc.stdout.close()

    def run(self):
        error=''
        try:
            save_json(self.path,self.state)
            for i,(city,service) in enumerate(self.plan):
                if i<self.state['index']:
                    if 2 in self.opts['providers']:
                        for card in osm_cards(city,service):self.send(dict(card=card,city=city,service=service))
                    continue
                if self.stop.is_set():break
                active=set(self.opts['providers'])-self.blocked
                if not active:break
                prefix=f'{i+1}/{len(self.plan)}   {city} • {service}'
                self.send(dict(task=prefix))
                result={}
                if active & {0,1}:
                    try:
                        for ev in self.maps(city,service,active):
                            if ev.get('blocked'):self.blocked.add(ev['id'])
                            if ev.get('finished'):result[SOURCES[ev['id']]]=ev['msg']
                            if 'error' in ev:result['Chrome']=ev['error'];self.blocked.update([0,1])
                            self.send(dict(ev,city=city,service=service))
                    except (OSError,TimeoutError) as err:
                        result['Chrome']=str(err);self.blocked.update([0,1])
                    for j in active & {0,1}:
                        if SOURCES[j] not in result:
                            self.blocked.add(j)
                            result[SOURCES[j]]='поиск прерван'
                if 2 in active and not self.stop.is_set():
                    db=e.connect()
                    try:
                        def limited(c,s,stop,report):
                            return e.osm.fetch(c,s,stop,report)[:int(self.opts['limit'])]
                        counts=e.search(db,city,service,self.stop,lambda msg:self.send(dict(id=2,msg=msg)),limited)
                        result['OSM']=f'Новых {counts[0]}, совпадений {counts[1]}, пропущено {counts[2]}'
                        for card in osm_cards(city,service):self.send(dict(card=card,city=city,service=service))
                    except Exception as err:
                        result['OSM']=str(err)[:160]
                        if 'Лимит' in str(err):self.blocked.add(2)
                    finally:db.close()
                if self.stop.is_set():break
                self.state['log'].append([prefix,result])
                self.send(dict(summary=result))
                if not (set(self.opts['providers'])-self.blocked):break
                self.state['index']=i+1
                save_json(self.path,self.state)
                if i+1<len(self.plan) and self.stop.wait(3):break
            self.state['complete']=self.state['index']==len(self.plan)
            save_json(self.path,self.state)
        except Exception as err:error=str(err)[:130]
        self.send(dict(end=True,error=error,complete=self.state['complete'],blocked=sorted(self.blocked),log=self.state['log']))
