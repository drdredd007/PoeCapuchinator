"""Read only: discover PoE bundle resources from the current index."""
import ctypes as C
import hashlib
import io
import os
from pathlib import Path, PurePosixPath
import struct

TARGETS = {
 'camera': 'metadata/characters/character.ot',
 'visibility': 'shaders/minimap_visibility_pixel.hlsl',
 'blending': 'shaders/minimap_blending_pixel.hlsl',
}
MAX_RAW = 1024 * 1024 * 1024
POE2_ICON_TABLE = 'data/balance/minimapicons.datc64'
_decoder = None


def digest(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1024 * 1024), b''): h.update(b)
    return h.hexdigest()


def decoder():
    global _decoder
    if _decoder is None:
        if struct.calcsize('P') != 8:
            raise ValueError('64-bit Python 3 is required.')
        p = Path(__file__).resolve().parent / 'native' / ('ooz.dll' if os.name == 'nt' else 'libooz.so')
        try: lib = C.CDLL(str(p))
        except OSError as e: raise ValueError('Could not load the decompressor. Extract the entire archive and use 64-bit Python.\n' + str(e)) from e
        d = lib.Ooz_Decompress
        d.argtypes = [C.c_void_p, C.c_int, C.c_void_p, C.c_size_t, C.c_int, C.c_int, C.c_int,
                      C.c_void_p, C.c_size_t, C.c_void_p, C.c_void_p, C.c_void_p, C.c_size_t, C.c_int]
        d.restype = C.c_int
        _decoder = (lib, d)
    return _decoder[1]


def safe_relative(name):
    p = PurePosixPath(name)
    if p.is_absolute() or not p.parts or '..' in p.parts or '\\' in name or ':' in name:
        raise ValueError('Invalid path in the game index.')
    return str(p)


class Bundle:
    def __init__(self, path):
        self.data = path if isinstance(path, bytes) else None
        self.path = Path(path) if self.data is None else '<resource directory>'
        with self.open() as f:
            header = f.read(60)
            if len(header) != 60: raise ValueError('Incomplete header: ' + str(self.path))
            self.h = list(struct.unpack('<15I', header))
            h = self.h
            if not (0 < h[0] <= MAX_RAW and 0 < h[9] <= 65536 and h[10] == 262144 and
                    h[2] == 48 + 4*h[9] and h[6] == h[8] == 0 and h[0] == h[5] and h[1] == h[7] and
                    h[9] == (h[0] + h[10] - 1)//h[10]):
                raise ValueError('New or unsupported bundle layout: ' + str(self.path))
            table = f.read(4*h[9])
            if len(table) != 4*h[9]: raise ValueError('Incomplete block table.')
            self.sizes = struct.unpack('<'+'I'*h[9], table)
            if any(s < 2 or s > 2*h[10] for s in self.sizes): raise ValueError('Invalid block sizes.')
            pos = 60+4*h[9]; self.offsets=[]
            for s in self.sizes: self.offsets.append(pos); pos += s
            length = len(self.data) if self.data is not None else self.path.stat().st_size
            if pos != length or sum(self.sizes) != h[1]:
                raise ValueError('Bundle size differs from the header: ' + str(self.path))

    def open(self):
        return io.BytesIO(self.data) if self.data is not None else self.path.open('rb')

    def chunk(self, i):
        if not 0 <= i < self.h[9]: raise ValueError('Invalid block number.')
        with self.open() as f:
            f.seek(self.offsets[i]); b=f.read(self.sizes[i])
        n=min(self.h[10], self.h[0]-i*self.h[10])
        if len(b) != self.sizes[i]: raise ValueError('The file changed during reading.')
        if b[:2] == b'\xcc\x0a' and len(b)==n+2: return b[2:]
        src=C.create_string_buffer(b+b'\0'*64); dst=C.create_string_buffer(n+64)
        result=decoder()(src,len(b),dst,n,0,0,0,None,0,None,None,None,0,0)
        if result != n: raise ValueError('Could not decompress block: ' + str(self.path))
        return dst.raw[:n]

    def read(self, offset=0, size=None):
        if size is None: size=self.h[0]-offset
        if offset < 0 or size < 0 or offset+size > self.h[0]: raise ValueError('Resource extends beyond the bundle.')
        if size == 0: return b''
        start=offset//self.h[10]; end=(offset+size-1)//self.h[10]
        b=b''.join(self.chunk(i) for i in range(start,end+1))
        begin=offset-start*self.h[10]
        return b[begin:begin+size]


def murmur(path, seed):
    b=path.lower().encode('utf-8'); mask=(1<<64)-1; m=0xc6a4a7935bd1e995
    h=seed^(len(b)*m&mask)
    for i in range(0,len(b)//8*8,8):
        k=int.from_bytes(b[i:i+8],'little'); k=k*m&mask; k^=k>>47; k=k*m&mask
        h^=k; h=h*m&mask
    tail=b[len(b)//8*8:]
    if tail: h^=int.from_bytes(tail,'little'); h=h*m&mask
    h^=h>>47; h=h*m&mask; h^=h>>47
    return h


def locate(raw, *, require_poe2=True):
    """Find three records without building a dictionary of millions of entries."""
    if len(raw)<8: raise ValueError('Index is too short.')
    count=struct.unpack_from('<I',raw)[0]; pos=4; bundles=[]
    if count>1000000: raise ValueError('Invalid number of bundles.')
    for i in range(count):
        if pos+4>len(raw): raise ValueError('Incomplete index.')
        n=struct.unpack_from('<I',raw,pos)[0];pos+=4
        if not 0<n<4096 or pos+n+4>len(raw): raise ValueError('Invalid bundle name.')
        name=safe_relative(raw[pos:pos+n].decode('utf-8')+'.bundle.bin');pos+=n
        size=struct.unpack_from('<I',raw,pos)[0]
        bundles.append((name,size,pos));pos+=4
    fc=struct.unpack_from('<I',raw,pos)[0];pos+=4;start=pos;end=start+fc*20
    if not 0<fc<20000000 or end+28>len(raw): raise ValueError('Invalid resource table.')
    dirs=struct.unpack_from('<I',raw,end)[0]
    if not dirs or end+4+dirs*20>len(raw): raise ValueError('Invalid path table.')
    root_hash=struct.unpack_from('<Q',raw,end+4)[0]
    if root_hash==0x07e47507b4a92e53:
        def hashname(s):
            h=0xcbf29ce484222325
            for v in (s.lower()+'++').encode(): h=((h^v)*0x100000001b3)&((1<<64)-1)
            return h
    else:
        seed=root_hash^(root_hash>>47); seed=seed*0x5F7A0EA7E59B19BD&((1<<64)-1);seed^=seed>>47
        def hashname(s): return murmur(s,seed)
    wanted={hashname(p):k for k,p in TARGETS.items()};found={}
    poe2_table=hashname(POE2_ICON_TABLE)
    identified=False
    for i in range(fc):
        p=start+i*20;h=struct.unpack_from('<Q',raw,p)[0]
        if h==poe2_table:identified=True
        if h not in wanted:continue
        key=wanted[h]
        if key in found: raise ValueError('Duplicate resource ID.')
        bi,off,size=struct.unpack_from('<III',raw,p+8)
        if bi>=len(bundles): raise ValueError('Invalid bundle ID.')
        name,bs,field=bundles[bi]
        if size>16*1024**2 or off+size>bs: raise ValueError('Invalid resource bounds.')
        found[key]={'path':TARGETS[key],'bundle':name,'original_offset':off,'original_size':size,
                    'bundle_size_field':field,'record_field':p,'uncompressed_size':bs,
                    'tail':key+'-tail.bin','template':key+'-original.bin'}
    if require_poe2 and not identified:
        raise ValueError('Path of Exile 2 icon table missing. Check the game and Bundles2 version.')
    if len(found)!=len(TARGETS):
        raise ValueError('Resources missing: '+', '.join(TARGETS[k] for k in TARGETS.keys()-found.keys())+
                         '. The game layout may have changed.')
    return found


def prepare(root, log=lambda s:None, *, require_poe2=True):
    root=Path(root); log('Reading current index…')
    ip=root/'_.index.bin'; before=digest(ip);ib=Bundle(ip);raw=ib.read();found=locate(raw,require_poe2=require_poe2)
    m={'format':2,'resources':found,'files':{'_.index.bin':{'sha256':before,'size':ip.stat().st_size}},'index_chunks':{}}
    a={};chunks=set();cache={}
    for key,r in found.items():
        log('Reading: '+r['path'])
        rel=r['bundle']; p=(root/rel).resolve()
        if not p.is_relative_to(root.resolve()):raise ValueError('Resource path points outside the folder.')
        if rel not in cache:
            sha=digest(p);bundle=Bundle(p);cache[rel]=bundle
            m['files'][rel]={'sha256':sha,'size':p.stat().st_size}
        bundle=cache[rel]
        if bundle.h[0]!=r['uncompressed_size']:raise ValueError('Index and bundle versions differ: '+rel)
        a[r['template']]=bundle.read(r['original_offset'],r['original_size'])
        a[r['tail']]=bundle.chunk(bundle.h[9]-1)
        for off,n in [(r['bundle_size_field'],4),(r['record_field']+12,8)]:
            chunks.update(range(off//ib.h[10],(off+n-1)//ib.h[10]+1))
    for i in chunks:
        name=f'index-{i}.bin';m['index_chunks'][str(i)]=name;a[name]=raw[i*ib.h[10]:(i+1)*ib.h[10]]
    for rel,info in m['files'].items():
        if digest(root/rel)!=info['sha256']:raise ValueError('The game updated during reading. Try again after the update finishes.')
    return m,a
