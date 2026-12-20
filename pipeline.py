from collections import Counter
from datetime import datetime
import shutil
import json,os,subprocess,re,time,uuid
from pathlib import Path
from queue import Queue,Empty
from threading import Thread,Event
from urllib.parse import urlsplit
import engine as e
import identity as ident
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
    return ident.strong(row)|ident.weak(row)

class Exclusions:
    def __init__(self):
        self.by_strong={}
        self.by_weak={}
    def causes(self,row):
        causes=set()
        for key in ident.strong(row):
            for _,_,reasons in self.by_strong.get(key,[]):causes.update(reasons)
        candidates={}
        for key in ident.weak(row):
            for i,old,reasons in self.by_weak.get(key,[]):
                if ident.compatible(row,old):candidates[i]=reasons
        # A weak shared contact must not exclude multiple possible companies.
        if len(candidates)==1:causes.update(next(iter(candidates.values())))
        return causes

def exclusions():
    db=e.connect()
    blocked=Exclusions()
    try:
        by_firm={}
        for i,name,city,addr,phone,chat,site,src,status in db.execute('select id,name,city,address,phone,chat,site,source,status from firms'):
            causes=set()
            if site:causes.add('site')
            if e.has_bot(chat):causes.add('bot')
            if status!='Новый':causes.add('new')
            if status=='Не связываться':causes.add('ban')
            by_firm[i]=(i,dict(name=name,city=city,addr=addr,phone=phone,chat=chat,src=src),causes)
        for key,i in db.execute('SELECT k,firm FROM identity_claims'):
            entry=by_firm.get(i)
            if entry:
                dest=blocked.by_weak if key.startswith(('p','c:')) else blocked.by_strong
                dest.setdefault(key,[]).append(entry)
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
    signatures={i:[{ident.norm(r.get(k))}-{''} for k in ('name','city','addr')] for i,r in enumerate(records)}
    sizes={i:1 for i in range(len(records))}
    def merge(a,b,strict):
        a,b=find(a),find(b)
        if a==b:return
        merged=[x|y for x,y in zip(signatures[a],signatures[b])]
        if strict and any(len(x)>1 for x in merged):return
        if sizes[a]>sizes[b]:a,b=b,a
        parent[a]=b;sizes[b]+=sizes.pop(a);signatures[b]=merged;signatures.pop(a)
    for i,r in enumerate(records):
        strong,weak=ident.strong(r),ident.weak(r)
        identity.append(strong|weak)
        for k in strong:
            prior={find(j) for j in seen.get(k,())}
            for j in prior:merge(j,i,False)
            seen[k]={find(j) for j in prior|{i}}
        for k in weak:
            # Scope by name and check the whole group to avoid transitive
            # contact matches between incompatible branches.
            key=(k,ident.norm(r.get('name')))
            prior={find(j) for j in seen.get(key,())}
            for j in prior:merge(j,i,True)
            seen[key]={find(j) for j in prior|{i}}
    for i in range(len(records)):groups.setdefault(find(i),[]).append(i)
    counts=Counter(duplicates=len(records)-len(groups))
    out=[]
    names=Counter((records[g[0]].get('city'),e.norm(records[g[0]]['name'])) for g in groups.values())
    for g in groups.values():
        items=[records[i] for i in g]
        ids=set().union(*(identity[i] for i in g))
        causes=set()
        if isinstance(blocked,Exclusions):
            for item in items:causes.update(blocked.causes(item))
        else:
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

def osm_cards(city,service,limit=None,run_id=None):
    db=e.connect()
    try:
        for i,name,place,address,phone,site,chat,src in db.execute(
                'SELECT firms.id,name,city,address,phone,site,chat,matches.src FROM firms JOIN matches ON firms.id=matches.firm WHERE matches.q=? ORDER BY firms.id',
                (e.tag(city,service,limit,run_id),)):
            # An import filename is never the identity of an OSM card.
            yield dict(name=name,city=place,addr=address,phone=phone,site=bool(site),
                       sites=ident.parts(site),chat=chat,src=src,firm_id=i,provider=2)
    finally:db.close()

QUEUE_NAME='queue-v5.json'
def load_queue(path):
    try:
        data=json.loads(path.read_text(encoding='utf8'))
        if not isinstance(data,dict) or not isinstance(data.get('options'),dict):return {}
        if not isinstance(data.get('jobs'),dict):
            # Old v4 recorded only a shared index and could incorrectly mark
            # failed sources completed. Keep parameters, not that assertion.
            data=dict(options=data['options'],jobs={},index=0,log=[],complete=bool(data.get('complete')),legacy=True)
        return data
    except (OSError,ValueError):return {}

def cached_cards(state):
    if not state.get('cache_ready') or not state.get('run_id'):return
    db=e.connect()
    try:
        for payload, in db.execute('SELECT payload FROM last_cards WHERE run=? ORDER BY rowid',(state['run_id'],)):
            yield json.loads(payload)
    finally:db.close()

class Worker:
    def __init__(self,opts,notify,resume=None):
        self.opts=opts.copy()
        self.send=notify
        self.stop=Event()
        self.blocked=set()
        self.path=e.DB.parent/QUEUE_NAME
        self.resuming=resume is not None
        self.state=resume if resume is not None else dict(options=self.opts,index=0,log=[],complete=False,jobs={})
        self.state.setdefault('jobs',{})
        self.state.setdefault('run_id',uuid.uuid4().hex)
        self.state.setdefault('log',[])
        self.plan=tasks(opts)

    def job_key(self,index,provider):return f'{index}:{provider}'

    def checkpoint(self):
        jobs=self.state['jobs']
        remaining=[i for i in range(len(self.plan)) if any(jobs.get(self.job_key(i,j))!='done' for j in self.opts['providers'])]
        self.state['index']=remaining[0] if remaining else len(self.plan)
        self.state['complete']=not remaining
        save_json(self.path,self.state)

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
        jobs=self.state['jobs']
        cache=None
        try:
            cache=e.connect()
            with cache:
                cache.execute('CREATE TABLE IF NOT EXISTS last_cards(run TEXT, job TEXT, src TEXT, payload TEXT, PRIMARY KEY(run,job,src))')
                cache.execute('DELETE FROM last_cards WHERE run<>?',(self.state['run_id'],))
                if not self.opts.get('remember'):
                    cache.execute('DELETE FROM last_cards')
            self.state['cache_ready']=bool(self.opts.get('remember'))
            self.checkpoint()
            for i,(city,service) in enumerate(self.plan):
                if self.stop.is_set():break
                done={j for j in self.opts['providers'] if jobs.get(self.job_key(i,j))=='done'}
                if 2 in done:
                    for card in osm_cards(city,service,self.opts['limit'],self.state['run_id']):self.send(dict(card=card,city=city,service=service))
                active=set(self.opts['providers'])-done-self.blocked
                if not active:continue
                prefix=f'{i+1}/{len(self.plan)}   {city} • {service}'
                self.send(dict(task=prefix))
                result={}
                if active & {0,1}:
                    try:
                        for ev in self.maps(city,service,active):
                            if 'card' in ev and self.opts.get('remember'):
                                card=ev['card']
                                src=card.get('src') or json.dumps([card.get(k) for k in ('name','addr','phone')])
                                payload=json.dumps(dict(id=ev['id'],card=card,city=city,service=service,
                                    date=datetime.now().strftime('%d.%m.%Y')),ensure_ascii=False)
                                with cache:
                                    cache.execute('INSERT OR REPLACE INTO last_cards VALUES(?,?,?,?)',
                                        (self.state['run_id'],self.job_key(i,ev['id']),src,payload))
                            if ev.get('blocked'):self.blocked.add(ev['id'])
                            if ev.get('finished'):
                                j=ev['id'];result[SOURCES[j]]=ev['msg']
                                jobs[self.job_key(i,j)]='done' if ev.get('ok',False) else 'retry'
                                self.checkpoint()
                            if 'error' in ev:result['Chrome']=ev['error'];self.blocked.update(active & {0,1})
                            self.send(dict(ev,city=city,service=service))
                    except (OSError,TimeoutError) as err:
                        result['Chrome']=str(err);self.blocked.update(active & {0,1})
                    for j in active & {0,1}:
                        if SOURCES[j] not in result:
                            self.blocked.add(j)
                            jobs[self.job_key(i,j)]='retry'
                            result[SOURCES[j]]='поиск прерван'
                if 2 in active and not self.stop.is_set():
                    db=None
                    try:
                        db=e.connect()
                        def limited(c,s,stop,report):
                            return e.osm.fetch(c,s,stop,report)[:int(self.opts['limit'])]
                        counts=e.search(db,city,service,self.stop,lambda msg:self.send(dict(id=2,msg=msg)),limited,
                                        limit=self.opts['limit'],resume=self.resuming,run_id=self.state['run_id'])
                        result['OSM']=f'Новых {counts[0]}, совпадений {counts[1]}, пропущено {counts[2]}'
                        for card in osm_cards(city,service,self.opts['limit'],self.state['run_id']):self.send(dict(card=card,city=city,service=service))
                        jobs[self.job_key(i,2)]='retry' if self.stop.is_set() else 'done'
                    except Exception as err:
                        result['OSM']=str(err)[:160]
                        jobs[self.job_key(i,2)]='retry'
                        if 'Лимит' in str(err):self.blocked.add(2)
                    finally:
                        if db:db.close()
                self.state['log'].append([prefix,result])
                self.send(dict(summary=result))
                self.checkpoint()
                if self.stop.is_set():break
                if i+1<len(self.plan) and self.stop.wait(3):break
            self.checkpoint()
        except Exception as err:
            error=str(err)[:130]
            self.state['complete']=False
        finally:
            if cache is not None:cache.close()
        self.send(dict(end=True,error=error,complete=self.state['complete'],blocked=sorted(self.blocked),log=self.state['log']))
