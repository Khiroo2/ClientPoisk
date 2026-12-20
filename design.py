"""Визуальные компоненты КлиентПоиска."""
import tkinter as tk
from tkinter import ttk

BG = '#F1F4F9'
INK = '#182942'
MUTED = '#526681'
NAVY = '#14233E'
BLUE = '#2356D8'
LINE = '#D8E0EB'
FONT = ('Segoe UI', -14)
BOLD = ('Segoe UI', -14, 'bold')


def theme(root):
    root.configure(bg=BG)
    style = ttk.Style(root)
    style.theme_use('clam')
    style.configure('.', font=FONT, background=BG, foreground=INK)
    style.configure('TButton', background='white', bordercolor=LINE,
                    lightcolor='white', darkcolor='white', padding=(12, 7), anchor='center')
    style.map('TButton', background=[('pressed', '#D9E5FA'), ('active', '#EAF0FF')])
    for name, color, hover in [('Go', BLUE, '#1942B1'), ('Stop', '#BB354C', '#96253C'),
                               ('Nav', '#2A4165', '#395782')]:
        opts = dict(background=color, foreground='white', lightcolor=color,
                    darkcolor=color, bordercolor=color, font=BOLD, padding=(17, 9))
        style.configure(name+'.TButton', **opts)
        style.map(name+'.TButton', background=[('active', hover)])
    for name in ('TCombobox', 'TSpinbox', 'TEntry'):
        style.configure(name, bordercolor=LINE, lightcolor='white', darkcolor='white',
                        fieldbackground='white', arrowsize=15, padding=6)
        style.map(name, bordercolor=[('focus', BLUE)], fieldbackground=[('readonly', 'white')])
    style.configure('TCheckbutton', background='white', font=FONT, padding=(0, 3))
    style.map('TCheckbutton', background=[('active', '#EEF4FF')],
              indicatorbackground=[('selected', BLUE), ('!selected', 'white')],
              indicatorforeground=[('selected', 'white')])
    style.configure('Treeview', background='white', fieldbackground='white',
                    rowheight=39, borderwidth=0, font=FONT)
    style.map('Treeview', background=[('selected', '#DDEAFF')], foreground=[('selected', '#143D98')])
    style.configure('Treeview.Heading', background='#E5EBF5', foreground='#354B69',
                    font=('Segoe UI', -13, 'bold'), padding=(6, 10), relief='flat')
    style.configure('Vertical.TScrollbar', arrowsize=12, borderwidth=0)
    root.option_add('*TCombobox*Listbox.font', '{Segoe UI} -14')


def header(root):
    bar = tk.Frame(root, bg=NAVY, padx=22, pady=12)
    bar.pack(fill='x')
    icon = tk.Canvas(bar, width=38, height=38, bg=NAVY, highlightthickness=0)
    icon.pack(side='left', padx=(0, 11))
    for offset, color in [(0, '#FFAF68'), (6, '#FA8086'), (12, '#7C9EFF')]:
        icon.create_polygon(2+offset, 9+offset, 9+offset, 2+offset, 25+offset,
                            2+offset, 25+offset, 25+offset, 2+offset, 25+offset, fill=color)
    tk.Label(bar, text='КлиентПоиск', font=('Segoe UI', -23, 'bold'),
             bg=NAVY, fg='white').pack(side='left')
    tk.Label(bar, text='4.2', font=('Segoe UI', -12, 'bold'), bg='#2B4163',
             fg='#DDE8FB', padx=6, pady=2).pack(side='left', padx=10)
    return bar


def panel(parent):
    box = tk.Frame(parent, bg='white', highlightthickness=1, highlightbackground=LINE)
    box.pack(fill='x', pady=(16, 0))
    return box


def caption(parent, title):
    return tk.Label(parent, text=title, bg='white', fg=MUTED, font=('Segoe UI', -13, 'bold'))


def metrics(page):
    row = tk.Frame(page, bg=BG)
    row.pack(fill='x', pady=(12, 0))
    labels = []
    for i, (title, color) in enumerate(zip(
            ['Проверено', 'Подходят', 'Повторы', 'Исключено', 'Ошибки'],
            [BLUE, '#077865', '#8861CA', '#B86B1C', '#C84458'])):
        row.columnconfigure(i, weight=1, uniform='count')
        bg = '#DDF5EE' if i == 1 else 'white'
        box = tk.Frame(row, bg=bg, padx=13, pady=7)
        box.grid(row=0, column=i, padx=(0 if not i else 9, 0), sticky='ew')
        tk.Label(box, text=title, font=('Segoe UI', -13), bg=bg, fg=MUTED).pack(anchor='w')
        num = tk.Label(box, text='0', font=('Segoe UI', -24, 'bold'), fg=color, bg=bg)
        num.pack(anchor='w')
        labels.append(num)
    return labels


def empty_state(parent):
    box = tk.Frame(parent, bg='white')
    icon = tk.Canvas(box, width=52, height=52, highlightthickness=0, bg='white')
    icon.pack()
    icon.create_oval(1, 1, 51, 51, fill='#ECF2FF', outline='')
    icon.create_oval(14, 13, 33, 32, outline=BLUE, width=3)
    icon.create_line(31, 30, 39, 38, fill=BLUE, width=3, capstyle='round')
    tk.Label(box, text='Здесь появятся компании', font=('Segoe UI', -17, 'bold'),
             fg=INK, bg='white').pack(pady=(5, 0))
    hint = tk.Label(box, text='Выберите город и услугу, затем нажмите «Начать поиск».',
                    bg='white', fg=MUTED, font=FONT)
    hint.pack()
    return box, hint
