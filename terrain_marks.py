"""Place native minimap glyphs on selected campaign terrain tiles."""
import json
from pathlib import Path
import struct

from icon_atlas import PATH as ICON_TEXTURE

ATLASES = json.loads((Path(__file__).parent/'analysis'/'campaign_landmarks.json').read_text('utf8'))
ICON_NAMES = {'exit':'Entrance', 'waypoint':'Waypoint', 'portal':'Portal',
              'boss':'UniqueMonsterAlive', 'quest':'QuestObject'}
OPACITY = 0.68
SIDE = 24
TILE_SHADER = 'shaders/minimap_pixel.hlsl'
# Two small palettes sampled from the native sprites. Their transport colors
# identify marked pixels in the terrain pass before fog and terrain opacity.
WARM = ((12,5,2),(51,35,17),(100,54,12),(159,74,24),(180,101,41),(207,85,40),
        (213,100,37),(217,114,39),(187,136,76),(232,139,61),(221,177,127),(226,209,164))
COOL = ((2,9,67),(13,38,103),(27,59,121),(52,92,159),(41,130,218),(107,135,183),
        (118,163,217),(77,202,244),(153,198,240),(188,207,238),(203,238,248),(233,246,253))
ENTRY = struct.Struct('<I8H')


def atlas_index(mtp, path):
    if len(mtp) < 20:
        raise ValueError('Truncated MTP header: ' + path)
    version, sheets, sheet, count = struct.unpack_from('<4I', mtp)
    end = 16 + count * ENTRY.size
    if (version, sheets, sheet) != (1, 1, 0) or not 0 < count <= 65536 or end + 4 > len(mtp):
        raise ValueError('Unsupported MTP layout: ' + path)
    names = mtp[end+4:]
    if len(names) != 2 * struct.unpack_from('<I', mtp, end)[0]:
        raise ValueError('Invalid MTP string table: ' + path)
    decoded = {}
    def name_at(index):
        if index in decoded:
            return decoded[index]
        pos = index * 2
        if pos >= len(names) or (pos and names[pos-2:pos] != b'\x00\x00'):
            raise ValueError('Invalid MTP string offset.')
        stop = pos
        while stop + 2 <= len(names) and names[stop:stop+2] != b'\x00\x00':
            stop += 2
        if stop + 2 > len(names):
            raise ValueError('Unterminated MTP name.')
        decoded[index] = names[pos:stop].decode('utf-16le').lower()
        return decoded[index]
    return name_at(0), [(name_at(offset), *row) for offset, *row in ENTRY.iter_unpack(mtp[16:end])]


def rectangles(path, mtp, width, height, targets=None):
    atlas, rows = atlas_index(mtp, path)
    if atlas != path:
        raise ValueError('MTP references a different atlas: ' + path)
    targets = ATLASES[path] if targets is None else targets
    seen = set()
    selected, others = [], []
    for tile, rotation, size, _, top, left, right, bottom, layer in rows:
        rect = (left, top, right, bottom)
        if not (left < right and top < bottom) or layer:
            raise ValueError('Invalid terrain atlas rectangle.')
        if right>width or bottom>height:
            # Some shipped sheets are cropped. Reserve any visible portion.
            if left<width and top<height:
                others.append((left,top,min(right,width),min(bottom,height)))
            continue
        if tile not in targets:
            others.append(rect)
            continue
        if (tile, rotation) in seen or bottom - top != size:
            raise ValueError('Invalid terrain tile variant: ' + tile)
        seen.add((tile, rotation))
        selected.append((rect, targets[tile][0]))
    if seen != {(tile, turn) for tile, (_, mask) in targets.items() for turn in range(4) if mask & (1 << turn)}:
        raise ValueError('Missing terrain tile variants: ' + path)
    for i, ((l, t, r, b), _) in enumerate(selected):
        for ll, tt, rr, bb in others + [rect for rect, _ in selected[i+1:]]:
            if max(l, ll) < min(r, rr) and max(t, tt) < min(b, bb):
                raise ValueError('A landmark shares its atlas region with another tile.')
    return selected


def _sprite_blocks(image, cool):
    palette = COOL if cool else WARM
    pixels = list(image.getdata())
    indices = [min(range(len(palette)), key=lambda i: sum((v-c)**2 for v,c in zip(px,palette[i])))
               if px[3] >= 72 else None for px in pixels]
    blocks = []
    for y in range(0, SIDE, 4):
        for x in range(0, SIDE, 4):
            ids = [indices[(y+j)*SIDE+x+i] for j in range(4) for i in range(4)]
            filled = [v for v in ids if v is not None]
            if not filled:
                continue
            lo, hi = min(filled), max(filled)
            levels = (hi, lo, (2*hi+lo)/3, (hi+2*lo)/3)
            endpoints = [(3+2*v)<<11 | (45<<5 | 31 if cool else 63<<5 | 24) for v in (hi,lo)]
            alpha = sum(1 << (3*i) for i,v in enumerate(ids) if v is None)
            selectors = sum(min(range(4),key=lambda j:abs(levels[j]-v)) << (2*i)
                            for i,v in enumerate(ids) if v is not None)
            data = bytes((255,0))+alpha.to_bytes(6,'little')+struct.pack('<HHI',*endpoints,selectors)
            blocks.append((x//4,y//4,data))
    if not blocks:
        raise ValueError('Native minimap icon is empty.')
    return blocks


def sprites(texture, rows):
    from io import BytesIO
    try:
        from PIL import Image
    except ImportError:
        raise ValueError('Campaign map icons require Pillow (py -m pip install Pillow).') from None
    with Image.open(BytesIO(texture)) as sheet:
        w,h = sheet.size
        if w%64 or h%64 or len(rows) > (w//64)*(h//64):
            raise ValueError('The native minimap icon sheet has changed.')
        result = {}
        for kind,name in ICON_NAMES.items():
            if rows.count(name)!=1:
                raise ValueError('Expected one native minimap icon named '+name)
            row, col = divmod(rows.index(name),w//64)
            cell = sheet.crop((col*64,row*64,col*64+64,row*64+64)).convert('RGBA')
            cell = cell.resize((SIDE,SIDE),Image.Resampling.LANCZOS)
            result[kind] = _sprite_blocks(cell,kind in ('portal','waypoint'))
        return result


def placements(path, mtp, width, height, targets=None, unit=4):
    side=SIDE//unit
    for (l,t,r,b),kinds in rectangles(path,mtp,width,height,targets):
        x1,y1,x2,y2=(l+unit-1)//unit,(t+unit-1)//unit,r//unit,b//unit
        for gap in ((1,0) if unit==8 else (1,)):
            step=side+gap
            columns=min(len(kinds),(x2-x1+gap)//step)
            if columns:
                rows=(len(kinds)+columns-1)//columns
                span=rows*step-gap
                if span<=y2-y1:
                    break
        else:
            raise ValueError('Terrain tile is too small for its landmarks: '+path)
        top=(y1+y2-span)//2
        for i,kind in enumerate(kinds):
            row,col=divmod(i,columns)
            cells=min(columns,len(kinds)-row*columns)
            left=(x1+x2-(cells*step-gap))//2
            yield left+col*step,top+row*step,kind


def dimensions(path, dds, length):
    if len(dds)<148 or dds[:4]!=b'DDS ' or dds[84:88]!=b'DX10':
        raise ValueError('Expected a DX10 terrain atlas.')
    h,w=struct.unpack_from('<2I',dds,12)
    if (struct.unpack_from('<4I',dds,128)!=(78,3,0,1) or struct.unpack_from('<I',dds,28)[0]!=1
            or not w or not h or w%4 or h%4 or length!=148+w*h):
        raise ValueError('Unsupported BC3 terrain atlas layout: '+path)
    return w,h


def draw(path, dds, mtp, icons, targets=None):
    w,h=dimensions(path,dds,len(dds))
    out=bytearray(dds)
    for x0,y0,kind in placements(path,mtp,w,h,targets):
        for x,y,block in icons[kind]:
            pos=148+16*((y0+y)*(w//4)+x0+x)
            out[pos:pos+16]=block
    return bytes(out)


def _solid_block(alpha, rgb565=0):
    return struct.pack('<BB6xHHI',alpha,alpha,rgb565,rgb565,0)


def explorable_layout(path,mtp,w,h,targets):
    marks=list(placements(path,mtp,w,h,targets,unit=8))
    roles=sorted({kind for _,_,kind in marks})
    if (w&(w-1) or h&(h-1) or max(w,h)>32768 or len(roles)>(w//128)*(h//128)):
        raise ValueError('Unsupported landmark sheet dimensions: '+path)
    return marks,roles


def draw_explorable(path, dds, mtp, icons, targets=None):
    w,h=dimensions(path,dds,len(dds))
    marks,roles=explorable_layout(path,mtp,w,h,targets)
    if not marks:
        return dds
    columns=w//128
    # Mip 0 keeps the complete original. A block in mip 1 identifies an 8x8
    # part of a sprite. Mip 2 holds one full-resolution sprite per role.
    lookup=bytearray(w*h//4)
    sheet=bytearray(w*h//16)
    for x,y,kind in marks:
        first=1+9*roles.index(kind)
        for dy in range(3):
            for dx in range(3):
                offset=16*((y+dy)*(w//8)+x+dx)
                lookup[offset:offset+16]=_solid_block(first+dy*3+dx)
    for slot,kind in enumerate(roles):
        row,col=divmod(slot,columns)
        for x,y,data in icons[kind]:
            offset=16*((row*8+1+y)*(w//16)+col*8+1+x)
            sheet[offset:offset+16]=data
    # Corner signatures occupy the padding outside the first row of sprites.
    sheet[:16]=_solid_block((w.bit_length()-1)*16+h.bit_length()-1,0xf81f)
    corner=16*(w//16-1)
    sheet[corner:corner+16]=_solid_block(197,0x07ff)
    header=bytearray(dds[:148])
    for offset,flags in ((8,0x20000),(108,0x400008)):
        struct.pack_into('<I',header,offset,struct.unpack_from('<I',dds,offset)[0]|flags)
    struct.pack_into('<I',header,28,3)
    return b''.join((header,memoryview(dds)[148:],lookup,sheet))


def tile_shader(data):
    entry=b'float4 RenderTiles('
    next_entry=b'float4 RenderIcons('
    sample=b'float4 texcolour = SAMPLE_TEX2D( tilemap_sampler, SamplerLinearClampOffsetNoBias, input.texture_uv );'
    before,start,rest=data.partition(entry)
    body,end,after=rest.partition(next_entry)
    if (not start or not end or entry in rest or body.count(sample)!=1
            or b'float4 ReadVisibilitySample(' not in before or b'LandmarkTileSample(' in data):
        raise ValueError('The minimap terrain shader layout has changed.')
    helper=(Path(__file__).parent/'landmark_tiles.hlsl').read_bytes().replace(b'\r\n',b'\n')
    newline=b'\r\n' if b'\r\n' in data else b'\n'
    body=body.replace(sample,sample+newline+b'    texcolour = LandmarkTileSample(input, texcolour);')
    return before+helper.replace(b'\n',newline)+newline+start+body+end+after


def blend(data):
    sample=b'float4 geometry_sample = SAMPLE_TEX2D( geometry_sampler, SamplerLinearClampOffsetNoBias, screen_coord );'
    if data.count(sample)!=1:
        raise ValueError('The BlendMinimap geometry sample has changed.')
    def linear(channel):
        v=channel/255
        return v/12.92 if v<=0.04045 else ((v+0.055)/1.055)**2.4
    def colors(palette):
        return ', '.join('float3('+','.join(f'{linear(c):.6f}' for c in rgb)+')' for rgb in palette)
    code = [
        sample.decode(),
        '    float peak = max(geometry_sample.g, geometry_sample.b);',
        '    float3 key = geometry_sample.rgb / max(peak, 0.00001f);',
        '    bool encodedWarm = abs(key.b - 0.774f) < 0.018f && key.g > 0.99f;',
        '    bool encodedCool = abs(key.g - 0.714f) < 0.018f && key.b > 0.99f;',
        '    bool warm = (abs(key.b - 0.565f) < 0.027f && key.g > 0.99f) || encodedWarm;',
        '    bool cool = (abs(key.g - 0.468f) < 0.027f && key.b > 0.99f) || encodedCool;',
        '    if (geometry_sample.a > 0.65f && peak > 0.20f && key.r < 0.84f && (warm || cool))',
        '    {',
        '        static const float3 warmColors[12] = {'+colors(WARM)+'};',
        '        static const float3 coolColors[12] = {'+colors(COOL)+'};',
        '        float encoded = (encodedWarm || encodedCool) ? key.r : (1.055f * pow(max(key.r,0.0f), 1.0f/2.4f) - 0.055f);',
        '        int i = (int)clamp(round((31.0f*encoded-3.0f)*0.5f),0.0f,11.0f);',
        f'        float alpha = {OPACITY:.2f}f * geometry_sample.a;',
        '        return OutputSDR(float4((warm ? warmColors[i] : coolColors[i]) * alpha, alpha), sdr_scale);',
        '    }',
    ]
    newline=b'\r\n' if b'\r\n' in data else b'\n'
    return data.replace(sample,newline.join(line.encode() for line in code))


