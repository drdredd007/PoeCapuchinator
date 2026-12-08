"""Optional standalone GGPK workflow. Writes a new container or a new extraction."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import tkinter as tk
from tkinter import ttk,filedialog
import ui
import engine
import settings


def call_pack(action,pack,directory):
    src=Path(__file__).parent/'ggpk'
    env={**os.environ,'DOTNET_NOLOGO':'1','DOTNET_CLI_TELEMETRY_OPTOUT':'1'}
    def run(args):
        r=subprocess.run(list(map(str,args)),stdout=subprocess.PIPE,stderr=subprocess.STDOUT,env=env,
                         text=True,encoding='utf-8',errors='replace',creationflags=0x08000000 if os.name=='nt' else 0)
        if r.returncode:raise ValueError(r.stdout[-2200:])
    portable=src/'portable'/'Pack.exe'
    if portable.is_file():
        run([portable,action,pack,directory]);return
    dotnet=shutil.which('dotnet')
    if not dotnet:raise ValueError('Content.ggpk requires the portable EXE or .NET Runtime 10.')
    binary=src/'bin'/'Pack.dll'
    if binary.is_file():
        run([dotnet,binary,action,pack,directory]);return
    fingerprint=hashlib.sha256((src/'Program.cs').read_bytes()+(src/'Pack.csproj').read_bytes()).hexdigest()[:16]
    cache=settings.location().parent/'ggpk'/fingerprint
    cache.mkdir(parents=True,exist_ok=True)
    env['DOTNET_CLI_HOME']=str(cache)
    binary=cache/'bin'/'Pack.dll'
    if not binary.is_file():
        for name in ('Program.cs','Pack.csproj'):shutil.copyfile(src/name,cache/name)
        run([dotnet,'build',cache/'Pack.csproj','-c','Release','-o',cache/'bin','--nologo'])
    run([dotnet,binary,action,pack,directory])


def export(pack,output):
    output=Path(output)
    if output.exists():raise ValueError('The destination folder already exists.')
    with tempfile.TemporaryDirectory(dir=output.parent,prefix='.view-extract-') as td:
        target=Path(td)/'Bundles2'
        call_pack('extract',pack,target)
        if not (target/'_.index.bin').is_file():raise ValueError('No Bundles2 index found in the archive.')
        target.rename(output)


def write_copy(pack,folder,output):
    pack,output=Path(pack).resolve(),Path(output).resolve()
    if output.exists() or output==pack:raise ValueError('Choose a new GGPK filename.')
    folder=engine.normalize_root(folder)
    state=engine.read_state(folder/engine.STORE)
    if not state or not state.get('original_hashes'):raise ValueError('Apply the profile to the extracted folder first.')
    engine.verify(folder,state['hashes'])
    with tempfile.TemporaryDirectory(dir=output.parent,prefix='.view-pack-') as td:
        temp=Path(td)/'out.ggpk'
        before=pack.stat();shutil.copyfile(pack,temp)
        after=pack.stat()
        if (before.st_mtime_ns,before.st_size)!=(after.st_mtime_ns,after.st_size):raise ValueError('The source GGPK has changed.')
        call_pack('replace',temp,folder)
        if output.exists():raise ValueError('A file appeared at the destination during the build.')
        temp.rename(output)


class PackPage:
    def __init__(self,app,parent):
        self.app = app
        self.pack = tk.StringVar()
        self.folder = tk.StringVar()
        self.dest = tk.StringVar()
        self.output = tk.StringVar()
        card = ui.panel(parent,'Source archive')
        self.field(card,'Content.ggpk file',self.pack,'open')
        card = ui.panel(parent,'Extract Bundles2')
        self.field(card,'Parent folder for the new Bundles2 folder',self.dest,'dir')
        ttk.Button(card,text='Extract Bundles2',command=lambda:app.guard(lambda:self.run(True))).pack(anchor='w',pady=(5,0))
        card = ui.panel(parent,'Build a copy')
        self.field(card,'Bundles2 folder with the applied profile',self.folder,'dir')
        self.field(card,'New GGPK file',self.output,'save')
        ttk.Button(card,text='Build copy',command=lambda:app.guard(lambda:self.run(False))).pack(anchor='w',pady=(5,0))

    def field(self,card,label,var,mode):
        ttk.Label(card,text=label,style='CardMuted.TLabel').pack(anchor='w')
        row = ttk.Frame(card,style='Card.TFrame')
        row.pack(fill='x',pady=(2,5))
        ttk.Entry(row,textvariable=var).pack(side='left',fill='x',expand=True,padx=(0,6))
        def pick():
            if mode=='dir':
                result=filedialog.askdirectory(parent=self.app.root)
            elif mode=='open':
                result=filedialog.askopenfilename(parent=self.app.root,filetypes=[('GGPK','*.ggpk')])
            else:
                result=filedialog.asksaveasfilename(parent=self.app.root,defaultextension='.ggpk',initialfile='Content-view.ggpk')
            if result:
                var.set(result)
        ttk.Button(row,text='Browse…',command=pick).pack(side='left')

    def run(self,extract):
        pack, dest, folder, output = (v.get().strip() for v in (self.pack,self.dest,self.folder,self.output))
        if not pack or not Path(pack).is_file():
            raise ValueError('Choose the source Content.ggpk file.')
        if extract:
            if not dest:
                raise ValueError('Choose a parent folder for extraction.')
            output = Path(dest)/'Bundles2'
            action = lambda report:export(pack,output)
        else:
            if not folder or not output:
                raise ValueError('Choose a Bundles2 folder and a new GGPK filename.')
            action = lambda report:write_copy(pack,folder,output)
        self.app.job('Processing archive…',action,lambda _:self.app.notice('Done: '+str(output)))
