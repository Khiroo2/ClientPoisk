"""Публичные профили и ссылки на диалог без отправки сообщения."""
from functools import lru_cache
import re
import webbrowser
from tkinter import ttk

LINK=re.compile(r'(?<![\w./@-])(?:https?://)?(?:(?:m|www)\.)?(vk\.com|vk\.ru|vk\.me|t\.me|telegram\.me)/([a-z0-9_.-]+)(?=[/?#\s,;•]|$)',re.I)
RESERVED={'share','joinchat','addstickers','login','proxy','socks','iv','s','c','contact',
          'addlist','boost','giftcode','confirmphone','settings','im','feed','away.php',
          'public','groups','search','write','wall','video','photo','topic','market','stories'}

@lru_cache(maxsize=4096)
def profiles(text):
    found={}
    for host,name in LINK.findall(text or ''):
        slug=name.casefold()
        if slug in RESERVED or re.match(r'^(wall|video|photo|topic|market|album|clip|story|write)-?\d',slug):continue
        if host.lower() in ('t.me','telegram.me'):
            if slug.endswith('bot') or not re.fullmatch(r'[a-z][a-z0-9_]{2,31}',slug):continue
            base='https://t.me/'+name
            row=('Telegram',name,base+'?profile',base)
        else:
            if not re.fullmatch(r'[a-z0-9_][a-z0-9_.-]{1,63}',slug):continue
            row=('ВК',name,'https://vk.ru/'+name,'https://vk.me/'+name)
        found.setdefault((row[0],slug),row)
    return tuple(found.values())

def buttons(parent,text):
    for platform,name,profile,chat in profiles(text):
        f=ttk.Frame(parent);f.pack(fill='x',padx=12,pady=4)
        ttk.Button(f,text=platform+' · '+name,command=lambda url=profile:webbrowser.open_new_tab(url)).pack(side='left',expand=True,fill='x')
        ttk.Button(f,text='Написать',command=lambda url=chat:webbrowser.open_new_tab(url)).pack(side='right',padx=(8,0))
