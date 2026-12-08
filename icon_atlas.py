"""Replace selected 64px cells of the game's BC7 atlas. Untouched blocks stay byte-for-byte identical."""
import base64
from io import BytesIO
import struct
import tkinter as tk
from tkinter import ttk,filedialog,messagebox

PATH='art/2dart/minimap/player.dds'
SIDE=64
WEIGHTS=(0,4,9,13,17,21,26,30,34,38,43,47,51,55,60,64)


def layout(data):
    if len(data)<148 or data[:4]!=b'DDS ' or data[84:88]!=b'DX10':raise ValueError('Expected a DX10 DDS file.')
    height,width=struct.unpack_from('<II',data,12);mips=struct.unpack_from('<I',data,28)[0]
    fmt,dimension,flags,layers,_=struct.unpack_from('<5I',data,128)
    if fmt not in (98,99) or dimension!=3 or layers!=1 or flags or width%64 or height%64 or not 1<=mips<=16:
        raise ValueError('The atlas format or grid has changed.')
    blocks=[];p=148;w=width;h=height
    for _ in range(mips):
        cols=(w+3)//4;rows=(h+3)//4;blocks.append((p,cols));p+=cols*rows*16
        w=max(1,w//2);h=max(1,h//2)
    if p!=len(data):raise ValueError('DDS mip sizes do not match.')
    return width,height,blocks


def block(pixels):
    # BC7 mode 6: one RGBA line per 4x4 block, with a shared low bit per endpoint.
    lo=min(pixels,key=lambda v:sum(v))
    hi=max(pixels,key=lambda v:sum((a-b)**2 for a,b in zip(v,lo)))
    lo=max(pixels,key=lambda v:sum((a-b)**2 for a,b in zip(v,hi)))
    def quantize(point):
        pbit=int(sum(v&1 for v in point)>=2)
        return tuple(v//2*2+pbit for v in point),pbit
    a,ap=quantize(lo);b,bp=quantize(hi)
    vector=[y-x for x,y in zip(a,b)];norm=sum(v*v for v in vector)
    indices=[]
    for px in pixels:
        weight=64*sum((v-x)*step for v,x,step in zip(px,a,vector))/norm if norm else 0
        indices.append(min(range(16),key=lambda j:abs(weight-WEIGHTS[j])))
    if indices[0]>=8:
        a,b=b,a;ap,bp=bp,ap;indices=[15-i for i in indices]
    bits=64;pos=7
    for c in range(4):
        for endpoint in (a,b):bits|=(endpoint[c]>>1)<<pos;pos+=7
    bits|=ap<<pos | bp<<(pos+1);pos+=2
    for i,idx in enumerate(indices):bits|=idx<<pos;pos+=3 if i==0 else 4
    return bits.to_bytes(16,'little')


def replace(data,icons):
    if not icons:return data
    from PIL import Image
    w,h,levels=layout(data);out=bytearray(data)
    for cell,rgba in icons.items():
        ix,iy=map(int,cell.split(','))
        if not (0<=ix<w//SIDE and 0<=iy<h//SIDE):raise ValueError('Cell outside the atlas: '+cell)
        im=Image.frombytes('RGBA',(SIDE,SIDE),base64.b64decode(rgba,validate=True))
        for mip,(offset,columns) in enumerate(levels):
            size=SIDE>>mip
            if size<4:break
            pixels=list(im.resize((size,size),Image.Resampling.LANCZOS).getdata())
            for y in range(0,size,4):
                for x in range(0,size,4):
                    tile=[pixels[(y+j)*size+x+i] for j in range(4) for i in range(4)]
                    pos=offset+16*((iy*size//4+y//4)*columns+ix*size//4+x//4)
                    out[pos:pos+16]=block(tile)
    return bytes(out)


def edit(parent,original,icons,on_change):
    try:from PIL import Image,ImageTk
    except ImportError as exc:raise ValueError('The PNG editor requires Pillow (py -m pip install Pillow).') from exc
    w,h,_=layout(original)
    win=ttk.Frame(parent);win.pack(fill='x')
    status=tk.StringVar(value='Select an atlas cell and load a PNG.')
    foot=ttk.Frame(win);foot.pack(fill='x',pady=(0,6))
    outer=ttk.Frame(win);outer.pack(fill='both',expand=True)
    outer.columnconfigure(0,weight=1)
    view=tk.Canvas(outer,background='#272d35',height=360,width=1,highlightthickness=0);scroll=ttk.Scrollbar(outer,orient='vertical',command=view.yview)
    hscroll=ttk.Scrollbar(outer,orient='horizontal',command=view.xview)
    view.configure(yscrollcommand=scroll.set,xscrollcommand=hscroll.set)
    view.grid(row=0,column=0,sticky='nsew');scroll.grid(row=0,column=1,sticky='ns');hscroll.grid(row=1,column=0,sticky='ew')
    thumb=32;atlas=Image.open(BytesIO(original)).convert('RGBA').resize((w//2,h//2),Image.Resampling.LANCZOS)
    for coord,rgba in icons.items():
        x,y=map(int,coord.split(','));im=Image.frombytes('RGBA',(64,64),base64.b64decode(rgba))
        atlas.paste(im.resize((32,32)),(x*thumb,y*thumb))
    preview=ImageTk.PhotoImage(atlas,master=win);view.image=preview;view.create_image(0,0,image=preview,anchor='nw')
    view.configure(scrollregion=(0,0,w//2,h//2));current=[];overlay={}
    def select(e):
        x=int(view.canvasx(e.x))//thumb;y=int(view.canvasy(e.y))//thumb
        if not 0<=x<w//64 or not 0<=y<h//64:return
        current[:]=[x,y];view.delete('selection');view.create_rectangle(x*thumb,y*thumb,(x+1)*thumb,(y+1)*thumb,outline='#fff',tags='selection')
        status.set(f'Cell {x}, {y}')
    view.bind('<Button-1>',select);view.bind('<MouseWheel>',lambda e:view.yview_scroll(-int(e.delta/120),'units'))
    def update(clear):
        if not current:return
        x,y=current;key=f'{x},{y}'
        if clear:
            icons.pop(key,None);img=Image.open(BytesIO(original)).crop((x*64,y*64,(x+1)*64,(y+1)*64)).convert('RGBA')
        else:
            path=filedialog.askopenfilename(parent=win,filetypes=[('Images','*.png')])
            if not path:return
            try:
                with Image.open(path) as src:
                    if src.format!='PNG' or src.width*src.height>16777216:raise ValueError('Choose a PNG of up to 16 megapixels.')
                    img=src.convert('RGBA').resize((64,64),Image.Resampling.LANCZOS)
            except (ValueError,OSError) as exc:messagebox.showerror('Icon',str(exc),parent=win);return
            icons[key]=base64.b64encode(img.tobytes()).decode('ascii')
        tile=ImageTk.PhotoImage(img.resize((thumb,thumb),Image.Resampling.LANCZOS),master=win);overlay[key]=tile
        view.delete('cell'+key)
        view.create_rectangle(x*thumb,y*thumb,(x+1)*thumb,(y+1)*thumb,fill='#272d35',outline='',tags='cell'+key)
        view.create_image(x*thumb,y*thumb,anchor='nw',image=tile,tags='cell'+key)
        view.tag_raise('selection');on_change()
    ttk.Button(foot,text='Load PNG…',command=lambda:update(False)).pack(side='left')
    ttk.Button(foot,text='Restore icon',command=lambda:update(True)).pack(side='left')
    ttk.Label(foot,textvariable=status).pack(side='right')
    return win
