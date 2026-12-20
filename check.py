from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import engine as e
import app
import time,sys
HEADLESS="--headless" in sys.argv
from unittest.mock import patch
from openpyxl import Workbook

def batch(*args):
    return [dict(type='node',id=i,tags={'name':f'Тест {i}'}) for i in range(420)]
stop=Event()
def noop(s): pass
with TemporaryDirectory() as d:
    e.DB=Path(d)/'db'
    db=e.connect()
    def count(): return db.execute('select count(*) from firms').fetchone()[0]
    def failure(text):
        if count()==360: raise TimeoutError
    try: e.search(db,'Казань','Клининг',stop,failure,batch)
    except TimeoutError: pass
    assert count()==360
    db.close()
    db=e.connect()
    assert e.search(db,'Казань','Клининг',stop,noop,None)==[60,0,0]
    assert count()==420
    assert e.search(db,'Казань','Клининг',stop,noop,batch)==[0,420,0]
    print('360 -> 420 OK, duplicates OK')
    p=Path(d)/'old.xlsx'
    p.write_text('Наименование;Телефон 1;Веб-сайт 1;ВКонтакте 1\nТест А;+7 000 000-00-01;demo.invalid;test\n',encoding='cp1251')
    assert e.ingest(db,p,stop,noop)==[1,0,0]
    b=Workbook()
    b.active.append(['Компания','Телефон','Статус'])
    b.active.append(['Тест А','80000000001','Не связываться'])
    b.save(p)
    assert e.ingest(db,p,stop,noop)==[0,1,0]
    assert db.execute("select status from firms where name='Тест А'").fetchone()[0]=='Не связываться'
    p=Path(d)/'out.csv'
    e.export(p,db.execute('select name,city,address,phone,site,chat,source,status from firms'))
    assert e.ingest(db,p,stop,noop)==[0,421,0]
    db.close()
    if not HEADLESS:
        root=app.tk.Tk()
        root.withdraw()
        ui=app.App(root)
        root.update()
        ui.nav.invoke()
        root.update()
        assert ui.in_base and not ui.db_page.visible
        ui.db_page.scope.set('Все компании')
        assert len(ui.db_page.visible)==421
        ui.nav.invoke()
        assert not ui.in_base
        ui.close()
        print('CSV, XLSX, statuses, export, UI OK')
    assert e.has_bot(' • t.me/clean_bot') and e.has_bot(' • @cleanBot')
    assert not e.has_bot('example@robot.ru')
    db=e.connect()
    one=Path(d)/'a.csv'
    two=Path(d)/'b.csv'
    one.write_text('Название;Телефон;Город\nТест 1;+7 000 000-00-42;Самара',encoding='utf8')
    two.write_text('Название компании;Телефоны;Город;Telegram\nТест 1;80000000042;Самара;https://t.me/clean_bot',encoding='utf8')
    assert e.ingest_many(db,[one,two],stop,noop)==[1,1,0]
    assert db.execute('select count(*) from sources where firm=(select max(id) from firms)').fetchone()[0]==2
    db.close()
    if not HEADLESS:
        root=app.tk.Tk()
        root.withdraw()
        ui=app.App(root)
        ui.rows=[dict(phone='89990005566',name='Демо',chat='',site=False,addr='',provider=0,src='')]
        ui.filters['social'].set(False)
        ui.refresh()
        assert len(ui.visible)==1
        with patch('subprocess.Popen',side_effect=AssertionError('unexpected process')):
            ui.nav.invoke()
            assert ui.in_base and not ui.db_page.visible
            ui.db_page.scope.set('Все компании')
            ui.db_page.ingest([one,two])
            for _ in range(120):
                root.update()
                if not ui.db_page.pending:break
                time.sleep(.025)
            assert not ui.db_page.pending
            assert 'совпадений 2' in ui.db_page.msg.cget('text')
            ui.db_page.search.set('Самара')
            assert len(ui.db_page.visible)==1
            ui.db_page.tree.selection_set(ui.db_page.tree.get_children()[0])
            with patch('tkinter.messagebox.askyesno',return_value=True):
                ui.db_page.mark()
            assert ui.db_page.visible[0][-1]=='Написали'
            ui.nav.invoke()
            assert not ui.in_base and len(ui.visible)==1
            assert not any(isinstance(c,app.tk.Toplevel) for c in root.winfo_children())
        assert all('/samara/search/' in u for u in app.map_links('Самара','Клининг'))
        ui.close()
        print('Map links, multi-import, source history, filters OK')

from app import candidates
card=dict(phone='+7 000 000-00-42',name='Тест',chat='',site=False,addr='',provider=0)
other=dict(card,phone='80000000042',provider=1)
assert len(candidates([card,other],set()))==1
assert not candidates([card,dict(other,site=True)],set())
assert not candidates([card,dict(other,chat='https://t.me/clean_bot')],set())
assert not candidates([dict(card,phone='')],set())
assert not candidates([card],{'p0000000042'})
print('Combined website, duplicate, bot and exclusion checks OK')
