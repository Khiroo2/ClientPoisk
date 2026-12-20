import csv, json, sqlite3, re, zipfile, tempfile
from pathlib import Path
import osm
import identity as ident
from threading import Lock

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'data'
DB = DATA / 'companies.sqlite'
COLS = ['Компания','Город','Адрес','Телефон','Сайт','Связь','Источник','Статус']
SCHEMA_VERSION=43
_SCHEMA_LOCK=Lock()

def connect(path=None):
    target=Path(path or DB)
    target.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(target,timeout=10)
    db.execute("PRAGMA busy_timeout=10000")
    with _SCHEMA_LOCK:
        if db.execute("PRAGMA user_version").fetchone()[0]<SCHEMA_VERSION:
            # Back up before the first migration; do not overwrite a prior backup.
            if path is None and db.execute("SELECT 1 FROM sqlite_master WHERE name='firms'").fetchone():
                backup=target.with_name('before-4.3.sqlite')
                if not backup.exists():
                    copy=sqlite3.connect(backup)
                    try:db.backup(copy)
                    finally:copy.close()
            try:
                db.executescript("""
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS firms(id INTEGER PRIMARY KEY,name,city,address,phone,site,chat,source,status DEFAULT 'Новый');
                CREATE TABLE IF NOT EXISTS aliases(k TEXT PRIMARY KEY,firm INTEGER);
                CREATE TABLE IF NOT EXISTS osm_runs(q TEXT PRIMARY KEY,city,service,offset,body,done);
                CREATE TABLE IF NOT EXISTS matches(q,firm,PRIMARY KEY(q,firm));
                CREATE TABLE IF NOT EXISTS sources(firm INTEGER,src TEXT,PRIMARY KEY(firm,src));
                CREATE TABLE IF NOT EXISTS identity_claims(k TEXT NOT NULL,firm INTEGER NOT NULL,PRIMARY KEY(k,firm));
                CREATE INDEX IF NOT EXISTS identity_firm ON identity_claims(firm);
                CREATE TABLE IF NOT EXISTS review_conflicts(source TEXT NOT NULL,row_number INTEGER NOT NULL,reason TEXT NOT NULL,payload TEXT NOT NULL,PRIMARY KEY(source,row_number,payload));
                CREATE INDEX IF NOT EXISTS matches_firm ON matches(firm);
                INSERT OR IGNORE INTO sources SELECT id,source FROM firms WHERE source!='';
                """)
                if not any(r[1]=='src' for r in db.execute('PRAGMA table_info(matches)')):
                    db.execute("ALTER TABLE matches ADD COLUMN src TEXT NOT NULL DEFAULT ''")
                for i,*row in db.execute('SELECT id,name,city,address,phone,site,chat,source FROM firms').fetchall():
                    card=ident.record(row)
                    sites,links=ident.site_contacts(card['site'])
                    if sites!=card['site'] or links:
                        card['chat']=ident.join([card['chat'],links])
                        db.execute('UPDATE firms SET site=?,chat=? WHERE id=?',(sites,card['chat'],i))
                    keys=ident.strong(card)|ident.weak(card)
                    for (src,) in db.execute('SELECT src FROM sources WHERE firm=?',(i,)):
                        key=ident.source_key(src)
                        if key:keys.add(key)
                    for (k,) in db.execute('SELECT k FROM aliases WHERE firm=?',(i,)):
                        # Preserve historical phones and exact map IDs, not legacy
                        # host aliases that could incorrectly merge branches.
                        if k.startswith('tel:'):keys.add('p'+k[4:])
                        elif k.startswith(('gis:','ym:','addr:')):keys.add(k)
                        elif ident.source_key(k):keys.add(ident.source_key(k))
                        elif k.startswith('contact:'):keys.update(ident.weak({'chat':k[8:]}))
                    db.executemany('INSERT OR IGNORE INTO identity_claims VALUES(?,?)',[(k,i) for k in keys])
                db.execute("""UPDATE matches SET src=COALESCE(
                    (SELECT src FROM sources WHERE firm=matches.firm AND src LIKE 'https://www.openstreetmap.org/%' ORDER BY src LIMIT 1),'')
                    WHERE src=''""")
                db.execute(f'PRAGMA user_version={SCHEMA_VERSION}')
                db.commit()
            except Exception:
                db.rollback();db.close();raise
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
    row=[str(v or '').strip() for v in row]
    name,city,addr,phone,site,chat,src=row
    if not name:return 2
    if status not in ('Новый','Написали','Не связываться'):status='Новый'
    site,links=ident.site_contacts(site)
    row=[name,city,addr,phone,site,ident.join([chat,links]),src]
    card=ident.record(row)
    strong=ident.strong(card)
    if uid:strong.add('gis:'+uid)
    weak=ident.weak(card)
    if not db.in_transaction:db.execute('BEGIN IMMEDIATE')
    def lookup(keys):
        return {i for k in keys for (i,) in db.execute('SELECT firm FROM identity_claims WHERE k=?',(k,))}
    ids=lookup(strong)
    if len(ids)>1:return 2
    if not ids:
        for i in lookup(weak):
            old=db.execute('SELECT name,city,address,phone,site,chat,source FROM firms WHERE id=?',(i,)).fetchone()
            if old and ident.compatible(ident.record(old),card):ids.add(i)
        if len(ids)>1:return 2
    if ids:
        i=ids.pop()
        old=db.execute('SELECT name,city,address,phone,site,chat,source FROM firms WHERE id=?',(i,)).fetchone()
        if not old:return 2
        # Observed newer non-empty fields win; retain multiple contacts and
        # their identifiers so historical exclusion rules remain effective.
        new=[row[0] or old[0], row[1] or old[1],row[2] or old[2],
             ident.join([row[3],old[3]]),row[4] or old[4],
             ident.join([row[5],old[5]]),row[6] if ident.source_key(row[6]) else old[6] or row[6]]
        db.execute('UPDATE firms SET name=?,city=?,address=?,phone=?,site=?,chat=?,source=? WHERE id=?',new+[i])
        result=1
    else:
        i=db.execute('INSERT INTO firms(name,city,address,phone,site,chat,source,status) VALUES(?,?,?,?,?,?,?,?)',row+[status]).lastrowid
        result=0
    if status=='Не связываться' or (status!='Новый' and db.execute('SELECT status FROM firms WHERE id=?',(i,)).fetchone()[0]=='Новый'):
        db.execute('UPDATE firms SET status=? WHERE id=?',(status,i))
    db.executemany('INSERT OR IGNORE INTO identity_claims VALUES(?,?)',[(k,i) for k in strong|weak])
    # Old alias table is retained for compatibility, but is no longer the
    # decision maker for shared phone numbers.
    if src:db.execute('INSERT OR IGNORE INTO sources VALUES(?,?)',(i,src))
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
        channels=['связь','telegram','телеграм','вконтакте','вк','vk','e-mail','email','почта или чат','telegram-бот','бот','whatsapp']
        contacts=ident.join(ident.contact_value(v,h) for h,v in zip(headers,line) if v and h in channels)
        def get_all(options):
            return ident.join(str(v).strip() for h,v in zip(headers,line) if v and h in options.split('|'))
        row=[get(fields),get('город|city'),get('адрес|address'),get_all('телефон|phone|телефон компании|телефоны|phones'),
             get_all('веб-сайт|сайт|website|site|сайты|websites'),contacts,src]
        row[6]=row[6].split(' © OpenStreetMap contributors')[0]
        row=[v[1:] if v.startswith(("'+","'=","'-","'@")) else v for v in row]
        result=put(db,row,m[1] if m else '',get('статус') or 'Новый')
        counts[result]+=1
        if result==2:
            reason='Конфликт идентификаторов или пустое название; запись не объединена'
            db.execute('INSERT OR IGNORE INTO review_conflicts VALUES(?,?,?,?)',(str(path.name),n+1,reason,json.dumps([*row,get('статус') or 'Новый'],ensure_ascii=False)))
            report(f'Строка {n+1}: {reason}. См. «Конфликты» в базе.')
        if n%50==0:
            db.commit()
            report(f'Прочитано строк: {n}')
    db.commit()
    return counts

def tag(city,service,limit=None,run_id=None):
    base=city.strip().casefold()+' • '+service.strip().casefold()
    if limit is not None:base+=f' • лимит={int(limit)}'
    if run_id:base+=' • запуск='+run_id
    return base

def search(db,city,service,stop,report,request=osm.fetch,*,limit=None,resume=True,run_id=None):
    q=tag(city,service,limit,run_id)
    run=db.execute('SELECT offset,body,done FROM osm_runs WHERE q=?',(q,)).fetchone()
    counts=[0,0,0]
    if resume and run and not run[2]:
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
                if result==2:
                    db.execute('INSERT OR IGNORE INTO review_conflicts VALUES(?,?,?,?)',(row[-1],0,'Конфликт OSM: запись не объединена',json.dumps(row,ensure_ascii=False)))
                else:
                    key=ident.source_key(row[-1])
                    db.execute('INSERT OR REPLACE INTO matches(q,firm,src) SELECT ?,firm,? FROM identity_claims WHERE k=?',(q,row[-1],key))
            start+=len(batch)
            db.execute('UPDATE osm_runs SET offset=? WHERE q=?',(start,q))
        report(f'Сохранено {start} из {len(items)} • новых {counts[0]} • совпадений {counts[1]}')
    with db:
        db.execute("UPDATE osm_runs SET done=1,body='' WHERE q=?",(q,))
    if not items:report('Совпадений в OpenStreetMap нет.')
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

def backup(path):
    """Export a consistent private backup; do not upload or publish it."""
    dest=Path(path)
    if dest.suffix.lower()!='.zip':raise ValueError('Выберите файл ZIP.')
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        snapshot=Path(tmp)/'companies.sqlite'
        db=connect()
        copy=sqlite3.connect(snapshot)
        try:db.backup(copy)
        finally:copy.close();db.close()
        archive=Path(tmp)/'backup.zip'
        with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
            z.write(snapshot,'companies.sqlite')
            for name in ('queue-v5.json','queue-v4.json'):
                q=DB.parent/name
                if q.is_file():z.write(q,name)
        archive.replace(dest)
