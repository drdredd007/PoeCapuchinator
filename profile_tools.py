"""Game resource lookup, profile exchange and area timing."""
import datetime
import json
from pathlib import Path
import re
from itertools import islice
import time
import tkinter as tk
from tkinter import ttk, filedialog, colorchooser
import engine
import ui
import catalog
import smoother


def original(root):
    root=engine.normalize_root(root)
    if not (root/'_.index.bin').is_file(): raise ValueError('Choose the game folder.')
    store=root/engine.STORE
    if (store/'journal.json').exists():raise ValueError('Finish recovery first.')
    state=engine.read_state(store)
    if state and engine.matches(root,state['hashes']):
        base=(store/engine.reader.safe_relative(state.get('base','original'))).resolve()
        if not base.is_relative_to(store.resolve()): raise ValueError('Backup points outside the working folder.')
        engine.verify(base,state.get('original_hashes',{}))
        return root,base
    return root,root


def read_original(folder,name):
    root,base=original(folder)
    idx=catalog.Catalog(base/'_.index.bin')
    return idx.read(idx.records({name})[name],base,root)


def read_profile(path):
    raw=Path(path).read_bytes()
    if len(raw)>100*1024**2:raise ValueError('The profile file is too large.')
    d=json.loads(raw)
    if not isinstance(d,dict) or d.get('format') not in ('poe2-view-profile-1','poe2-view-profile-2','poe2-view-profile-3'):raise ValueError('Unknown profile format.')
    if d.get('game','poe2')!='poe2':raise ValueError('This profile is for a different game.')
    if not isinstance(d.get('profile'),dict):raise ValueError('The file does not contain a profile.')
    return smoother.profile(d['profile'])


def save_profile(path,profile):
    data=smoother.profile(profile)
    fmt='poe2-view-profile-2' if data['entrance_only'] else 'poe2-view-profile-1'
    if 'terrain_marks' in data['options'] and data['hide_explored_landmarks']:
        fmt='poe2-view-profile-3'
    engine.atomic_json(Path(path),{'format':fmt,'game':'poe2','profile':data})


AREA = re.compile(r'^(\d{4}/\d\d/\d\d \d\d:\d\d:\d\d).*?\] (?:Generating level \d+ area "([^"]+)"|\[SCENE\] Set Source \[([^\]]+)\])')
class AreaTimer:
    def __init__(self,parent,folder):
        root=engine.normalize_root(folder)
        self.log=root.parent/'logs'/'Client.txt'
        if not self.log.is_file():raise ValueError('The game creates logs/Client.txt when it starts.')
        self.parent = parent
        self.display = tk.StringVar(parent, value='Waiting for area entry')
        self.job = None
        self.pos=0;self.identity=None;self.since=None;self.name='';self.pending=b'';self.has_generation=False
        self.tick()
    def tick(self):
        try:
            with self.log.open('rb') as f:
                stat=self.log.stat();identity=(stat.st_dev,stat.st_ino)
                if self.identity!=identity or stat.st_size<self.pos:
                    self.pos=max(0,stat.st_size-2*1024**2);self.identity=identity;self.pending=b'';self.since=None;self.name='';self.has_generation=False
                f.seek(self.pos);chunk=f.read(2*1024**2);self.pos=f.tell()
            parts=(self.pending+chunk).split(b'\n');self.pending=parts.pop()[-8192:]
            for line in parts:
                line=line.decode('utf-8',errors='replace').rstrip()
                m=AREA.search(line)
                if not m:continue
                name=m[2] or m[3]
                if not name or name.strip('()').lower() in ('','unknown','none','null'):continue
                if m[2] or self.since is None or (not self.has_generation and name!=self.name):
                    self.since=datetime.datetime.strptime(m[1],'%Y/%m/%d %H:%M:%S').timestamp()
                if m[2]:self.has_generation=True
                self.name=name
            if self.since is None:self.display.set('Waiting for area entry')
            else:
                seconds=max(0,int(time.time()-self.since));self.display.set(f'{self.name}   {seconds//60:02d}:{seconds%60:02d}')
        except (OSError,ValueError) as e:self.display.set(str(e))
        self.job = self.parent.after(1000, self.tick)

    def stop(self):
        if self.job is not None:
            self.parent.after_cancel(self.job)
            self.job = None


GROUPS = {
    'Area map and Atlas': ('terrain_marks','icon_range','chests','monsters','league_marks','atlasfog','beams'),
    'Particles and effects': ('soft','weather','mtx','full_mtx','trails','particles','effects','materials','all_materials'),
    'Environment and lighting': ('daylight','bloom','shadows','fog','terrain'),
    'Characters and objects': ('creatures',),
    'Sound': ('quiet_skills','quiet_monsters','quiet_environment','quiet_dialogue'),
}
OPTION_LABELS = {
    **smoother.OPTIONS,
    'particles':'Disable all particles (.pet)', 'effects':'Disable all effect packs (.epk)',
    'soft':'Remove hit and blood particles', 'weather':'Remove weather effects',
    'mtx':'Remove cosmetic MTX particles', 'full_mtx':'Remove MTX effects and materials',
    'materials':'Disable effect materials', 'all_materials':'Disable all materials (.mat)',
    'terrain':'Hide terrain decorations', 'fog':'Remove Delirium fog and effects',
    'shadows':'Disable directional light shadows',
}
PARAMS = {
    'Minimap and Atlas': (
        ('pointer_distance','MinimapIconPointerMaxDistance','1–10 000'),
        ('marker_icon','marker_icon','ID'),
        ('beam_rgb','beam_rgb','#RRGGBB')),
}
NUMERIC = {'pointer_distance'}
HIDE_EXPLORED_LABEL = 'Hide custom markers in explored areas'


class ProfileEditor:
    def __init__(self, app):
        self.app = app
        self.w = app.root
        self.p = smoother.profile(app.last_preferences.get('profile'))
        self.vars = {key: tk.BooleanVar(value=key in self.p['options']) for key in smoother.OPTIONS}
        self.params = {key: tk.StringVar(value=self.p[key]) for fields in PARAMS.values() for key, _, _ in fields}
        self.entrance_only = tk.BooleanVar(value=self.p['entrance_only'])
        self.hide_explored = tk.BooleanVar(value=self.p['hide_explored_landmarks'])
        self.groups = []
        self.atlas_frame = None
        self.count = tk.StringVar()
        self.editor_name = None

    def button(self, parent, label, action):
        button = ttk.Button(parent, text=label, command=lambda: self.app.guard(action))
        button.pack(side='left', padx=(0, 5))
        return button

    def bind_changes(self):
        for v in self.vars.values():
            v.trace_add('write', self.changed_options)
        for v in self.params.values():
            v.trace_add('write', self.app.schedule_save)
        self.entrance_only.trace_add('write', self.app.schedule_save)
        self.hide_explored.trace_add('write', self.app.schedule_save)
        self.changed_options()

    def changed_options(self, *_):
        selected = {k for k,v in self.vars.items() if v.get()}
        self.hide_toggle.configure(state='normal' if 'terrain_marks' in selected else 'disabled')
        name = next((name for name,options in smoother.PRESETS.items() if selected==set(options)),None)
        self.presets.set(name or ('Custom' if selected else 'No effects'))
        self.count.set(f'Selected effects: {len(selected)} / {len(self.vars)}')
        self.app.schedule_save()

    def options_page(self, parent):
        bar = ttk.Frame(parent)
        bar.pack(fill='x', pady=(0, 10))
        ttk.Label(bar, text='Preset').pack(side='left', padx=(0, 6))
        self.presets = ttk.Combobox(bar, state='readonly', values=['No effects',*smoother.PRESETS], width=20)
        self.presets.set('Choose preset…')
        self.presets.pack(side='left',padx=(0,8))
        self.presets.bind('<<ComboboxSelected>>', lambda e: self.set_options(smoother.PRESETS.get(self.presets.get(), ())))
        self.button(bar, 'Import…', self.load)
        self.button(bar, 'Export…', self.export)
        core = ui.panel(parent, 'Camera and map')
        line = ttk.Frame(core, style='Card.TFrame')
        line.pack(fill='x')
        for col in (0, 1):
            line.columnconfigure(col, weight=1, uniform='pair')
        ui.toggle(line, 'Camera distance', self.app.zoom_on).grid(row=0, column=0, sticky='ew')
        ui.toggle(line, 'Map outline', self.app.reveal_on).grid(row=0, column=1, sticky='ew')
        zoom = ttk.Frame(line, style='Card.TFrame')
        zoom.grid(row=1, column=0, sticky='w', padx=5)
        ttk.Label(zoom, text='Zoom', style='CardMuted.TLabel').pack(side='left', padx=(0, 5))
        ttk.Spinbox(zoom, from_=1, to=2, increment=.1, textvariable=self.app.zoom, width=6).pack(side='left')
        ttk.Label(line, text='Show unexplored terrain outlines', style='CardMuted.TLabel',
                  wraplength=200).grid(row=1, column=1, sticky='w', padx=6)
        tools = ttk.Frame(parent)
        tools.pack(fill='x', pady=(8, 8))
        ttk.Label(tools, text='Effects', style='Group.TLabel').pack(side='left')
        self.query_options = tk.StringVar()
        self.query_options.trace_add('write', self.filter_options)
        ttk.Entry(tools, textvariable=self.query_options, width=18).pack(side='right')
        ttk.Label(tools, text='Search', style='Muted.TLabel').pack(side='right', padx=6)
        self.no_matches = ttk.Label(parent, text='No matches. Try another search.', style='Muted.TLabel')
        for title, keys in GROUPS.items():
            card = ui.panel(parent, title)
            grid = ttk.Frame(card, style='Card.TFrame')
            grid.pack(fill='x')
            for col in (0, 1):
                grid.columnconfigure(col, weight=1, uniform='effects')
            rows = []
            for key in keys:
                if key=='terrain_marks':
                    widget=ttk.Frame(grid,style='Card.TFrame')
                    ui.toggle(widget,OPTION_LABELS[key],self.vars[key]).pack(fill='x')
                    self.hide_toggle=ui.toggle(widget,HIDE_EXPLORED_LABEL,self.hide_explored)
                    self.hide_toggle.pack(fill='x',padx=(16,0))
                else:
                    widget=ui.toggle(grid,OPTION_LABELS[key],self.vars[key])
                rows.append((key,widget))
            self.groups.append((title, card, rows))
        self.filter_options()

    def filter_options(self, *_):
        q = self.query_options.get().strip().casefold()
        any_match = False
        self.no_matches.pack_forget()
        for title, card, rows in self.groups:
            card.pack_forget()
            shown = [(k,w) for k,w in rows if q in ' '.join((title,OPTION_LABELS[k],smoother.OPTIONS[k],k,
                     HIDE_EXPLORED_LABEL if k=='terrain_marks' else '')).casefold()]
            for _, widget in rows:
                widget.grid_forget()
            if shown:
                any_match = True
                card.pack(fill='x', pady=(0, 7))
                for i, (_, widget) in enumerate(shown):
                    widget.grid(row=i//2, column=i%2, sticky='ew', padx=(0, 4))
        if not any_match:
            self.no_matches.pack(anchor='w')

    def set_options(self, options):
        for key, var in self.vars.items():
            var.set(key in options)

    def params_page(self, parent):
        for title, fields in PARAMS.items():
            card = ui.panel(parent, title)
            grid = ttk.Frame(card, style='Card.TFrame')
            grid.pack(fill='x')
            grid.columnconfigure(1, weight=1)
            for key, label, hint in fields:
                i=grid.grid_size()[1]
                ttk.Label(grid, text=label, style='Card.TLabel').grid(row=i,column=0,sticky='w',pady=3,padx=(0,12))
                ttk.Entry(grid, textvariable=self.params[key], width=11).grid(row=i,column=1,sticky='ew',pady=2)
                ttk.Label(grid, text=hint, style='CardMuted.TLabel',wraplength=105).grid(row=i,column=2,sticky='w',padx=7)
                if key.endswith('_rgb'):
                    self.button_in_grid(grid, i, key)
                if key=='pointer_distance':
                    ui.toggle(grid,'Limit pointer distance change to Entrance',self.entrance_only).grid(
                        row=i+1,column=0,columnspan=3,sticky='ew',pady=(0,5))
        ttk.Label(parent,text='Icon changes apply to PoE 2 objects that already define an icon.',
                  style='Muted.TLabel',wraplength=440).pack(anchor='w')

    def button_in_grid(self, parent, row, key):
        def choose():
            col = colorchooser.askcolor(parent=self.w)[1]
            if col:
                self.params[key].set(col)
        ttk.Button(parent, text='Color…', command=choose).grid(row=row, column=3, padx=(0, 3))

    def filters_page(self, parent):
        self.filters = {}
        for key, label in [('include','Include paths'),('exclude','Exclude paths and skills')]:
            card = ui.panel(parent, label)
            box = ui.text_box(card, 3, undo=True)
            box.insert('1.0', '\n'.join(self.p[key]))
            box.edit_modified(False)
            box.pack(fill='x')
            self.filters[key] = box
            def edited(event):
                if event.widget.edit_modified():
                    event.widget.edit_modified(False)
                    self.app.schedule_save()
            box.bind('<<Modified>>', edited)
        card = ui.panel(parent, 'Modifier colors')
        self.phrase = tk.StringVar()
        line = ttk.Frame(card, style='Card.TFrame')
        line.pack(fill='x')
        ttk.Entry(line, textvariable=self.phrase).pack(side='left',fill='x',expand=True,padx=(0,5))
        self.button(line, 'Assign color…', self.add_color)
        self.cl = ui.list_box(card, 4)
        self.refresh_colors()
        self.button(card, 'Remove selected color', self.drop_color)

    def value(self):
        self.stage_text()
        values = dict(self.p)
        values['entrance_only'] = self.entrance_only.get()
        values['hide_explored_landmarks'] = self.hide_explored.get()
        values['options'] = [k for k, v in self.vars.items() if v.get()]
        for key, box in self.filters.items():
            values[key] = [s for s in box.get('1.0','end-1c').splitlines() if s.strip()]
        for fields in PARAMS.values():
            for key, label, hint in fields:
                raw = self.params[key].get().strip()
                try:
                    value = int(raw) if key in NUMERIC else raw
                    if value != self.p[key]:
                        smoother.profile({key: value})
                    values[key] = value
                except ValueError:
                    raise ValueError(f'Parameters → {label}. Allowed value: {hint or "name"}.') from None
        return smoother.profile(values)

    def load(self):
        path = filedialog.askopenfilename(parent=self.w, filetypes=[('Profile','*.json')])
        if not path:
            return
        loaded = read_profile(path)
        self.reset_resources()
        self.p = loaded
        self.entrance_only.set(loaded['entrance_only'])
        self.hide_explored.set(loaded['hide_explored_landmarks'])
        self.set_options(loaded['options'])
        for key, var in self.params.items():
            var.set(loaded[key])
        for key, box in self.filters.items():
            box.delete('1.0','end')
            box.insert('1.0','\n'.join(loaded[key]))
        self.refresh_colors()
        self.app.schedule_save()
        self.app.notice('Profile loaded from '+Path(path).name)

    def export(self):
        p = self.value()
        path = filedialog.asksaveasfilename(parent=self.w, defaultextension='.json',filetypes=[('Profile','*.json')])
        if path:
            save_profile(path, p)
            self.app.notice('Profile saved to '+Path(path).name)

    def refresh_colors(self):
        self.cl.delete(0, 'end')
        for phrase, color in self.p['colors'].items():
            self.cl.insert('end', f'{color}    {phrase}')
            self.cl.itemconfigure('end', foreground=color)

    def add_color(self):
        phrase = self.phrase.get().strip()
        if not phrase:
            raise ValueError('Enter a phrase from the modifier description.')
        color = colorchooser.askcolor(parent=self.w)[1]
        if color:
            self.p['colors'][phrase] = color
            self.refresh_colors()
            self.app.schedule_save()

    def drop_color(self):
        pos = self.cl.curselection()
        if pos:
            del self.p['colors'][list(self.p['colors'])[pos[0]]]
            self.refresh_colors()
            self.app.schedule_save()

    def resources_page(self, parent):
        card = ui.panel(parent, 'Search resource paths')
        self.query = tk.StringVar()
        row = ttk.Frame(card, style='Card.TFrame')
        row.pack(fill='x')
        entry = ttk.Entry(row, textvariable=self.query)
        entry.pack(side='left', fill='x', expand=True, padx=(0, 5))
        entry.bind('<Return>', lambda e: self.app.guard(self.search))
        self.button(row, 'Search', self.search)
        self.results = ui.list_box(card, 6, horizontal=True)
        self.results.bind('<Double-Button-1>', lambda e: self.app.guard(self.open_text))
        actions = ttk.Frame(card, style='Card.TFrame')
        actions.pack(fill='x')
        self.button(actions, 'Open text', self.open_text)
        self.button(actions, 'Extract…', self.extract)
        self.button(actions, 'Discard edit', self.drop)
        alias = ui.panel(parent, 'Replacement for selected resource')
        self.source = tk.StringVar()
        ttk.Entry(alias, textvariable=self.source).pack(side='left',fill='x',expand=True,padx=(0,5))
        self.button(alias, 'Replace', self.alias)
        editor = ui.panel(parent, 'Resource text')
        self.filename = tk.StringVar(value='Select a text file in the search results.')
        ttk.Label(editor,textvariable=self.filename, style='CardMuted.TLabel',wraplength=460).pack(anchor='w',pady=(0,5))
        self.editor = ui.text_box(editor, 9, undo=True, wrap='char')
        self.editor.pack(fill='x')
        self.editor.configure(state='disabled')
        self.editor_dirty = False
        def edited(_):
            if self.editor.edit_modified():
                self.editor.edit_modified(False)
                if self.editor_name:
                    self.editor_dirty = True
                    self.app.schedule_save()
        self.editor.bind('<<Modified>>', edited)

    def stage_text(self):
        if not self.editor_name or not (self.editor_dirty or self.editor.edit_modified()):
            return
        text = self.editor.get('1.0','end-1c').replace('\n', self.line_ending)
        name = self.editor_name
        if text == self.original_text:
            self.p['edits'].pop(name,None)
        else:
            self.p['aliases'].pop(name,None)
            self.p['edits'][name] = {'sha256': self.original_hash,'text':text}
        self.editor_dirty = False
        self.editor.edit_modified(False)

    def clear_editor(self):
        self.editor_name = None
        self.editor_dirty = False
        self.editor.configure(state='normal')
        self.editor.delete('1.0','end')
        self.editor.edit_modified(False)
        self.editor.configure(state='disabled')
        self.filename.set('Select a text file in the search results.')

    def reset_resources(self):
        self.results.delete(0, 'end')
        self.clear_editor()
        if self.atlas_frame:
            self.atlas_frame.destroy()
            self.atlas_frame = None

    def search(self):
        q = self.query.get().strip().casefold()
        if len(q)<3:
            raise ValueError('Enter at least three characters.')
        folder = self.app.folder.get()
        def find(report):
            _, base = original(folder)
            return list(islice((p for p in catalog.Catalog(base/'_.index.bin').paths() if q in p), 301))
        def show(rows):
            self.results.delete(0,'end')
            if rows:
                self.results.insert('end', *rows[:300])
            self.app.notice(f'Resources found: {len(rows)}.' if len(rows)<301 else 'Showing the first 300 resources. Refine the search to see more.')
        self.app.job('Searching resources…', find, show)

    def selected(self):
        pos = self.results.curselection()
        if not pos:
            raise ValueError('Select a resource in the search results.')
        return self.results.get(pos[0])

    def open_text(self):
        name = self.selected()
        if name in engine.reader.TARGETS.values() or not name.endswith(smoother.CUSTOM_TEXT):
            raise ValueError('This file is available for extraction.')
        self.stage_text()
        folder = self.app.folder.get()
        def read(report):
            data = read_original(folder,name)
            if len(data)>32*1024**2:
                raise ValueError('The built-in editor supports files up to 32 MiB.')
            return smoother.text_codec(data)[0], smoother.hashlib.sha256(data).hexdigest()
        def show(result):
            self.original_text, self.original_hash = result
            self.line_ending = '\r\n' if '\r\n' in self.original_text else '\n'
            self.clear_editor()
            self.editor.configure(state='normal')
            self.editor.insert('1.0',self.p['edits'].get(name,{}).get('text',self.original_text).replace('\r\n','\n'))
            self.editor.edit_reset()
            self.editor.edit_modified(False)
            self.editor_name = name
            self.filename.set(name)
            self.editor.focus_set()
            self.app.notice('Text opened. Edits are saved in the profile.')
        self.app.job('Reading resource…', read, show)

    def extract(self):
        name = self.selected()
        path = filedialog.asksaveasfilename(parent=self.w, initialfile=Path(name).name)
        if path:
            folder = self.app.folder.get()
            self.app.job('Extracting resource…', lambda report: Path(path).write_bytes(read_original(folder,name)),
                         lambda _: self.app.notice('File extracted: '+Path(path).name))

    def drop(self):
        name = self.selected()
        self.p['edits'].pop(name,None)
        self.p['aliases'].pop(name,None)
        if self.editor_name == name:
            self.clear_editor()
        self.app.schedule_save()
        self.app.notice('Edit removed: '+name)

    def alias(self):
        name = self.selected()
        source = self.source.get().strip().lower()
        if not source:
            raise ValueError('Enter the path of another resource of the same type.')
        candidate = {**self.p['aliases'], name:source}
        smoother.profile({'aliases':candidate, 'icons':self.p['icons']})
        self.drop()
        self.p['aliases'] = candidate
        self.app.notice('Replacement added to profile.')

    def icons_page(self, parent):
        self.button_row = ttk.Frame(parent)
        self.button_row.pack(fill='x',pady=(0,8))
        self.button(self.button_row, 'Load atlas from game', self.open_icons)
        self.atlas_host = ttk.Frame(parent)
        self.atlas_host.pack(fill='x')

    def open_icons(self):
        atlas = smoother.icon_atlas
        folder = self.app.folder.get()
        def show(data):
            if self.atlas_frame:
                self.atlas_frame.destroy()
                self.atlas_frame = None
            self.atlas_frame = atlas.edit(self.atlas_host, data, self.p['icons'], self.app.schedule_save)
            self.app.notice('Select an atlas cell.')
        self.app.job('Reading minimap atlas…', lambda report: read_original(folder, atlas.PATH), show)
