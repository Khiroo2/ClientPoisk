import csv, json, sqlite3, re, zipfile
from pathlib import Path
import osm
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'data'
DB = DATA / 'companies.sqlite'
COLS = ['Компания','Город','Адрес','Телефон','Сайт','Связь','Источник','Статус']
def connect(path=None):
    if path is None: DB.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(path or DB)
    if path is None and not db.execute("SELECT 1 FROM sqlite_master WHERE name='osm_runs'").fetchone() and db.execute("SELECT 1 FROM sqlite_master WHERE name='firms'").fetchone():
        backup=DB.with_name('before-update.sqlite')
        if not backup.exists():
            copy=sqlite3.connect(backup)
            try: db.backup(copy)
            finally: copy.close()
    db.executescript("""
    CREATE TABLE IF NOT EXISTS firms(id INTEGER PRIMARY KEY,name,city,address,phone,site,chat,source,status DEFAULT 'Новый');
    CREATE TABLE IF NOT EXISTS aliases(k TEXT PRIMARY KEY,firm INTEGER);
    CREATE TABLE IF NOT EXISTS osm_runs(q TEXT PRIMARY KEY,city,service,offset,body,done);
    CREATE TABLE IF NOT EXISTS matches(q,firm,PRIMARY KEY(q,firm));
    CREATE TABLE IF NOT EXISTS sources(firm INTEGER,src TEXT,PRIMARY KEY(firm,src));
    INSERT OR IGNORE INTO sources SELECT id,source FROM firms WHERE source!='';
    """)
    return db

def norm(s):
    return re.sub(r'\W+', '', s.casefold().replace('ё','е'))

def has_bot(text):
    return bool(re.search(r'(?:^|\s|@|(?:t\.me|telegram\.me)/)[a-z0-9_]+bot(?=$|[\s/?#,;])',text,re.I))

def ingest_many(db,paths,stop,report):
    counts=[0,0,0]
    for path in paths:
        if stop.is_set(): break
        report('Импорт • '+path.name)
        try:
            batch=ingest(db,path,stop,report)
        except ValueError as err:
            raise ValueError(f'{path.name}: {err} Уже сохранено новых: {counts[0]}') from err
        counts=[a+b for a,b in zip(counts,batch)]
    return counts

def put(db,row,uid='',status='Новый'):
    name,city,addr,phone,site,chat,src=row
    if not name: return 2
    keys=[]
    if uid: keys.append('gis:'+uid)
    ym=re.search(r'yandex\.(?:ru|com)/maps/org/(?:[^/]+/)?(\d+)',src)
    if ym: keys.append('ym:'+ym[1])
    if src.startswith('https://www.openstreetmap.org/'): keys.append(src)
    if addr: keys.append('addr:'+repr(tuple(map(norm,(name,city,addr)))))
    digits=re.sub(r'\D','',re.split('[,;/|]',phone)[0])
    if len(digits)==11 and digits[0] in '78': digits=digits[1:]
    if 7<=len(digits)<=15: keys.append('tel:'+digits)
    if site:
        try: host=urlsplit(site if '://' in site else '//'+site).hostname
        except ValueError: host=None
        if host and '.' in host and host not in ('vk.com','t.me','wa.me','2gis.ru','ok.ru','taplink.cc'):
            keys.append('host:'+host.removeprefix('www.'))
    if chat: keys.append('contact:'+chat.casefold())
    if not keys: keys.append('weak:'+repr((norm(name),norm(city),src)))
    ids={x[0] for k in keys for x in db.execute('SELECT firm FROM aliases WHERE k=?',(k,))}
    if len(ids)>1: return 2
    if ids:
        i=ids.pop()
        old=db.execute('SELECT name,city,address,phone,site,chat,source FROM firms WHERE id=?',(i,)).fetchone()
        if chat and old[5] and chat.casefold() not in old[5].casefold():
            old=list(old)
            old[5]+=' • '+chat
        db.execute('UPDATE firms SET name=?,city=?,address=?,phone=?,site=?,chat=?,source=? WHERE id=?',
                   [a or b for a,b in zip(old,row)]+[i])
        result=1
    else:
        i=db.execute('INSERT INTO firms(name,city,address,phone,site,chat,source,status) VALUES(?,?,?,?,?,?,?,?)',row+[status]).lastrowid
        result=0
    if status=='Не связываться' or (status!='Новый' and db.execute('SELECT status FROM firms WHERE id=?',(i,)).fetchone()[0]=='Новый'):
        db.execute('UPDATE firms SET status=? WHERE id=?',(status,i))
    db.executemany('INSERT OR IGNORE INTO aliases VALUES(?,?)',[(k,i) for k in keys])
    if src: db.execute('INSERT OR IGNORE INTO sources VALUES(?,?)',(i,src))
    return result

def rows(path):
    if zipfile.is_zipfile(path):
        from openpyxl import load_workbook
        with path.open('rb') as f:
            book=load_workbook(f,read_only=True,data_only=True)
            try: yield from book.worksheets[0].values
            finally: book.close()
    else:
        with path.open('rb') as f: sample=f.read(4096)
        try: sample.decode('utf-8-sig',errors='strict'); enc='utf-8-sig'
        except UnicodeDecodeError:
            import codecs
            try: codecs.getincrementaldecoder('utf8')().decode(sample); enc='utf-8-sig'
            except UnicodeDecodeError: enc='cp1251'
        with path.open(encoding=enc,newline='') as f:
            line=f.readline()
            f.seek(0)
            yield from csv.reader(f,delimiter=max(';\t,',key=line.count))

def ingest(db,path,stop,report):
    it=rows(path)
    headers=[re.sub(r'[\s_]*\d+$','',str(h).lower().strip()) for h in next(it,[])]
    fields='компания|название|наименование|name|организация|фирма|название организации|название компании|title'
    if not set(fields.split('|')).intersection(headers):
        raise ValueError('Не вижу столбец с названием компании в первой строке.')
    counts=[0,0,0]
    for n,line in enumerate(it,1):
        if stop.is_set(): break
        if not any(line): continue
        def get(options):
            return next((str(v).strip() for h,v in zip(headers,line) if v and h in options.split('|')),'')
        src=get('источник|источник (url)|ссылка|url|ссылка на карточку|ссылка на организацию') or path.name
        m=re.search(r'2gis\.\w+/(?:[^/]+/)?firm/(\d+)',src)
        channels=['связь','telegram','телеграм','вконтакте','vk','e-mail','email','почта или чат','telegram-бот','бот','whatsapp']
        contacts=' • '.join(dict.fromkeys(str(v).strip() for h,v in zip(headers,line) if v and h in channels))
        row=[get(fields),get('город|city'),get('адрес|address'),get('телефон|phone|телефон компании|телефоны|phones'),
             get('веб-сайт|сайт|website|site|сайты|websites'),contacts,src]
        row[6]=row[6].split(' © OpenStreetMap contributors')[0]
        row=[v[1:] if v.startswith(("'+","'=","'-","'@")) else v for v in row]
        counts[put(db,row,m[1] if m else '',get('статус') or 'Новый')]+=1
        if n%50==0:
            db.commit()
            report(f'Прочитано строк: {n}')
    db.commit()
    return counts

def tag(city,service):
    return city.strip().casefold()+' • '+service.strip().casefold()

def search(db,city,service,stop,report,request=osm.fetch):
    q=tag(city,service)
    run=db.execute('SELECT offset,body,done FROM osm_runs WHERE q=?',(q,)).fetchone()
    counts=[0,0,0]
    if run and not run[2]:
        start,items=run[0],json.loads(run[1])
    else:
        items=request(city,service,stop,report)
        if stop.is_set(): return counts
        start=0
        with db:
            db.execute('DELETE FROM matches WHERE q=?',(q,))
            db.execute('INSERT OR REPLACE INTO osm_runs VALUES(?,?,?,?,?,?)',(q,city,service,0,json.dumps(items,ensure_ascii=False),0))
    while start<len(items):
        if stop.is_set(): return counts
        batch=items[start:start+20]
        with db:
            for item in batch:
                row=osm.record(city,item)
                result=put(db,row)
                counts[result]+=1
                if result!=2:
                    db.execute('INSERT OR IGNORE INTO matches SELECT ?,firm FROM aliases WHERE k=?',(q,row[-1]))
            start+=len(batch)
            db.execute('UPDATE osm_runs SET offset=? WHERE q=?',(start,q))
        report(f'Сохранено {start} из {len(items)} • новых {counts[0]} • совпадений {counts[1]}')
    with db:
        db.execute("UPDATE osm_runs SET done=1,body='' WHERE q=?",(q,))
    if not items: raise ValueError('Совпадений в OpenStreetMap нет. Попробуйте другое название услуги.')
    return counts

def export(path,records):
    with open(path,'w',encoding='utf-8-sig',newline='') as f:
        out=csv.writer(f,delimiter=';')
        out.writerow(COLS)
        for row in records:
            if row[6].startswith('https://www.openstreetmap.org/'):
                row=list(row)
                row[6]+=' © OpenStreetMap contributors, ODbL https://osm.org/copyright'
            out.writerow(["'"+v if v.lstrip().startswith(('=','+','-','@')) else v for v in row])
