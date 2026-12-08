"""Main window for PoE 2 View."""
import queue
import threading
import sys
import webbrowser
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import audio_banks
import client_options
import engine
import ggpk_tools
import profile_tools
import settings
import ui
import updates
from version import VERSION

SECTIONS = (
    ('GAME PROFILE', (
        ('options','Map and effects','Close the game before applying a profile or restoring the original files.'),
        ('params','Parameters','Pointer distance, object icons and Atlas beam color'),
        ('filters','Filters and colors','Enter one path or pattern per line. Leave Include empty to match all paths.'),
        ('resources','Resource editor','Find, extract and replace client resources'),
        ('icons','Minimap icons','Replace individual icon atlas cells with PNG images'))),
    ('TOOLS', (
        ('ini','Client settings','Display, interface and sound settings from the client INI'),
        ('audio','Sound banks','Select and mute individual FMOD samples'),
        ('pack','GGPK archive','Extract resources and build a copy of the archive'),
        ('timer','Area timer','Time spent in each area, read from Client.txt'))),
)
PROFILE_PAGES = {item[0] for item in SECTIONS[0][1]}


class App:
    def __init__(self, root):
        self.root = root
        self.last_preferences = settings.load()
        self.migrate_active_options()
        p = self.last_preferences
        self.folder = tk.StringVar(value=p['folder'])
        self.zoom_on = tk.BooleanVar(value=p['zoom_on'])
        self.reveal_on = tk.BooleanVar(value=p['reveal_on'])
        self.zoom = tk.StringVar(value=str(p['zoom']))
        self.auto = tk.BooleanVar(value=p['auto_apply'])
        self.refresh = tk.BooleanVar(value=p['refresh_campaign'])
        self.status = tk.StringVar(value='Choose the game folder or its Bundles2 folder.' if not p['folder'] else 'Ready to check resources.')
        self.validation = tk.StringVar()
        self.notice_revision = 0
        self.busy = False
        self.update_release = None
        self.restarting = False
        self.events = queue.Queue()
        self.save_timer = None
        self.job_done = None
        self.disabled = []
        self.timer = None
        self.floating = None
        self.page = None
        self.pages = {}
        self.nav = {}
        self.headings = {}
        self.ready = False
        ui.theme(root)
        root.title(f'PoE 2 View · {VERSION}')
        icon = Path(__file__).parent/'view.ico'
        if root.tk.call('tk','windowingsystem')=='win32' and icon.is_file():
            root.iconbitmap(str(icon))
        width = max(790,min(1100,root.winfo_screenwidth()-60))
        height = max(560,min(790,root.winfo_screenheight()-100))
        root.geometry(f'{width}x{height}')
        root.minsize(790,550)
        root.columnconfigure(1,weight=1)
        root.rowconfigure(0,weight=1)
        self.profile = profile_tools.ProfileEditor(self)
        self.build_sidebar()
        self.build_workspace()
        self.profile.bind_changes()
        self.ready = True
        self.show('options')
        self.route_field_wheels(root)
        for var in (self.zoom_on,self.reveal_on,self.zoom,self.auto,self.refresh):
            var.trace_add('write',self.schedule_save)
        self.folder.trace_add('write',self.folder_changed)
        root.bind('<MouseWheel>',self.wheel,add='+')
        root.bind('<FocusIn>',self.focus_into_view,add='+')
        root.protocol('WM_DELETE_WINDOW',self.close)
        self.poll_id = root.after(100,self.poll)
        self.startup_id = root.after(450,self.startup) if self.folder.get() else None

    def migrate_active_options(self):
        p = self.last_preferences
        if not p['folder'] or 'profile' in p:
            return
        try:
            root = engine.normalize_root(p['folder'])
            state = engine.read_state(root/engine.STORE)
            if state and engine.matches(root,state['hashes']):
                for key in ('zoom_on','reveal_on','zoom'):
                    if key in state:
                        p[key] = state[key]
                p['profile'] = engine.smoother.profile(state.get('profile'))
        except (OSError,ValueError):
            pass

    def build_sidebar(self):
        side = tk.Frame(self.root,bg=ui.NAV,width=192)
        side.grid(row=0,column=0,sticky='nsew')
        side.grid_propagate(False)
        side.columnconfigure(0,weight=1)
        side.rowconfigure(1,weight=1)
        brand = tk.Frame(side,bg=ui.NAV)
        brand.grid(row=0,column=0,sticky='ew',padx=15,pady=(19,15))
        mark = tk.Canvas(brand,width=30,height=32,background=ui.NAV,highlightthickness=0)
        mark.pack(side='left',padx=(0,8))
        for y in (17,12,7):
            mark.create_line(2,y+5,14,y+11,27,y+5,fill=ui.ACCENT,width=2)
        mark.create_line(2,12,14,5,27,12,fill=ui.ACCENT,width=2)
        tk.Label(brand,text='PoE 2 View',font=(ui.FONT,15,'bold'),bg=ui.NAV,fg=ui.FG).pack(side='left')
        menu = tk.Frame(side,bg=ui.NAV)
        menu.grid(row=1,column=0,sticky='new')
        for group, items in SECTIONS:
            tk.Label(menu,text=group,bg=ui.NAV,fg=ui.MUTED,font=(ui.FONT,8,'bold')).pack(anchor='w',padx=18,pady=(9,5))
            for key, title, caption in items:
                line = tk.Frame(menu,bg=ui.NAV)
                line.pack(fill='x',padx=8,pady=1)
                stripe = tk.Frame(line,bg=ui.NAV,width=3)
                stripe.pack(side='left',fill='y')
                btn = tk.Button(line,text=title,command=lambda k=key:self.show(k),anchor='w',
                                relief='flat',bd=0,highlightthickness=1,highlightcolor=ui.ACCENT,
                                highlightbackground=ui.NAV,bg=ui.NAV,fg=ui.MUTED,activebackground=ui.ACTIVE,
                                activeforeground=ui.ACCENT,padx=9,pady=4,font=(ui.FONT,10))
                btn.pack(side='left',fill='x',expand=True)
                self.nav[key] = (btn,stripe)
                self.headings[key] = (title,caption)
        footer = tk.Frame(side,bg=ui.NAV)
        footer.grid(row=2,column=0,sticky='ew',padx=15,pady=(4,12))
        self.update_button = tk.Button(footer,text='Check updates',command=self.update_clicked,
                                      bg=ui.NAV,fg=ui.ACCENT,activebackground=ui.ACTIVE,
                                      activeforeground=ui.FG,relief='flat',bd=0,anchor='w',
                                      font=(ui.FONT,10),padx=3,pady=3)
        self.update_button.pack(anchor='w')
        tk.Label(footer,text=f'PoE 2 View   /   {VERSION}',bg=ui.NAV,fg=ui.MUTED,font=(ui.FONT,9)).pack(anchor='w',padx=3)

    def update_clicked(self):
        if self.busy:
            return
        release=self.update_release
        if release is None:
            def checked(result):
                self.update_release=result
                if result:
                    self.update_button.configure(text='Update' if updates.portable() else 'Open release')
                    self.notice(f'PoE 2 View {result.version} is available.')
                else:
                    self.notice(f'PoE 2 View {VERSION} is up to date.')
            self.job('Checking GitHub Releases…',lambda log:updates.available(),checked)
        elif not updates.portable():
            webbrowser.open(f'{updates.RELEASES}/tag/v{release.version}')
        elif self.save():
            def restart(_):
                self.restarting=True
                self.root.destroy()
            self.job(f'Downloading {release.version}…',
                     lambda log:updates.install(release,Path(sys.executable),log),restart)

    def build_workspace(self):
        main = ttk.Frame(self.root,padding=(18,13,16,10))
        main.grid(row=0,column=1,sticky='nsew')
        main.columnconfigure(0,weight=1)
        main.rowconfigure(3,weight=1)
        pathrow = ttk.Frame(main)
        pathrow.grid(row=0,column=0,sticky='ew',pady=(0,10))
        ttk.Label(pathrow,text='Game folder',style='Muted.TLabel').pack(side='left',padx=(0,8))
        self.entry = ttk.Entry(pathrow,textvariable=self.folder,width=12)
        self.entry.pack(side='left',fill='x',expand=True)
        self.entry.bind('<Return>',lambda _:self.run('check'))
        ttk.Button(pathrow,text='Browse…',command=self.browse).pack(side='left',padx=(5,0))
        ttk.Separator(main).grid(row=1,column=0,sticky='ew')
        header = ttk.Frame(main)
        header.grid(row=2,column=0,sticky='ew',pady=(10,10))
        top = ttk.Frame(header)
        top.pack(fill='x')
        self.title = ttk.Label(top,style='Title.TLabel')
        self.title.pack(side='left')
        self.counter = ttk.Label(top,textvariable=self.profile.count,style='Count.TLabel')
        self.caption = ttk.Label(header,style='Muted.TLabel',wraplength=460)
        self.caption.pack(anchor='w')
        stack = ttk.Frame(main)
        stack.grid(row=3,column=0,sticky='nsew')
        stack.columnconfigure(0,weight=1)
        stack.rowconfigure(0,weight=1)
        for key in self.nav:
            view = ui.Scroller(stack)
            self.pages[key] = view
        for key, build in [('options', self.profile.options_page),('params', self.profile.params_page),
                           ('filters',self.profile.filters_page),('resources',self.profile.resources_page),
                           ('icons',self.profile.icons_page)]:
            build(self.pages[key].body)
        self.ini = client_options.ClientPage(self,self.pages['ini'].body)
        self.audio = audio_banks.AudioPage(self,self.pages['audio'].body)
        self.pack_page = ggpk_tools.PackPage(self,self.pages['pack'].body)
        self.build_timer(self.pages['timer'].body)
        ttk.Separator(main).grid(row=4,column=0,sticky='ew',pady=(4,4))
        self.foot = ttk.Frame(main)
        self.foot.grid(row=5,column=0,sticky='ew')
        self.scope = ttk.Frame(self.foot)
        self.autocheck = ttk.Checkbutton(self.scope,text='Apply profile when the editor starts',variable=self.auto)
        self.autocheck.pack(anchor='w')
        ttk.Checkbutton(self.scope,text='Refresh active campaign landmarks after game updates',
                        variable=self.refresh).pack(anchor='w')
        actions = ttk.Frame(self.scope)
        actions.pack(fill='x',pady=(4,3))
        self.apply = ttk.Button(actions,text='Apply profile',style='Accent.TButton',command=lambda:self.run('apply'))
        self.apply.pack(side='left')
        ttk.Button(actions,text='Restore originals',command=lambda:self.run('restore')).pack(side='left',padx=5)
        ttk.Button(actions,text='Check files',command=lambda:self.run('check')).pack(side='right')
        ttk.Button(actions,text='Scan report…',command=self.scan_report).pack(side='right',padx=5)
        self.feedback = ttk.Frame(self.foot)
        self.feedback.pack(fill='x',pady=(2,0))
        self.warning = ttk.Label(self.feedback,textvariable=self.validation,foreground=ui.ERROR,wraplength=460)
        self.statuslabel = ttk.Label(self.feedback,textvariable=self.status,style='Muted.TLabel',wraplength=530)
        self.statuslabel.pack(anchor='w')
        self.feedback.bind('<Configure>',lambda e:self.statuslabel.configure(wraplength=max(200,e.width-4)))
        self.progress = ttk.Progressbar(self.feedback,mode='indeterminate')

    def build_timer(self,parent):
        card = ui.panel(parent,'Current area')
        self.timer_label = ttk.Label(card,text='No log connected.',style='CardTitle.TLabel',wraplength=450)
        self.timer_label.pack(anchor='w',pady=8)
        row = ttk.Frame(card,style='Card.TFrame')
        row.pack(fill='x')
        ttk.Button(row,text='Read log',command=lambda:self.guard(self.visit_timer)).pack(side='left',padx=(0,6))
        ttk.Button(row,text='Show over game',command=lambda:self.guard(self.float_timer)).pack(side='left')

    def visit_timer(self):
        if self.timer:
            return
        if not self.folder.get().strip():
            self.timer_label.configure(text='Choose the game folder to read its log.')
            return
        try:
            self.timer = profile_tools.AreaTimer(self.root,self.folder.get())
        except (ValueError,OSError) as exc:
            self.timer_label.configure(text=str(exc))
            return
        self.timer_label.configure(textvariable=self.timer.display)

    def float_timer(self):
        self.visit_timer()
        if not self.timer:
            return
        if self.floating is not None and self.floating.winfo_exists():
            self.floating.lift()
            return
        self.floating = tk.Toplevel(self.root)
        self.floating.title('Area timer')
        self.floating.attributes('-topmost',True)
        ttk.Label(self.floating,textvariable=self.timer.display,padding=10,font=(ui.FONT,14)).pack()

    def folder_changed(self,*_):
        if self.startup_id:
            self.root.after_cancel(self.startup_id)
            self.startup_id = None
        self.profile.stage_text()
        self.profile.reset_resources()
        if self.timer:
            self.timer.stop()
            self.timer = None
        if self.floating is not None and self.floating.winfo_exists():
            self.floating.destroy()
        self.timer_label.configure(textvariable='',text='Click Read log.')
        self.audio.game = None
        self.audio.names = []
        self.audio.filter()
        if self.page=='audio':
            self.guard(self.audio.visit)
        self.schedule_save()

    def show(self,key):
        if self.busy:
            return
        if self.page:
            self.pages[self.page].grid_remove()
        self.page = key
        for id_,(button,stripe) in self.nav.items():
            selected = id_==key
            color = ui.ACTIVE if selected else ui.NAV
            button.configure(bg=color,fg=ui.ACCENT if selected else ui.MUTED,
                             font=(ui.FONT,10,'bold' if selected else 'normal'),highlightbackground=color)
            stripe.configure(bg=ui.ACCENT if selected else ui.NAV)
        title,caption = self.headings[key]
        self.title.configure(text=title)
        self.caption.configure(text=caption)
        self.pages[key].grid(row=0,column=0,sticky='nsew')
        if key=='options':
            self.counter.pack(side='right',padx=(5,0))
        else:
            self.counter.pack_forget()
        if key in PROFILE_PAGES:
            self.scope.pack(fill='x',before=self.feedback)
        else:
            self.scope.pack_forget()
        visit = {'ini':self.ini.visit,'audio':self.audio.visit,'timer':self.visit_timer}.get(key)
        if visit:
            self.guard(visit)

    def route_field_wheels(self,parent):
        for widget in parent.winfo_children():
            if isinstance(widget,(ttk.Spinbox,ttk.Combobox)):
                def scroll(e):
                    if self.page:
                        self.pages[self.page].canvas.yview_scroll(-int(e.delta/120)*3,'units')
                    return 'break'
                widget.bind('<MouseWheel>',scroll)
            else:
                self.route_field_wheels(widget)

    def wheel(self,e):
        if self.page is None:
            return
        view = self.pages[self.page]
        target = self.root.winfo_containing(e.x_root,e.y_root)
        if not target or not (str(target)==str(view.canvas) or str(target).startswith(str(view.body))):
            return
        if isinstance(target,(tk.Listbox,tk.Text,ttk.Combobox)) or isinstance(target,tk.Canvas) and target!=view.canvas:
            return
        view.canvas.yview_scroll(-int(e.delta/120)*3,'units')

    def focus_into_view(self,e):
        if self.page and str(e.widget).startswith(str(self.pages[self.page].body)+'.'):
            self.pages[self.page].reveal(e.widget)

    def notice(self, text, error=False):
        self.notice_revision += 1
        self.status.set(text)
        self.statuslabel.configure(foreground=ui.ERROR if error else ui.MUTED)

    def guard(self, callback):
        if self.busy:
            return
        try:
            callback()
        except (ValueError,OSError,RuntimeError,KeyError,TypeError) as exc:
            self.notice(str(exc),True)

    def snapshot(self):
        p = dict(self.last_preferences)
        p.update(folder=self.folder.get().strip(),zoom_on=self.zoom_on.get(),reveal_on=self.reveal_on.get(),
                 auto_apply=self.auto.get(),refresh_campaign=self.refresh.get(),profile=self.profile.value())
        try:
            z = float(self.zoom.get().replace(',','.'))
            if not 1<=z<=2:
                raise ValueError()
            p['zoom'] = z
        except ValueError:
            if p['zoom_on']:
                raise ValueError('Map and effects → Zoom. Enter a value from 1 to 2.') from None
        return p

    def schedule_save(self,*_):
        if not self.ready:
            return
        if self.save_timer:
            self.root.after_cancel(self.save_timer)
        revision = self.notice_revision
        self.save_timer = self.root.after(350,lambda:self.save(feedback=revision==self.notice_revision))

    def save(self,feedback=False):
        if self.save_timer:
            self.root.after_cancel(self.save_timer)
            self.save_timer = None
        try:
            p = self.snapshot()
            settings.save(p)
            self.last_preferences = p
        except (ValueError,OSError) as exc:
            self.validation.set(str(exc))
            self.warning.pack(anchor='w',before=self.statuslabel)
            return False
        self.validation.set('')
        self.warning.pack_forget()
        if feedback and not self.busy and self.page in PROFILE_PAGES:
            self.notice('Editor settings saved. Click Apply profile to write the changes to the game.')
        return True

    def browse(self):
        selected = filedialog.askdirectory(parent=self.root,title='Path of Exile 2 or Bundles2 folder',
                                          initialdir=self.folder.get() or None)
        if selected:
            self.folder.set(selected)
            self.run('check')

    def startup(self):
        self.startup_id = None
        if self.auto.get():
            self.run('apply')
        elif self.refresh.get() and self.profile.vars['terrain_marks'].get():
            path = self.folder.get().strip()
            def refresh(log):
                result = engine.inspect(path,log)
                if result.get('refresh_campaign'):
                    engine.operate(path,log=log,refresh_campaign=True)
                else:
                    log(result['message'])
            self.job('Checking the installed campaign map…',refresh)
        else:
            self.run('check')

    def scan_report(self):
        folder = self.folder.get().strip()
        if not folder:
            self.notice('Choose the game folder first.',True)
            return
        dest = filedialog.asksaveasfilename(parent=self.root,title='Save campaign scan report',
                                            initialfile='campaign-report.json',defaultextension='.json',
                                            filetypes=[('JSON report','*.json')])
        if dest:
            hide_explored=self.profile.hide_explored.get()
            self.job('Scanning campaign resources…',lambda log:scan_to_file(folder,dest,log,hide_explored),
                     lambda result:self.notice(result+' Scan report saved.'))

    def run(self,mode):
        if self.busy:
            return
        path = self.folder.get().strip()
        if not path:
            self.notice('Choose the game folder first.', True)
            return
        if mode=='check':
            self.job('Checking resources…',lambda report:engine.inspect(path,report),
                     lambda result:self.notice(result['message']))
            return
        if mode=='apply' and not self.save():
            return
        p = self.last_preferences
        z = p['zoom'] if p['zoom_on'] and mode=='apply' else 1.6
        self.job('Preparing files…',
                 lambda report:engine.operate(path,p['zoom_on'],p['reveal_on'],z,mode=='restore',report,p.get('profile')))

    def job(self,label,work,done=None):
        if self.busy:
            return
        if self.startup_id:
            self.root.after_cancel(self.startup_id)
            self.startup_id = None
        self.busy = True
        self.job_done = done
        self.notice(label)
        self.disabled = []
        def lock_tree(parent):
            for widget in parent.winfo_children():
                if isinstance(widget,(ttk.Button,ttk.Entry,ttk.Combobox,ttk.Spinbox,ttk.Checkbutton,
                                      tk.Button,tk.Checkbutton,tk.Text,tk.Listbox)):
                    state = str(widget.cget('state'))
                    if state!='disabled' and not (isinstance(widget,ttk.Widget) and widget.instate(['disabled'])):
                        self.disabled.append((widget,state))
                        widget.configure(state='disabled')
                else:
                    lock_tree(widget)
        lock_tree(self.root)
        self.progress.pack(fill='x',pady=(3,0))
        self.progress.start(14)
        def worker():
            try:
                result = work(lambda msg:self.events.put(('status',msg)))
                self.events.put(('done',result))
            except Exception as exc:
                self.events.put(('error',str(exc)))
        threading.Thread(target=worker,daemon=False).start()

    def poll(self):
        while True:
            try:
                kind, value = self.events.get_nowait()
            except queue.Empty:
                break
            if kind=='status':
                self.notice(value)
                continue
            self.busy = False
            self.progress.stop()
            self.progress.pack_forget()
            for widget,state in self.disabled:
                if widget.winfo_exists():
                    widget.configure(state=state)
            self.disabled.clear()
            if kind=='error':
                self.notice(value,True)
            elif self.job_done:
                self.guard(lambda:self.job_done(value))
                if self.restarting:
                    return
            self.job_done = None
        self.poll_id = self.root.after(100,self.poll)

    def close(self):
        if self.busy:
            self.notice('Wait for the current operation to finish.')
            return
        if not self.save() and not messagebox.askyesno('Close the editor?',
                self.validation.get()+' Close without saving the latest changes?',parent=self.root):
            return
        if self.timer:
            self.timer.stop()
        self.root.after_cancel(self.poll_id)
        if self.startup_id:
            self.root.after_cancel(self.startup_id)
        self.root.destroy()


def scan_to_file(folder,dest,log=lambda s:None,hide_explored=True):
    root,base=profile_tools.original(folder)
    index_path=base/'_.index.bin'
    index=engine.catalog.Catalog(index_path)
    _,report=engine.campaign_scan.discover(index,base,root,log,hide_explored=hide_explored)
    report['index_sha256']=engine.digest(index_path)
    engine.atomic_json(Path(dest),report)
    return engine.campaign_scan.summary(report)


if __name__=='__main__':
    import sys
    if len(sys.argv)>1:
        import argparse
        parser=argparse.ArgumentParser(description='Scan original campaign resources without applying a profile.')
        parser.add_argument('--scan-campaign',required=True,metavar='GAME_FOLDER')
        parser.add_argument('--report',required=True,type=Path,metavar='FILE.json')
        args=parser.parse_args()
        try:
            result=scan_to_file(args.scan_campaign,args.report)
            if sys.stdout: print(result)
        except (ValueError,OSError) as exc:
            if sys.stderr: print(str(exc),file=sys.stderr)
            sys.exit(1)
        sys.exit(0)
    root = tk.Tk()
    App(root)
    root.after_idle(updates.signal_ready)
    root.mainloop()
