"""Mute selected native Vorbis samples, preserving FEV events, sizes, seek tables and sample durations."""
import ctypes as C
import hashlib
import json
import os
from pathlib import Path
import struct
import tempfile
import tkinter as tk
from tkinter import ttk
import ui
import engine


class Bank:
    def __init__(self,data):
        if data[:4]!=b'RIFF' or data[8:12]!=b'FEV ' or struct.unpack_from('<I',data,4)[0]!=len(data)-8:
            raise ValueError('Expected a RIFF/FEV sound bank.')
        pos=12;self.entries=[];self.sections=[]
        while pos+8<=len(data):
            tag,size=struct.unpack_from('<4sI',data,pos);start=pos+8;end=start+size
            if end>len(data):raise ValueError('Invalid sound bank section length.')
            if tag==b'SND ':
                off=data.find(b'FSB5',start,min(end,start+64))
                if off<0:raise ValueError('The SND section contains no readable FSB5 stream.')
                self.add(data,off,end)
            pos=end+(size&1)
        if not self.entries:raise ValueError('The bank contains no individual Vorbis samples.')
    def add(self,data,off,end):
        ver,n,headers,names,length,codec=struct.unpack_from('<6I',data,off+4)
        base=off+60;namepos=base+headers;payload=namepos+names;limit=payload+length
        if ver!=1 or codec!=15 or not 0<n<=100000 or n*8>headers or limit>end or (names and n*4>names):
            raise ValueError('Expected FSB5 v1 Vorbis with a valid sample table.')
        block=len(self.sections);self.sections.append((off,limit));rows=[];pos=base
        for i in range(n):
            if pos+8>namepos:raise ValueError('Incomplete sample record.')
            bits=struct.unpack_from('<Q',data,pos)[0];pos+=8
            start=payload+((bits>>7)&0x7ffffff)*32
            more=bits&1
            while more:
                if pos+4>namepos:raise ValueError('Incomplete sample description.')
                meta=struct.unpack_from('<I',data,pos)[0];pos+=4+((meta>>1)&0xffffff)
                if pos>namepos:raise ValueError('Sample description extends beyond the FSB5 data.')
                more=meta&1
            name=f'#{i}'
            if names:
                label=namepos+struct.unpack_from('<I',data,namepos+i*4)[0]
                stop=data.find(b'\0',label,payload)
                if not namepos<=label<=stop<payload: raise ValueError('Invalid sample name.')
                name=data[label:stop].decode('utf-8',errors='replace') or name
            if start>=limit or (rows and rows[-1][2]>=start):raise ValueError('Unsupported FSB5 layout.')
            rows.append((i,name,start))
        for j,(i,name,start) in enumerate(rows):
            self.entries.append((block,i,name,start,rows[j+1][2] if j+1<n else limit))
    def muted(self,data,indices):
        altered=bytearray(data)
        for k in indices:
            _,_,_,pos,end=self.entries[k];packets=0
            while pos+2<=end:
                size=struct.unpack_from('<H',data,pos)[0];pos+=2
                if size==0:break
                if pos+size>end or data[pos]&1:raise ValueError('Unsupported Vorbis packet.')
                first=data[pos]
                altered[pos:pos+size]=bytes(size)
                altered[pos]=first & (15 if first&2 else 3)
                pos+=size;packets+=1
            if not packets:raise ValueError('The sample contains no audio packets.')
        return altered


class Decoder:
    def __init__(self,dll):
        self.lib=C.WinDLL(str(dll));self.system=C.c_void_p()
        try:
            self.call('System_Create',C.byref(self.system),0x20311)
            self.call('System_SetOutput',self.system,2) # FMOD_OUTPUTTYPE_NOSOUND
            self.call('System_Init',self.system,8,0,None)
        except BaseException:
            self.close()
            raise
    def call(self,name,*args):
        fn=getattr(self.lib,'FMOD_'+name)
        code=fn(*args)
        if code:raise ValueError(f'FMOD {name}: {code}')
    def close(self):
        if self.system:self.call('System_Release',self.system);self.system=C.c_void_p()
    def verify(self,path,samples):
        snd=C.c_void_p();self.call('System_CreateSound',self.system,os.fsencode(path),0x2000,None,C.byref(snd))
        try:
            for i in samples:
                sub=C.c_void_p();self.call('Sound_GetSubSound',snd,i,C.byref(sub))
                self.call('Sound_SeekData',sub,0)
                length=C.c_uint();self.call('Sound_GetLength',sub,C.byref(length),4) # PCMBYTES
                typ,fmt,channels,bits=(C.c_int() for _ in range(4))
                self.call('Sound_GetFormat',sub,C.byref(typ),C.byref(fmt),C.byref(channels),C.byref(bits))
                if fmt.value!=5 or bits.value!=32 or not length.value:raise ValueError('Unsupported decoded Vorbis format.')
                remaining=length.value;buffer=C.create_string_buffer(65536)
                while remaining:
                    request=min(remaining,len(buffer));got=C.c_uint()
                    self.call('Sound_ReadData',sub,buffer,request,C.byref(got))
                    if got.value!=request or any(memoryview(buffer.raw[:request]).cast('f')):
                        raise ValueError('The decoder found audible data in the muted sample.')
                    remaining-=request
        finally:self.call('Sound_Release',snd)


def write_atomic(path,data):
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as t:
        temp=Path(t.name);t.write(data);t.flush();os.fsync(t.fileno())
    try:os.replace(temp,path)
    finally:temp.unlink(missing_ok=True)


def process(game,name,indices=None,restore=False):
    import msvcrt
    if Path(name).name!=name or not name.lower().endswith('.bank'):raise ValueError('Invalid bank name.')
    engine.game_closed()
    path=Path(game)/'FMOD'/'Desktop'/name
    store=path.parent/'.poe2-view-audio';store.mkdir(exist_ok=True)
    with (store/'lock').open('a+b') as lock:
        if not lock.tell():lock.write(b'0');lock.flush()
        lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        meta=store/(name+'.json');backup=store/(name+'.original')
        state=json.loads(meta.read_text(encoding='utf-8')) if meta.is_file() else {}
        live=path.read_bytes();livehash=hashlib.sha256(live).hexdigest()
        if state and livehash not in {state.get('original'),state.get('active'),state.get('pending')}:
            raise ValueError('The game update changed this bank. Check the version before restoring it.')
        if state:
            source=backup.read_bytes()
            if hashlib.sha256(source).hexdigest()!=state['original']:raise ValueError('The bank backup is corrupt.')
        else:
            if restore:return
            source=live
        if restore:output=source
        else:
            bank=Bank(source);ids=sorted(set(indices or []))
            if not ids or ids[0]<0 or ids[-1]>=len(bank.entries):raise ValueError('Select samples first.')
            output=bank.muted(source,ids);decoder=Decoder(Path(game)/'fmod.dll')
            try:
                with tempfile.TemporaryDirectory(dir=store) as td:
                    for section,(start,end) in enumerate(bank.sections):
                        samples=[bank.entries[i][1] for i in ids if bank.entries[i][0]==section]
                        if samples:
                            fsb=Path(td)/'verify.fsb';fsb.write_bytes(memoryview(output)[start:end]);decoder.verify(fsb,samples)
            finally:decoder.close()
        if output==live:
            if restore and state:meta.unlink();backup.unlink()
            return
        if not state:
            write_atomic(backup,source);state={'original':livehash,'active':livehash}
        after=hashlib.sha256(output).hexdigest();state['pending']=after;engine.atomic_json(meta,state)
        engine.game_closed()
        if engine.digest(path)!=livehash:raise ValueError('The bank changed during preparation.')
        write_atomic(path,output)
        if engine.digest(path)!=after:raise ValueError('The written bank failed SHA-256 verification.')
        state['active']=after;state.pop('pending',None);engine.atomic_json(meta,state)
        if restore:
            meta.unlink();backup.unlink()


class AudioPage:
    def __init__(self, app, parent):
        self.app = app
        self.names = []
        self.game = None
        self.bank = None
        self.query = tk.StringVar()
        card = ui.panel(parent, 'Sound bank')
        ttk.Label(card,text='Search by name',style='CardMuted.TLabel').pack(anchor='w')
        ttk.Entry(card,textvariable=self.query).pack(fill='x',pady=(2,6))
        self.selector = ttk.Combobox(card,state='readonly')
        self.selector.pack(fill='x')
        self.selector.bind('<<ComboboxSelected>>',lambda _:self.app.guard(self.load))
        self.query.trace_add('write',lambda *_:self.app.guard(self.filter))
        card = ui.panel(parent, 'Samples')
        self.info = tk.StringVar(value='Select a bank.')
        ttk.Label(card,textvariable=self.info,style='CardMuted.TLabel',wraplength=430).pack(anchor='w')
        self.samples = ui.list_box(card,10,selectmode='extended')
        actions = ttk.Frame(card,style='Card.TFrame')
        actions.pack(fill='x')
        ttk.Button(actions,text='Select all',command=lambda:self.samples.selection_set(0,'end')).pack(side='left',padx=(0,5))
        ttk.Button(actions,text='Mute',command=lambda:self.app.guard(lambda:self.run(False))).pack(side='left',padx=(0,5))
        ttk.Button(actions,text='Restore bank',command=lambda:self.app.guard(lambda:self.run(True))).pack(side='left')

    def visit(self):
        path = self.app.folder.get().strip()
        game = engine.normalize_root(path).parent if path else None
        if game != self.game or not self.names:
            self.game = game
            self.names = sorted(p.name for p in (game/'FMOD'/'Desktop').glob('*.bank')) if game else []
            self.filter()

    def filter(self):
        rows = [n for n in self.names if self.query.get().casefold() in n.casefold()]
        self.selector['values'] = rows
        self.selector.set(self.bank if self.bank and self.bank in rows else '')
        if not self.selector.get():
            self.bank = None
            self.samples.delete(0,'end')
            self.info.set('Select a bank from the list.' if rows else 'No banks found. Check the game folder and search text.')

    def load(self):
        name = self.selector.get()
        self.samples.delete(0,'end')
        self.bank = None
        if not name or not self.game:
            return
        path = self.game/'FMOD'/'Desktop'/name
        def display(names):
            if names:
                self.samples.insert('end',*names)
            self.bank = name
            self.info.set(f'Samples: {len(names)}. Use Ctrl or Shift to select multiple samples.')
            self.app.notice('Sound bank opened.')
        self.app.job('Reading bank…',lambda report:[e[2] for e in Bank(path.read_bytes()).entries],display)

    def run(self,restore):
        name = self.bank
        ids = self.samples.curselection()
        if not name or (not restore and not ids):
            raise ValueError('Select a bank and the samples to process.')
        game = self.game
        self.app.job('Processing bank…',lambda report:process(game,name,ids,restore),
                     lambda _:self.app.notice('Bank restored.' if restore else 'Selected samples muted.'))
