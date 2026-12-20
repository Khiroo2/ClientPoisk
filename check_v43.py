"""Offline regression tests; never access maps or the user's working database."""
import json
import sqlite3
from contextlib import closing
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch
import engine as e
import pipeline as p
import identity as ident

class Reliability(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.original=e.DB
        e.DB=Path(self.temp.name)/'companies.sqlite'
    def tearDown(self):
        e.DB=self.original
        self.temp.cleanup()
    def row(self,name='Альфа',city='Самара',address='',phone='+7 999 123 45 67',site='',chat='',src=''):
        return [name,city,address,phone,site,chat,src]
    def card(self,**changes):
        return dict(dict(name='Альфа',city='Самара',addr='',phone='+7 999 123 45 67',
                         site=False,chat='',src='',provider=0),**changes)
    def test_separate_companies_same_phone(self):
        with closing(e.connect()) as db, db:
            self.assertEqual(e.put(db,self.row()),0)
            self.assertEqual(e.put(db,self.row(city='Казань')),0)
            self.assertEqual(e.put(db,self.row(name='Бета')),0)
            self.assertEqual(e.put(db,self.row(phone='89991234567')),1)
            self.assertEqual(db.execute('SELECT count(*) FROM firms').fetchone()[0],3)
        rows=[self.card(),self.card(city='Казань'),self.card(name='Бета'),self.card(provider=1)]
        self.assertEqual(len(p.candidates(rows,set())),3)
    def test_branch_distinct_address(self):
        with closing(e.connect()) as db, db:
            self.assertEqual(e.put(db,self.row(address='Ленина 1')),0)
            self.assertEqual(e.put(db,self.row(address='Ленина 2')),0)
        rows=[self.card(addr='Ленина 1'),self.card(addr='Ленина 2'),self.card()]
        self.assertGreaterEqual(len(p.candidates(rows,set())),2)
    def test_exact_card_ban(self):
        with closing(e.connect()) as db, db:
            e.put(db,self.row(phone='',src='https://2gis.ru/samara/firm/123'),status='Не связываться')
        row=self.card(phone='89999990000',name='Новое название',src='https://2gis.ru/kazan/firm/123?foo=1')
        self.assertEqual(p.candidates([row],p.exclusions()),[])
    def test_import_contacts_and_refresh(self):
        f=e.DB.parent/'contacts.csv'
        f.write_text('Компания;Город;Телефон 1;Телефон 2;ВК;Telegram;Сайт;Источник\n'
                     'Альфа;Самара;89991234567;89997654321;alfagroup;@alfachat;—;https://yandex.ru/maps/org/alfa/123/\n',encoding='utf8')
        with closing(e.connect()) as db, db:
            self.assertEqual(e.ingest(db,f,Event(),lambda _:None),[1,0,0])
            first=db.execute('SELECT phone,chat,site FROM firms').fetchone()
            self.assertEqual(len(ident.phones(first[0])),2)
            self.assertIn('https://vk.com/alfagroup',first[1])
            self.assertIn('https://t.me/alfachat',first[1])
            self.assertEqual(first[2],'')
            self.assertEqual(e.put(db,self.row(address='Ленина 10',phone='89990001122',site='new.example',
                             src='https://yandex.ru/maps/org/123/'),status='Не связываться'),1)
            self.assertEqual(db.execute('SELECT address,site,status FROM firms').fetchone(),('Ленина 10','new.example','Не связываться'))
        historical=self.card(phone='89997654321')
        self.assertFalse(p.candidates([historical],p.exclusions()))
    def test_osm_sources_not_import_filename(self):
        f=e.DB.parent/'contacts.csv'
        f.write_text('Компания;Город;Телефон\nАльфа;Самара;89991234567\nБета;Самара;89990001122\n',encoding='utf8')
        with closing(e.connect()) as db, db:
            e.ingest(db,f,Event(),lambda _:None)
            items=[dict(type='node',id=1,tags={'name':'Альфа','phone':'89991234567'}),
                   dict(type='node',id=2,tags={'name':'Бета','phone':'89990001122'})]
            e.search(db,'Самара','Клининг',Event(),lambda _:None,lambda *a:items,limit=50,run_id='a')
        cards=list(p.osm_cards('Самара','Клининг',50,'a'))
        self.assertEqual(len(cards),2)
        self.assertEqual({x['src'] for x in cards},{'https://www.openstreetmap.org/node/1','https://www.openstreetmap.org/node/2'})
        self.assertEqual(len(p.candidates(cards,set())),2)
    def test_queue_partial_and_resume(self):
        opts={**p.DEFAULT,'cities':'Самара, Казань','providers':[0,1,2],'social':False}
        events=[]
        worker=p.Worker(opts,events.append)
        def first(city,service,active):
            if 0 in active:yield dict(id=0,blocked=True,finished=True,ok=False,msg='429')
            if 1 in active:yield dict(id=1,finished=True,ok=True,msg='готово')
        worker.maps=first;worker.stop.wait=lambda _:False
        with patch('osm.fetch',return_value=[]):worker.run()
        state=json.loads(worker.path.read_text())
        self.assertFalse(state['complete'])
        self.assertEqual(state['jobs']['0:0'],'retry')
        self.assertEqual(state['jobs']['0:1'],'done')
        self.assertEqual(state['jobs']['1:1'],'done')
        self.assertEqual(state['jobs']['1:2'],'done')
        retried=[]
        resume=p.Worker(opts,events.append,state);resume.stop.wait=lambda _:False
        def second(city,service,active):
            retried.append((city,active))
            self.assertEqual(active,{0})
            yield dict(id=0,finished=True,ok=True,msg='готово')
        resume.maps=second
        with patch('osm.fetch',side_effect=AssertionError('OSM must not repeat')):resume.run()
        self.assertTrue(state['complete'])
        self.assertEqual(len(retried),2)
    def test_map_nonblocking_error_not_success(self):
        worker=p.Worker({**p.DEFAULT,'providers':[0]},lambda _:None)
        worker.maps=lambda *a:iter([dict(id=0,finished=True,ok=False,blocked=False,msg='ошибка 500')])
        worker.run()
        self.assertFalse(worker.state['complete'])
    def test_osm_error_not_success(self):
        worker=p.Worker({**p.DEFAULT,'providers':[2]},lambda _:None)
        with patch('osm.fetch',side_effect=ValueError('OSM недоступен')):worker.run()
        self.assertFalse(worker.state['complete'])
    def test_new_osm_run_separate(self):
        items=[dict(type='node',id=i,tags={'name':f'Компания {i}'}) for i in range(50)]
        stop=Event()
        with closing(e.connect()) as db, db:
            e.search(db,'Самара','Клининг',stop,lambda _:stop.set(),lambda *a:items,limit=50,run_id='old')
            self.assertEqual(len(list(p.osm_cards('Самара','Клининг',50,'old'))),20)
            e.search(db,'Самара','Клининг',Event(),lambda _:None,lambda *a:items[:5],limit=5,run_id='new')
        self.assertEqual(len(list(p.osm_cards('Самара','Клининг',5,'new'))),5)
    def test_old_schema_migration_and_backup(self):
        db=sqlite3.connect(e.DB)
        db.executescript("""CREATE TABLE firms(id INTEGER PRIMARY KEY,name,city,address,phone,site,chat,source,status);
            CREATE TABLE aliases(k TEXT PRIMARY KEY,firm INTEGER);
            INSERT INTO firms VALUES(1,'Альфа','Самара','','','','','https://2gis.ru/samara/firm/123','Не связываться');
            INSERT INTO aliases VALUES('tel:9997654321',1);""")
        db.commit();db.close()
        db=e.connect()
        self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0],43)
        self.assertTrue(e.DB.with_name('before-4.3.sqlite').is_file())
        db.close()
        row=self.card(phone='89997654321')
        self.assertFalse(p.candidates([row],p.exclusions()))
        dest=e.DB.parent/'backup.zip';e.backup(dest)
        import zipfile
        with zipfile.ZipFile(dest) as z:self.assertIn('companies.sqlite',z.namelist())
    def test_import_conflict_preserved(self):
        with closing(e.connect()) as db, db:
            e.put(db,self.row(address='Ленина 1',src='https://2gis.ru/samara/firm/1'))
            e.put(db,self.row(address='Ленина 2',src='https://2gis.ru/samara/firm/2'))
            f=e.DB.parent/'conflict.csv'
            f.write_text('Компания;Город;Адрес;Источник;Статус\nАльфа;Самара;Ленина 2;https://2gis.ru/samara/firm/1;Не связываться\n',encoding='utf8')
            self.assertEqual(e.ingest(db,f,Event(),lambda _:None),[0,0,1])
            self.assertEqual(db.execute('SELECT count(*) FROM review_conflicts').fetchone()[0],1)
            self.assertEqual(db.execute("SELECT count(*) FROM firms WHERE status='Не связываться'").fetchone()[0],0)
    def test_connections_after_migration_do_not_write(self):
        db=e.connect()
        db.execute('BEGIN IMMEDIATE')
        try:
            other=e.connect()
            self.assertEqual(other.execute('SELECT count(*) FROM firms').fetchone()[0],0)
            other.close()
        finally:db.rollback();db.close()

if __name__=='__main__':unittest.main(verbosity=2)
