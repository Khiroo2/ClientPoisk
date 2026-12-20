from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
import time,json,sys
HEADLESS="--headless" in sys.argv
import pipeline as p
import app

with TemporaryDirectory() as tmp:
    p.e.DB=Path(tmp)/'test.sqlite'
    opts=dict(p.DEFAULT,cities='Самара, Казань, самара',services='Клининг; Цветы',providers=[0,1,2])
    assert len(p.tasks(opts))==4
    events=[]
    worker=p.Worker(opts,events.append)
    def maps(city,service,active):
        if 0 in active:yield dict(id=0,blocked=True,finished=True,ok=False,msg='доступ ограничен (429)')
        if 1 in active:yield dict(id=1,finished=True,ok=True,msg='1 из 1')
    def fake(*args):
        return [dict(type='node',id=i,tags={'name':f'Тест {i}','phone':f'+7999{i:07d}'}) for i in range(120)]
    def suspend(t):
        worker.stop.set()
        return True
    worker.maps=maps
    worker.stop.wait=suspend
    with patch('osm.fetch',fake):worker.run()
    state=json.loads(worker.path.read_text(encoding='utf8'))
    assert state['index']==0 and not state['complete']
    assert state['jobs']['0:0']=='retry' and state['jobs']['0:1']=='done' and state['jobs']['0:2']=='done'
    assert '7999' not in worker.path.read_text(encoding='utf8')
    nxt=p.Worker(opts,events.append,state)
    def restored(city,service,active):
        for i in active & {0,1}:yield dict(id=i,finished=True,ok=True,msg='1 из 1')
    nxt.maps=restored
    nxt.stop.wait=lambda n:False
    with patch('osm.fetch',fake):nxt.run()
    assert state['index']==4 and state['complete']
    db=p.e.connect()
    assert db.execute('select count(*) from firms').fetchone()[0]==50
    db.close()
    assert len(p.candidates([dict(name='AAA',phone='1234567890',chat='',site=False,provider=0,addr=''),
                             dict(name='AAA',phone='2234567890',chat='',site=False,provider=0,addr='')],set()))==2
    if not HEADLESS:
        root=app.tk.Tk();root.withdraw();ui=app.App(root)
        ui.city.set('Самара');ui.service.set('Клининг')
        ui.providers[0].set(False);ui.providers[1].set(False)
        ui.filters['social'].set(False)
        with patch('osm.fetch',fake):
            ui.go.invoke()
            for _ in range(150):
                root.update()
                if ui.worker is None:break
                time.sleep(.025)
        assert ui.worker is None and len(ui.visible)==50,ui.status.cget('text')
        assert (p.e.DB.parent/'Отчёт-КлиентПоиск.txt').is_file()
        ui.close()
        print('Queue, limits, timeout recovery, report and UI OK')
    else:print("Queue, limits, timeout recovery OK; GUI skipped")
