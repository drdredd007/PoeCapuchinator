"""Append resources to a staged bundle while reusing unmodified compressed blocks."""
import shutil
import struct
import tempfile

import reader


class BundleAppend:
    def __init__(self, path):
        self.path = path
        self.bundle = reader.Bundle(path)
        self.block_size = self.bundle.h[10]
        self.length = self.bundle.h[0]
        self.tail = bytearray(self.bundle.chunk(self.bundle.h[9]-1))
        self.sizes = []
        self.spool = None

    def __enter__(self):
        self.spool = tempfile.TemporaryFile(dir=self.path.parent)
        return self

    def __exit__(self, *exc):
        self.spool.close()

    def _block(self, data, compressed=False):
        if not compressed:
            self.spool.write(b'\xcc\x0a')
        self.spool.write(data)
        self.sizes.append(len(data) + (0 if compressed else 2))

    def add(self, data, original=None, source=None, offset=0):
        # Matching alignment lets unchanged full blocks retain their shipped encoding.
        pad = (offset-self.length) % self.block_size if source is not None else 0
        if self.length + pad + len(data) > reader.MAX_RAW:
            raise ValueError('The resulting bundle exceeds the size limit.')
        if pad:
            self.add(bytes(pad))
        start = self.length
        self.length += len(data)
        view = memoryview(data)
        pos = 0
        if self.tail:
            count = min(len(view), self.block_size-len(self.tail))
            self.tail.extend(view[:count])
            pos += count
            if len(self.tail)==self.block_size:
                self._block(self.tail)
                self.tail.clear()
        original = memoryview(original) if original is not None else None
        stream = source.open() if source is not None else None
        try:
            while pos+self.block_size <= len(view):
                block = view[pos:pos+self.block_size]
                if stream is not None and block == original[pos:pos+self.block_size]:
                    i = (offset+pos)//self.block_size
                    stream.seek(source.offsets[i])
                    packed = stream.read(source.sizes[i])
                    if len(packed)!=source.sizes[i]:
                        raise ValueError('Source bundle changed during the read.')
                    self._block(packed, compressed=True)
                else:
                    self._block(block)
                pos += self.block_size
            self.tail.extend(view[pos:])
        finally:
            if stream is not None:
                stream.close()
        return start

    def finish(self):
        if self.length == self.bundle.h[0]:
            return
        if self.tail:
            self._block(self.tail)
        sizes = list(self.bundle.sizes[:-1]) + self.sizes
        h = self.bundle.h.copy()
        h[0] = h[5] = self.length
        h[1] = h[7] = sum(sizes)
        h[9] = len(sizes)
        h[2] = 48+4*len(sizes)
        new = self.path.with_suffix('.append-tmp')
        try:
            with new.open('xb') as out, self.bundle.open() as old:
                out.write(struct.pack('<15I',*h))
                out.write(struct.pack(f'<{len(sizes)}I',*sizes))
                old.seek(self.bundle.offsets[0])
                for length in self.bundle.sizes[:-1]:
                    block = old.read(length)
                    if len(block)!=length:
                        raise ValueError('Staged bundle changed during the write.')
                    out.write(block)
                self.spool.seek(0)
                shutil.copyfileobj(self.spool,out,1024*1024)
            new.replace(self.path)
        finally:
            new.unlink(missing_ok=True)
