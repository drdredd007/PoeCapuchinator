"""Edit existing PoE 2 INI values while preserving comments, encoding and all other sections."""
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import tkinter as tk
from tkinter import ttk, filedialog
import engine
import settings
import ui

FIELDS = {
 ('DISPLAY','bloom_strength'):'level',
 ('DISPLAY','use_dynamic_particle_culling2'):'bool',
 ('DISPLAY','screen_shake_v2'):'bool',
 ('UI','show_player_mini_life_bar'):'bool',
 ('UI','show_enemy_mini_life_bars'):'bool',
 ('UI','show_ally_mini_life_bars'):'bool',
 ('UI','show_life_levels'):'bool',
 ('UI','always_highlight'):'bool',
 ('UI','show_full_ground_item_descriptions'):'bool',
 ('UI','minimap_geometry_alpha'):'level',
 ('UI','minimap_walkability_alpha'):'level',
 ('SOUND','sound_effects_volume2'):'volume',
 ('SOUND','ambient_sound_volume2'):'volume',
 ('SOUND','dialogue_sound_volume2'):'volume',
 ('SOUND','music_volume2'):'volume',
 ('SOUND','item_filter_sound_volume2'):'volume',
}


def entries(data):
    text,bom,codec=engine.smoother.text_codec(data)
    lines=text.splitlines(keepends=True);section='';out={}
    for i,line in enumerate(lines):
        heading=re.fullmatch(r'\s*\[([^]]+)\]\s*',line)
        if heading:section=heading[1];continue
        kv=re.fullmatch(r'([ \t]*)([\w.]+)([ \t]*=[ \t]*)([^;#\r\n]*?)([ \t]*(?:[;#][^\r\n]*)?)(\r?\n)?',line)
        if kv and (section,kv[2]) in FIELDS:
            key=(section,kv[2])
            if key in out: raise ValueError('Duplicate setting: '+kv[2])
            out[key]=(i,kv[4],kv[1]+kv[2]+kv[3],kv[5]+(kv[6] or ''))
    return lines,out,bom,codec


def validated(key,value):
    typ=FIELDS[key]
    if typ=='bool':
        if value not in ('true','false'):raise ValueError('Enter true or false.')
    elif typ=='level':
        if not 0<=float(value)<=1:raise ValueError('Enter a brightness or opacity from 0 to 1.')
    elif not value.isdecimal() or not 0<=int(value)<=100:raise ValueError('Enter a volume from 0 to 100.')
    return value


def change(path,values,storage,restore=False):
    engine.game_closed()
    path=Path(path).resolve();storage=Path(storage)
    key=hashlib.sha256(str(path).casefold().encode()).hexdigest()[:20]
    ledger=storage/('ini-'+key+'.json')
    data=path.read_bytes();lines,rows,bom,codec=entries(data)
    history=json.loads(ledger.read_text(encoding='utf-8')) if ledger.is_file() else {}
    if restore:
        values={}
        for tag,known in history.items():
            field=tuple(tag.split('/',1))
            if field not in rows or rows[field][1] not in known:
                raise ValueError('Setting changed in the game: '+tag)
            values[field]=known[0]
    for field,value in values.items():
        if field not in rows:raise ValueError('Missing setting: '+str(field))
        i,previous,prefix,end=rows[field]
        if previous==value:continue
        tag='/'.join(field)
        if not restore:
            validated(field,value)
            known=history.get(tag,[previous])
            if previous not in known:raise ValueError('Setting changed after saving: '+tag)
            history[tag]=[known[0],previous,value]
        lines[i]=prefix+value+end
    output=bom+''.join(lines).encode(codec)
    if output!=data:
        if not restore:
            storage.mkdir(parents=True,exist_ok=True)
            engine.atomic_json(ledger,history)
        with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as t:
            tmp=Path(t.name);t.write(output);t.flush();os.fsync(t.fileno())
        try:
            if path.read_bytes()!=data:raise ValueError('The game changed its configuration during the write.')
            os.replace(tmp,path)
        finally:tmp.unlink(missing_ok=True)
        if not restore:
            engine.atomic_json(ledger,{tag:[v[0],v[-1]] for tag,v in history.items()})
    if restore and ledger.exists():ledger.unlink()


def locate():
    candidates=[]
    if os.name=='nt':
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders') as k:
                candidates.append(Path(os.path.expandvars(winreg.QueryValueEx(k,'Personal')[0])))
        except OSError:pass
    candidates.append(Path.home()/'Documents')
    return next((p for doc in candidates if (p:=doc/'My Games'/'Path of Exile 2'/'poe2_production_Config.ini').is_file()),None)


class ClientPage:
    def __init__(self, app, parent):
        self.app = app
        self.path = None
        self.controls = {}
        self.auto_checked = False
        bar = ttk.Frame(parent)
        bar.pack(fill='x', pady=(0,8))
        self.path_label = tk.StringVar(value='No configuration file selected.')
        ttk.Button(bar, text='Choose INI…', command=lambda: app.guard(self.choose)).pack(side='left',padx=(0,8))
        ttk.Label(bar, textvariable=self.path_label,style='Muted.TLabel',wraplength=370).pack(side='left',fill='x',expand=True)
        actions = ttk.Frame(parent)
        actions.pack(fill='x',pady=(0,8))
        self.apply = ttk.Button(actions,text='Save INI',style='Accent.TButton',command=lambda:self.commit(False))
        self.apply.pack(side='left',padx=(0,6))
        self.restore = ttk.Button(actions,text='Restore INI values',command=lambda:self.commit(True))
        self.restore.pack(side='left')
        self.rows = ttk.Frame(parent)
        self.rows.pack(fill='x')
        self.empty()

    def empty(self):
        for widget in (self.apply,self.restore):
            widget.state(['disabled'])
        ttk.Label(self.rows,text='Choose poe2_production_Config.ini to view the client settings.',
                  style='Muted.TLabel',wraplength=430).pack(anchor='w',pady=8)

    def visit(self):
        if not self.auto_checked:
            self.auto_checked = True
            path = locate()
            if path:
                self.load(path)

    def choose(self):
        path = filedialog.askopenfilename(parent=self.app.root,filetypes=[('Configuration','*.ini')])
        if path:
            self.load(Path(path))

    def load(self, path):
        rows = entries(path.read_bytes())[1]
        self.path = path
        self.path_label.set(str(path))
        self.controls.clear()
        for w in self.rows.winfo_children():
            w.destroy()
        groups = {}
        for field,kind in FIELDS.items():
            if field not in rows:
                continue
            section = field[0]
            if section not in groups:
                card = ui.panel(self.rows,{'DISPLAY':'Display','UI':'Interface','SOUND':'Sound'}[section])
                grid = ttk.Frame(card,style='Card.TFrame')
                grid.pack(fill='x')
                grid.columnconfigure(0,weight=1)
                groups[section] = grid
            grid = groups[section]
            row = grid.grid_size()[1]
            old = rows[field][1]
            var = tk.StringVar(value=old)
            self.controls[field] = (var,old)
            ttk.Label(grid,text=field[1],style='Card.TLabel',wraplength=265).grid(row=row,column=0,sticky='w')
            if kind=='bool':
                control = ttk.Combobox(grid,textvariable=var,values=('true','false'),state='readonly',width=9)
            else:
                control = ttk.Entry(grid,textvariable=var,width=11)
            control.grid(row=row,column=1,sticky='e',pady=2)
        for widget in (self.apply,self.restore):
            widget.state(['!disabled'] if rows else ['disabled'])
        self.app.route_field_wheels(self.rows)
        if not rows:
            ttk.Label(self.rows,text='This file contains no supported keys.').pack(anchor='w')

    def commit(self, restore):
        if not self.path:
            return
        path = self.path
        edits = {k:v.get().strip() for k,(v,old) in self.controls.items() if v.get().strip()!=old}
        def done(_):
            self.load(path)
            self.app.notice('Original INI values restored.' if restore else 'Client settings saved.')
        self.app.job('Processing configuration…',lambda report:change(path,edits,settings.location().parent,restore),done)
