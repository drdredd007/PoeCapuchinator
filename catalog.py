"""Read the Steam Bundles2 file and directory tables without loading the game."""
from pathlib import Path
import struct
import reader

U32 = struct.Struct('<I')
FILE = struct.Struct('<QIII')
DIRECTORY = struct.Struct('<QIII')


class FileTable:
    def __init__(self, path):
        self.raw = reader.Bundle(path).read()
        raw = self.raw
        self.bundles = []
        count = U32.unpack_from(raw)[0]
        if not 0 < count <= 1000000:
            raise ValueError('Invalid bundle count.')
        pos = 4
        for _ in range(count):
            length = U32.unpack_from(raw, pos)[0]
            pos += 4
            if not 0 < length < 4096 or pos + length + 4 > len(raw):
                raise ValueError('Corrupt bundle table.')
            name = reader.safe_relative(raw[pos:pos + length].decode() + '.bundle.bin')
            pos += length
            self.bundles.append((name, U32.unpack_from(raw, pos)[0], pos))
            pos += 4
        self.count = U32.unpack_from(raw, pos)[0]
        self.start = pos + 4
        self.end = self.start + self.count * FILE.size
        if not 0 < self.count <= 20000000 or self.end > len(raw):
            raise ValueError('Corrupt file table.')

    def records(self, paths, optional=()):
        wanted = {self.hash(p): p for p in paths}
        if len(wanted) != len(paths):
            raise ValueError('Two requested resource names have the same hash.')
        found = {}
        for i, (h, bundle, offset, size) in enumerate(FILE.iter_unpack(memoryview(self.raw)[self.start:self.end])):
            if h in wanted:
                p = wanted[h]
                if p in found or bundle >= len(self.bundles) or offset + size > self.bundles[bundle][1]:
                    raise ValueError('Invalid resource record: ' + p)
                found[p] = (self.start + i*FILE.size, bundle, offset, size)
        missing = set(paths).difference(found, optional)
        if missing:
            raise ValueError('Resource missing from index: ' + ', '.join(sorted(missing)[:5]))
        return found

    def read(self, record, base, live, cache=None, limit=None):
        _, bundle, offset, size = record
        name, expected, _ = self.bundles[bundle]
        if cache is None:
            cache = {}
        if name not in cache:
            path = Path(base) / name
            if not path.is_file():
                path = Path(live) / name
            obj = reader.Bundle(path)
            if obj.h[0] != expected:
                raise ValueError('Bundle version differs from the index: ' + name)
            cache[name] = obj
        return cache[name].read(offset, size if limit is None else min(size,limit))

class Catalog(FileTable):
    def __init__(self,path):
        super().__init__(path)
        raw=self.raw
        if self.end+24>len(raw):
            raise ValueError('Missing directory table.')
        self.directories = U32.unpack_from(raw, self.end)[0]
        self.dirpos = self.end + 4
        self.nested = self.dirpos + self.directories * DIRECTORY.size
        if not self.directories or self.nested > len(raw):
            raise ValueError('Corrupt directory table.')
        self.root_hash = DIRECTORY.unpack_from(raw, self.dirpos)[0]
        seed = self.root_hash ^ (self.root_hash >> 47)
        seed = (seed * 0x5F7A0EA7E59B19BD) & ((1 << 64)-1)
        self.seed = seed ^ (seed >> 47)

    def hash(self, path):
        if self.root_hash != 0x07e47507b4a92e53:
            return reader.murmur(path, self.seed)
        value = 0xcbf29ce484222325
        for byte in (path.lower() + '++').encode():
            value = ((value ^ byte) * 0x100000001b3) & ((1 << 64)-1)
        return value

    def paths(self):
        names = reader.Bundle(self.raw[self.nested:]).read()
        for i in range(self.directories):
            _, pos, size, _ = DIRECTORY.unpack_from(self.raw, self.dirpos + i * DIRECTORY.size)
            end = pos + size
            if end > len(names):
                raise ValueError('Directory extends beyond the bundle.')
            prefixes = []
            building = False
            while pos < end:
                if pos + 4 > end:
                    raise ValueError('Invalid prefix ID.')
                n = U32.unpack_from(names, pos)[0]
                pos += 4
                if n == 0:
                    building = not building
                    if building:
                        prefixes.clear()
                    continue
                stop = names.find(b'\0', pos, end)
                if stop < 0:
                    raise ValueError('Invalid resource name.')
                prefix = prefixes[n - 1] if n <= len(prefixes) else b''
                name = prefix + names[pos:stop]
                pos = stop + 1
                if building:
                    prefixes.append(name)
                else:
                    yield name.decode('utf-8')

class TextureIndex(FileTable):
    def __init__(self,path,quality,hash_path):
        super().__init__(path)
        self.filename=path.name
        self.hash=hash_path
        if self.end!=len(self.raw):
            raise ValueError('Unsupported texture index: '+path.name)
        prefix=quality.lower()+'q/streaming/'
        self.donors=[i for i,(name,_,_) in enumerate(self.bundles)
                     if name.lower().startswith(prefix) and '/minimap' in name.lower()][:3]
        if not self.donors:
            raise ValueError('No minimap bundles in '+path.name)


def installed_texture_indexes(live):
    root = Path(live)
    for quality in ('High', 'Low'):
        filename = '_.index.' + quality.lower() + '.bin'
        if (root / filename).is_file() and (root / (quality + 'Q')).is_dir():
            yield quality, filename


def texture_indexes(base,live,hash_path=None):
    if base is None or live is None:
        return []
    tables=[]
    for quality,filename in installed_texture_indexes(live):
        path=Path(base)/filename
        if not path.is_file():
            path=Path(live)/filename
        tables.append(TextureIndex(path,quality,hash_path))
    return tables
