import tkinter as tk
import json
from tkinter import ttk, filedialog, messagebox
from threading import Thread, Event
from queue import Queue, Empty
from pathlib import Path
import engine as e
from social import buttons,profiles
import webbrowser
from urllib.parse import quote, urlencode

REGIONS={'самара':('samara','51/samara'),'казань':('kazan','43/kazan'),
         'уфа':('ufa','172/ufa'),'пермь':('perm','50/perm'),
         'екатеринбург':('ekaterinburg','54/yekaterinburg')}

def map_links(city,term):
    pair=REGIONS.get(city.strip().casefold())
    query=quote(term.strip(),safe='')
    if pair:
        return (f'https://2gis.ru/{pair[0]}/search/{query}',
                f'https://yandex.ru/maps/{pair[1]}/search/{query}/')
    full=city.strip()+' '+term.strip()
    return ('https://2gis.ru/search/'+quote(full,safe=''),
            'https://yandex.ru/maps/?'+urlencode({'text':full}))

class Database(ttk.Frame):
    """Панель локальной базы внутри главного окна."""
    def __init__(self,parent,changed,search_busy=lambda:False):
        super().__init__(parent)
        self.changed=changed
        self.search_busy=search_busy
        self.pending=False
        self.queue=Queue()
        self.stop=Event()
        self.rows={}
        self.visible=[]
        ttk.Label(self,text='Локальная база',font=('Segoe UI',-20,'bold')).pack(anchor='w',pady=(16,0))
        top=ttk.Frame(self)
        top.pack(fill='x',pady=(10,14))
        self.search=tk.StringVar()
        self.scope=tk.StringVar(value='Подходящие')
        ttk.Label(top,text='Поиск').pack(side='left',padx=(0,8))
        ttk.Entry(top,textvariable=self.search,width=18).pack(side='left',ipady=1)
        self.filter=ttk.Combobox(top,textvariable=self.scope,state='readonly',width=18,
            values=('Подходящие','Все компании','Новый','Написали','Не связываться'))
        self.filter.pack(side='left',padx=8,ipady=1)
        self.export_btn=ttk.Button(top,text='Экспорт выборки CSV',command=self.export)
        self.export_btn.pack(side='right')
        ttk.Button(top,text='Резервная копия',command=self.backup).pack(side='right',padx=8)
        self.import_btn=ttk.Menubutton(top,text='Импорт ▾')
        self.import_btn.pack(side='right',padx=8)
        m=tk.Menu(self.import_btn,tearoff=False)
        self.import_btn.configure(menu=m)
        m.add_command(label='Из Клиенты.xlsx',command=lambda:self.ingest([e.DB.with_name('Клиенты.xlsx')]))
        m.add_command(label='Выбрать CSV или Excel…',command=self.pick)
        m.add_separator()
        m.add_command(label='Резервный поиск OpenStreetMap…',command=self.osm)
        ttk.Button(top,text='+ Контакт',style='Go.TButton',command=self.add).pack(side='right')
        bottom=ttk.Frame(self)
        bottom.pack(side='bottom',fill='x',pady=12)
        self.count=ttk.Label(bottom)
        self.count.pack(side='left')
        ttk.Button(bottom,text='Конфликты',command=self.conflicts).pack(side='left',padx=12)
        self.state=ttk.Combobox(bottom,width=17,state='readonly',values=('Новый','Написали','Не связываться'))
        ttk.Button(bottom,text='Изменить статус',command=self.mark).pack(side='right')
        self.state.pack(side='right',padx=8)
        self.state.set('Написали')
        self.msg=ttk.Label(self,text='Поиск по названию, городу и телефону. Двойной щелчок — подробности.',wraplength=760)
        self.msg.pack(side='bottom',anchor='w',pady=(8,0))
        self.tree=t=ttk.Treeview(self,columns=list(range(6)),show='headings')
        for n,(title,w) in enumerate(zip(['Компания','Город','Телефон','Связь','Сайт','Статус'],[188,105,154,175,144,149])):
            t.heading(n,text=title,anchor='w')
            t.column(n,width=w,minwidth=60)
        scroll=ttk.Scrollbar(self,orient='vertical',command=t.yview)
        scroll.pack(side='right',fill='y')
        t.configure(yscrollcommand=scroll.set)
        t.pack(fill='both',expand=True)
        t.tag_configure('alt',background='#F6F9FD')
        t.bind('<Double-1>',self.show)
        t.bind('<Return>',self.show)
        t.bind('<Control-c>',self.copy)
        self.search.trace_add('write',lambda *_:self.refresh())
        self.scope.trace_add('write',lambda *_:self.refresh())

    def reload(self):
        db=e.connect()
        try:self.rows={i:row for i,*row in db.execute('SELECT * FROM firms ORDER BY id DESC')}
        finally:db.close()
        self.refresh()

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        self.visible=[]
        word=self.search.get().strip().casefold()
        state=self.scope.get()
        for i,row in self.rows.items():
            name,city,address,phone,site,chat,src,status=row
            if state=='Подходящие':
                if status!='Новый' or site or not profiles(chat) or e.has_bot(chat): continue
            elif state!='Все компании' and state!=status: continue
            if word and word not in ' '.join(row).casefold() and not (word.isdecimal() and word in e.norm(phone)):continue
            self.visible.append(row)
            self.tree.insert('','end',iid=str(i),tags=("alt",) if len(self.visible)%2==0 else (),values=(name,city,phone,chat,site,status))
        self.count.configure(text=f'Показано {len(self.visible)} из {len(self.rows)}')

    def copy(self,event):
        if self.tree.selection():
            self.clipboard_clear()
            self.clipboard_append('\n'.join('\t'.join(self.rows[int(i)]) for i in self.tree.selection()))

    def show(self,event):
        if not self.tree.selection():return
        idx=int(self.tree.selection()[0])
        row=self.rows[idx]
        win=tk.Toplevel(self);win.title(row[0]);win.transient(self.winfo_toplevel())
        db=e.connect()
        try:more=[x[0] for x in db.execute('SELECT src FROM sources WHERE firm=? AND src!=?',(idx,row[6]))]
        finally:db.close()
        fields=list(zip(e.COLS,row))+[('Источник',x) for x in more]
        for n,(key,val) in enumerate(fields):
            if not val:continue
            ttk.Label(win,text=key).grid(row=n,column=0,padx=10,pady=5,sticky='w')
            box=ttk.Entry(win,width=40)
            box.insert(0,val);box.configure(state='readonly')
            box.grid(row=n,column=1,padx=10,pady=5)
            if key!='Связь' and val.startswith(('https://','http://')):
                ttk.Button(win,text='Открыть',command=lambda u=val:webbrowser.open_new_tab(u)).grid(row=n,column=2,padx=5)
        def maps():
            for link in map_links(row[1],row[0]):webbrowser.open_new_tab(link)
        links=ttk.Frame(win);links.grid(row=len(fields),column=0,columnspan=3,sticky='ew')
        buttons(links,row[5])
        ttk.Button(win,text='Сверить на картах',command=maps).grid(row=len(fields)+1,column=1,pady=8)

    def commit(self,action):
        if self.pending or self.search_busy():
            messagebox.showinfo('База','Дождитесь завершения поиска или импорта.',parent=self)
            return False
        db=None
        try:
            db=e.connect()
            with db:action(db)
        except Exception as exc:
            messagebox.showerror('База',str(exc),parent=self)
            return False
        finally:
            if db:db.close()
        self.reload()
        self.changed()
        return True

    def mark(self):
        ids=self.tree.selection()
        if not ids:return messagebox.showinfo('Статус','Выберите компании в таблице.',parent=self)
        status=self.state.get()
        if messagebox.askyesno('Статус',f'Установить «{status}» для {len(ids)} записей?',parent=self):
            if self.commit(lambda db:db.executemany('UPDATE firms SET status=? WHERE id=?',[(status,i) for i in ids])):
                self.msg.configure(text=f'Статус сохранён • {status}')

    def add(self):
        if self.pending or self.search_busy():
            return messagebox.showinfo('База','Дождитесь завершения поиска или импорта.',parent=self)
        win=tk.Toplevel(self);win.title('Контакт');win.transient(self.winfo_toplevel());win.grab_set()
        fields=[]
        for i,key in enumerate(e.COLS[:7]):
            ttk.Label(win,text=key).grid(row=i,column=0,padx=10,pady=5,sticky='w')
            entry=ttk.Entry(win,width=42);entry.grid(row=i,column=1,padx=10,pady=5)
            fields.append(entry)
        fields[0].focus_set()
        def save():
            row=[f.get().strip() for f in fields]
            if not row[0] or not row[1] or not(row[3] or row[5]):
                return messagebox.showinfo('Контакт','Укажите компанию, город и способ связи.',parent=win)
            def write(db):
                result=e.put(db,row)
                if result==2:raise ValueError('Совпадение с несколькими компаниями. Проверьте контакты.')
                self.msg.configure(text='Контакт сохранён' if result==0 else 'Данные объединены с существующим контактом')
            if self.commit(write):
                win.destroy();self.scope.set('Все компании');self.search.set('')
        ttk.Button(win,text='Сохранить',command=save).grid(row=7,column=1,pady=10)

    def conflicts(self):
        try:
            db=e.connect()
            try:rows=db.execute('SELECT source,row_number,reason,payload FROM review_conflicts ORDER BY rowid DESC LIMIT 200').fetchall()
            finally:db.close()
        except Exception as err:return messagebox.showerror('Конфликты',str(err),parent=self)
        if not rows:return messagebox.showinfo('Конфликты','Конфликтов импорта нет.',parent=self)
        win=tk.Toplevel(self);win.title('Конфликты — ручная проверка')
        box=tk.Text(win,width=88,height=25,wrap='word',font=('Segoe UI',11))
        bar=ttk.Scrollbar(win,orient='vertical',command=box.yview)
        bar.pack(side='right',fill='y');box.configure(yscrollcommand=bar.set);box.pack(fill='both',expand=True)
        for src,n,reason,payload in rows:
            text=f"{src} • строка {n or 'OSM'}\n{reason}\n"+' • '.join(json.loads(payload))+'\n\n'
            box.insert('end',text)
        box.configure(state='disabled')

    def backup(self):
        if self.pending or self.search_busy():
            return messagebox.showinfo('Резервная копия','Сначала завершите поиск или импорт.',parent=self)
        name=filedialog.asksaveasfilename(parent=self,defaultextension='.zip',initialfile='КлиентПоиск-база.zip',filetypes=[('ZIP','*.zip')])
        if not name:return
        try:e.backup(name)
        except Exception as err:return messagebox.showerror('Резервная копия',str(err),parent=self)
        self.msg.configure(text='Резервная копия локальной базы и очереди сохранена.')

    def export(self):
        if not self.visible:return messagebox.showinfo('Экспорт','Нет строк для экспорта.',parent=self)
        name=filedialog.asksaveasfilename(parent=self,defaultextension='.csv',initialfile='Выборка.csv',filetypes=[('CSV','*.csv')])
        if name:
            if Path(name).suffix.lower()!='.csv':return messagebox.showerror('Экспорт','Выберите файл CSV.',parent=self)
            try:e.export(name,self.visible)
            except OSError as ex:return messagebox.showerror('Экспорт',str(ex),parent=self)
            self.msg.configure(text=f'Выгружено строк • {len(self.visible)}')

    def pick(self):
        paths=filedialog.askopenfilenames(parent=self,filetypes=[('CSV и Excel','*.csv *.xlsx')])
        if paths:self.ingest([Path(x) for x in paths])

    def osm(self):
        from tkinter.simpledialog import askstring
        city=askstring('OpenStreetMap','Город',parent=self)
        if not city:return
        service=askstring('OpenStreetMap','Услуга',parent=self)
        if service:self.start(e.search,city.strip(),service.strip())

    def ingest(self,paths):
        self.start(e.ingest_many,paths)

    def start(self,fn,*args):
        if self.pending or self.search_busy():
            return messagebox.showinfo('База','Дождитесь завершения поиска или импорта.',parent=self)
        self.pending=True;self.stop.clear()
        self.import_btn.configure(state='disabled')
        self.msg.configure(text='Загрузка…')
        def run():
            db=None
            try:
                db=e.connect()
                a,b,c=fn(db,*args,self.stop,lambda msg:self.queue.put((False,msg)))
                text=f'Новых {a} • совпадений {b} • пропусков {c}'
            except Exception as err:text=f'Импорт прерван. {err}'
            finally:
                if db:db.close()
            self.queue.put((True,text))
        Thread(target=run,daemon=True).start()
        self.after(90,self.poll)

    def poll(self):
        try:
            while True:
                end,text=self.queue.get_nowait()
                self.msg.configure(text=text[:210])
                if end:
                    self.pending=False
                    self.import_btn.configure(state='normal')
                    self.search.set('')
                    self.reload()
                    self.changed()
                    return
        except Empty:self.after(90,self.poll)

