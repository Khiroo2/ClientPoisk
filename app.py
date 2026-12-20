import design as ui
import json, tkinter as tk, webbrowser
from tkinter import ttk,messagebox
from urllib.parse import quote
from threading import Thread
from queue import Queue,Empty
import engine as e
import identity as ident
from social import profiles,buttons
from archive_view import REGIONS,map_links,Database
from pipeline import (Worker,DEFAULT,SOURCES,datetime,keys,candidates,evaluate,
                      exclusions,save_json,tasks,QUEUE_NAME,load_queue,cached_cards)

class App:
    def __init__(self,r):
        self.r=r
        r.title('КлиентПоиск 4.3')
        r.geometry(f'{min(1250,r.winfo_screenwidth()-32)}x{min(800,r.winfo_screenheight()-90)}')
        r.minsize(975,605)
        ui.theme(r)
        self.rows=[];self.visible=[];self.blocked={};self.worker=None;self.seen={}
        self.events=Queue();self.misses=0;self.in_base=False;self.log=[]
        self.settings=e.DB.parent/QUEUE_NAME
        self.previous=load_queue(self.settings) or load_queue(e.DB.parent/'queue-v4.json')
        self.resume_cold=True
        opts={**DEFAULT,**self.previous.get('options',{})}
        header=ui.header(r)
        self.nav=ttk.Button(header,text='База и импорт',style='Nav.TButton',command=self.archive)
        self.nav.pack(side='right')
        self.size=ttk.Label(header,background=ui.NAVY,foreground='#CBDBF2')
        self.size.pack(side='right',padx=14)
        self.search_page=page=ttk.Frame(r)
        page.pack(fill='both',expand=True,padx=22)
        self.db_page=Database(r,self.reload_blocked,lambda:self.worker is not None)
        settings=ui.panel(page)
        f=tk.Frame(settings,bg='white')
        f.pack(fill='x',padx=16,pady=(10,5))
        f.columnconfigure(0,weight=1);f.columnconfigure(1,weight=1)
        self.city=ttk.Combobox(f,values=[k.capitalize() for k in REGIONS],width=20)
        self.service=ttk.Combobox(f,values=list(e.osm.CATEGORIES),width=19)
        self.limit=ttk.Spinbox(f,from_=1,to=2000,width=7)
        self.inputs=[self.city,self.service,self.limit]
        for i,(w,title,key) in enumerate(zip(self.inputs,['Города  ·  через запятую','Услуги  ·  через запятую','На источник'],['cities','services','limit'])):
            ui.caption(f,title).grid(row=0,column=i,sticky='w',pady=3)
            w.set(opts[key]);w.grid(row=1,column=i,sticky='ew',ipady=2,padx=(0,12))
        self.go=ttk.Button(f,text='Начать поиск',style='Go.TButton',command=self.toggle)
        self.go.grid(row=1,column=3)
        f=tk.Frame(settings,bg='white')
        f.pack(fill='x',padx=16,pady=(2, 1))
        ui.caption(f,'Источники').pack(side='left',padx=(0,14))
        self.providers=[]
        for i,k in enumerate(SOURCES):
            var=tk.BooleanVar(value=i in opts['providers']);self.providers.append(var)
            w=ttk.Checkbutton(f,text=k,variable=var);w.pack(side='left',padx=(0,14));self.inputs.append(w)
        self.night=tk.BooleanVar(value=opts['night'])
        w=ttk.Checkbutton(f,text='Без ручных проверок',variable=self.night);w.pack(side='left');self.inputs.append(w)
        ttk.Button(f,text='Отчёт',command=self.report).pack(side='right')
        self.resume=ttk.Button(f,text='Продолжить',command=lambda:self.toggle(True))
        if self.previous and not self.previous.get('complete'):self.resume.pack(side='right',padx=8)
        f=tk.Frame(settings,bg='white')
        f.pack(fill='x',padx=16,pady=(3, 10))
        ui.caption(f,'Фильтры').pack(side='left',padx=(0,14))
        self.filters={}
        for key,label in [('site','Сайт не найден'),('bot','Бот не найден'),('social','Есть ВК или Telegram'),('contact','Есть контакт'),('new','Только новые')]:
            var=tk.BooleanVar(value=opts[key]);self.filters[key]=var
            ttk.Checkbutton(f,text=label,variable=var,command=self.refresh).pack(side='left',padx=(0,9))
        self.remember=tk.BooleanVar(value=bool(opts.get('remember')))
        keep=ttk.Checkbutton(f,text='Сохранять карточки карт',variable=self.remember)
        keep.pack(side='right');self.inputs.append(keep)
        self.stats=ui.metrics(page)
        line=ttk.Frame(page)
        line.pack(fill='x',pady=(11,9))
        ttk.Label(line,text='Результаты',font=('Segoe UI',-17,'bold')).pack(side='left')
        self.status=ttk.Label(line,text='Профиль открывает страницу компании, «Написать» открывает диалог.',foreground=ui.MUTED)
        self.status.pack(side='left',padx=15,fill='x',expand=True)
        line.bind('<Configure>',lambda ev:self.status.configure(wraplength=max(400,ev.width-145)))
        self.note=ttk.Label(page,text='Двойной щелчок открывает карточку.',foreground=ui.MUTED,font=('Segoe UI',-13))
        self.note.pack(side='bottom',anchor='w',pady=(0,8))
        ttk.Label(page,text='Если включено сохранение, карточки 2ГИС и Яндекс Карт остаются в базе до следующего поиска.',foreground=ui.MUTED,font=('Segoe UI',-13)).pack(side='bottom',anchor='w',pady=(5,2))
        wrap=tk.Frame(page,bg='white',highlightthickness=1,highlightbackground=ui.LINE)
        wrap.pack(fill='both',expand=True)
        self.table=t=ttk.Treeview(wrap,columns=list(range(7)),show='headings',selectmode='browse')
        for i,(label,width) in enumerate(zip(['Компания','Город','Телефон','Профиль ↗','Диалог ↗','Рейтинг / отзывы','Источник'],[165,102,150,136,108,132,174])):
            t.heading(i,text=label,anchor='w');t.column(i,width=width,minwidth=60)
        bar=ttk.Scrollbar(wrap,orient='vertical',command=t.yview)
        bar.pack(side='right',fill='y');t.configure(yscrollcommand=bar.set);t.pack(fill='both',expand=True)
        t.tag_configure('alt',background='#F6F9FD')
        self.empty,self.hint=ui.empty_state(wrap)
        self.empty.place(relx=.5,rely=.56,anchor='center')
        t.bind('<Double-1>',self.double_click);t.bind('<Return>',self.show);t.bind('<Control-c>',self.copy)
        t.bind('<Button-1>',self.open_social)
        t.bind('<Motion>',lambda ev:t.configure(cursor='hand2' if self.social_cell(ev) else ''))
        r.protocol('WM_DELETE_WINDOW',self.close)
        r.bind('<Escape>',lambda event:self.archive() if self.in_base and event.widget.winfo_toplevel()==r else None)
        self.timer=r.after(140,self.tick)

        if self.previous.get('cache_ready'):
            try:
                for event in cached_cards(self.previous):self.accept_card(event)
                self.reload_blocked()
                self.status.configure(text=f'Восстановлено карточек карт: {len(self.rows)}')
            except Exception as err:
                self.previous['cache_ready']=False
                self.status.configure(text='Не удалось восстановить карточки: '+str(err)[:100])

    def archive(self):
        if self.in_base:
            self.db_page.pack_forget();self.search_page.pack(fill='both',expand=True,padx=22)
            self.nav.configure(text='База и импорт');self.in_base=False
            self.reload_blocked()
        else:
            self.db_page.reload();self.search_page.pack_forget()
            self.db_page.pack(fill='both',expand=True,padx=22)
            self.nav.configure(text='← К поиску');self.in_base=True
            self.size.configure(text='База и импорт')

    def reload_blocked(self):
        self.blocked=exclusions();self.refresh()

    def options(self):
        return dict(cities=self.city.get(),services=self.service.get(),limit=self.limit.get(),
            providers=[i for i,v in enumerate(self.providers) if v.get()],night=self.night.get(),remember=self.remember.get(),
            **{k:v.get() for k,v in self.filters.items()})

    def toggle(self,resume=False):
        if self.worker:
            self.worker.stop.set();self.status.configure(text='Завершаю текущую задачу…');return
        if self.db_page.pending:return messagebox.showinfo('Поиск','Дождитесь окончания импорта.')
        opts=self.options()
        if resume:
            saved=self.previous['options']
            if opts['remember']!=bool(saved.get('remember')):
                return messagebox.showinfo('Очередь','Для продолжения верните прежнее значение флажка сохранения карточек. Изменить его можно при новом поиске.')
            if any(str(opts[k])!=str(saved[k]) for k in ('cities','services','providers','limit')):
                return messagebox.showinfo('Очередь','Верните исходные города, услуги, лимит и источники либо начните новый поиск.')
        try:plan=tasks(opts)
        except ValueError as ex:return messagebox.showinfo('Очередь',str(ex))
        if not resume and self.previous and not self.previous.get('complete'):
            if not messagebox.askyesno('Очередь','Заменить незавершённую очередь новым поиском?'):return
        if resume and self.resume_cold:
            if self.previous.get('legacy'):
                if not messagebox.askyesno('Продолжение 4.2','Старая очередь не учитывала завершение отдельных источников. Начать проверку её запросов заново?'):
                    return
            elif not self.previous.get("cache_ready") and any(key.rsplit(':',1)[-1] in ('0','1') and status=='done' for key,status in self.previous.get('jobs',{}).items()):
                repeat=messagebox.askyesnocancel('Продолжение после перезапуска',
                    'Карточки 2ГИС и Яндекс Карт были временными и не сохранены. Повторить уже завершённые проверки этих источников?\n\nДа — повторить; Нет — продолжить только незавершённые; Отмена — не запускать.')
                if repeat is None:return
                if repeat:
                    for key,status in list(self.previous['jobs'].items()):
                        if key.rsplit(':',1)[-1] in ('0','1') and status=='done':self.previous['jobs'][key]='retry'
        self.resume_cold=False
        self.resume.pack_forget()
        if not resume:
            self.rows=[];self.seen.clear();self.misses=0
        self.info={};self.log=[];self.prefix='Подготовка'
        self.reload_blocked()
        self.worker=Worker(opts,self.events.put,self.previous if resume else None)
        self.worker.state['options']=opts
        self.worker.state.pop('legacy',None)
        self.go.configure(text='Остановить',style='Stop.TButton')
        self.hint.configure(text='Поиск запущен. Ждём первые карточки…')
        for w in self.inputs:w.configure(state='disabled')
        self.status.configure(text=f'Запросов в очереди: {len(plan)}')
        Thread(target=self.worker.run,daemon=True).start()

    def close(self):
        if self.db_page.pending or self.worker:
            self.db_page.stop.set()
            if self.worker:self.worker.stop.set()
            self.r.after(350,self.close)
        else:
            self.r.after_cancel(self.timer);self.r.destroy()

    def accept_card(self,event):
        card=dict(event['card'],provider=event.get('id',2),service=event['service'],date=event.get('date') or datetime.now().strftime('%d.%m.%Y'))
        card.setdefault('city',event['city'])
        key=ident.source_key(card.get('src')) or card.get('firm_id') or (card.get('name'),card.get('addr'),card.get('phone'))
        identity=(card['provider'],card['city'],card['service'],key)
        if identity in self.seen:
            self.rows[self.seen[identity]]=card
        else:
            self.seen[identity]=len(self.rows)
            self.rows.append(card)

    def tick(self):
        try:
            dirty=False
            for _ in range(120):
                try:event=self.events.get_nowait()
                except Empty:break
                if 'end' in event:
                    self.previous=self.worker.state;self.worker=None
                    self.go.configure(text='Начать поиск',style='Go.TButton')
                    for w in self.inputs:w.configure(state='normal')
                    if not event['complete']:self.resume.pack(side='right',padx=8)
                    self.log=event['log']
                    self.reload_blocked()
                    result='Все источники завершены' if event['complete'] else 'Есть незавершённые проверки — можно продолжить'
                    if event['blocked']:result+=' • недоступны: '+', '.join(SOURCES[i] for i in event['blocked'])
                    self.status.configure(text=event['error'] or result+'   •   Подробности в отчёте')
                    self.write_report()
                    continue
                if 'card' in event:
                    self.accept_card(event);dirty=True
                elif 'miss' in event:self.misses+=1;dirty=True
                elif 'summary' in event:self.log.append([self.prefix,event['summary']])
                else:
                    if 'task' in event:self.prefix=event['task'];self.info={}
                    if 'msg' in event:self.info[event['id']]=event['msg']
                    self.status.configure(text=event.get('error') or self.prefix+'    '+ '    '.join(SOURCES[k]+' — '+v for k,v in self.info.items()))
            if dirty:self.refresh()
        except Exception as err:
            self.status.configure(text='Ошибка интерфейса: '+str(err)[:160])
        finally:
            self.timer=self.r.after(180,self.tick)

    def refresh(self):
        self.visible,self.counts=evaluate(self.rows,self.blocked,self.options())
        c=self.counts
        old=self.table.get_children()
        selected=self.table.selection()
        selected_values=self.table.item(selected[0],'values')[:3] if selected else None
        if selected:self.table.selection_remove(*selected)
        if len(old)>len(self.visible):self.table.delete(*old[len(self.visible):])
        for i,row in enumerate(self.visible):
            cards=row[5]
            item=max(cards,key=lambda x:int(x.get('reviews') or 0))
            rating=(item.get('rating') or '—')+' / '+(item.get('reviews') or '—')
            nets=profiles(row[2])
            labels=' / '.join(dict.fromkeys(net[0] for net in nets))
            values=(row[0],item.get('city',''),row[1],labels or '—','Написать ↗' if nets else '—',rating,row[4])
            if i>=len(old):
                self.table.insert('','end',iid=str(i),tags=('alt',) if i%2 else (),values=values)
            elif self.table.item(str(i),'values')!=values:
                self.table.item(str(i),values=values)
            if selected_values==values[:3]:self.table.selection_set(str(i))
        if self.visible:
            self.empty.place_forget()
        else:
            self.empty.place(relx=.5,rely=.56,anchor='center')
            self.hint.configure(text='Попробуйте снять часть фильтров.' if self.rows else
                'Поиск запущен. Ждём первые карточки…' if self.worker else
                'Проверьте источники или измените запрос.' if self.previous else 'Выберите город и услугу, затем нажмите «Начать поиск».')
        if not self.in_base:
            self.size.configure(text=f'Подходят {len(self.visible)} из {len(self.rows)+self.misses}')
        values=[len(self.rows)+self.misses,len(self.visible),c['duplicates'],len(self.rows)-c['duplicates']-len(self.visible),self.misses]
        for label,n in zip(self.stats,values):label.configure(text=str(n))
        self.note.configure(text=f"Сайт {c['site']}   •   Сайт неясен {c['unknown']}   •   Бот {c['bot']}   •   Нет ВК/ТГ {c['social']}   •   Нет контакта {c['contact']}   •   Обработаны {c['old']}   •   Тёзки {c['similar']}")

    def social_cell(self,event):
        t=self.table
        if t.identify_region(event.x,event.y)!='cell':return None
        col=t.identify_column(event.x)
        iid=t.identify_row(event.y)
        if iid and col in ('#4','#5'):
            choices=profiles(self.visible[int(iid)][2])
            if choices:return iid,choices,2 if col=='#4' else 3

    def double_click(self,event):
        if not self.social_cell(event):self.show(event)
        return 'break'

    def open_social(self,event):
        cell=self.social_cell(event)
        if not cell:return
        iid,choices,index=cell
        self.table.selection_set(iid)
        if len(choices)==1:webbrowser.open_new_tab(choices[0][index])
        else:
            menu=tk.Menu(self.table,tearoff=False)
            for entry in choices:
                menu.add_command(label=f'{entry[0]} · {entry[1]}',command=lambda url=entry[index]:webbrowser.open_new_tab(url))
            try:menu.tk_popup(event.x_root,event.y_root)
            finally:menu.grab_release()
        return 'break'

    def write_report(self):
        text=datetime.now().strftime('%d.%m.%Y %H:%M')+'   '+self.status.cget('text')+'\n'
        text+=f'В этом сеансе прочитано {len(self.rows)}, подходят {len(self.visible)}, повторов {self.counts["duplicates"]}, ошибок карточек {self.misses}.\n'
        text+=self.note.cget('text')+'\n'
        for title,details in self.log:
            text+='\n'+title+'\n'+'\n'.join(f'{k} — {v}' for k,v in details.items())+'\n'
        try:(e.DB.parent/'Отчёт-КлиентПоиск.txt').write_text(text,encoding='utf-8-sig')
        except OSError:self.note.configure(text='Не удалось записать отчёт. Проверьте доступ к папке leads.')

    def report(self):
        path=e.DB.parent/'Отчёт-КлиентПоиск.txt'
        if not path.exists():return messagebox.showinfo('Отчёт','Отчёт появится после завершения или остановки поиска.')
        win=tk.Toplevel(self.r);win.title('Последний отчёт')
        box=tk.Text(win,width=86,height=25,font=('Segoe UI',11),wrap='word',padx=14,pady=12)
        box.pack(expand=True,fill='both');box.insert('1.0',path.read_text(encoding='utf-8-sig'));box.configure(state='disabled')

    def copy(self,event):
        if self.table.selection():
            self.r.clipboard_clear()
            self.r.clipboard_append('\t'.join(self.visible[int(self.table.selection()[0])][:5]))

    def show(self,event):
        if not self.table.selection():return
        row=self.visible[int(self.table.selection()[0])]
        win=tk.Toplevel(self.r);win.title(row[0])
        buttons(win,row[2])
        item=row[5][0]
        extras=[]
        for card in row[5]:
            extras.append(' • '.join(filter(None,[SOURCES[card['provider']],card.get('date'),card.get('service'),card.get('category')])))
            extras.extend(f'{k}: {v}' for k,links in card.get('channels',{}).items() for v in set(links))
            extras.extend(card.get('sites',[]))
        for value in [item.get('city'),*row[:4],*dict.fromkeys(extras)]:
            if not value:continue
            f=ttk.Entry(win,width=53);f.insert(0,value);f.configure(state='readonly');f.pack(padx=15,pady=5)
        for url,provider in dict.fromkeys((c['src'],c['provider']) for c in row[5]):
            if url.startswith(('http://','https://')):
                ttk.Button(win,text='Открыть • '+SOURCES[provider],command=lambda u=url:webbrowser.open_new_tab(u)).pack(fill='x',padx=15,pady=4)
        ttk.Button(win,text='Проверить сайт и Telegram в поиске',command=lambda:webbrowser.open_new_tab('https://yandex.ru/search/?text='+quote(row[0]+' '+row[1]+' '+item.get('city','')+' сайт Telegram'))).pack(padx=15,pady=10)

if __name__=='__main__':
    root=tk.Tk()
    App(root)
    root.mainloop()
