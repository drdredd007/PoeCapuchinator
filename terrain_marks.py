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
# Two small palettes sampled from the native sprites. Their transport colors
# identify marked pixels in the terrain pass before fog and terrain opacity.
WARM = ((12,5,2),(51,35,17),(100,54,12),(159,74,24),(180,101,41),(207,85,40),
        (213,100,37),(217,114,39),(187,136,76),(232,139,61),(221,177,127),(226,209,164))
COOL = ((2,9,67),(13,38,103),(27,59,121),(52,92,159),(41,130,218),(107,135,183),
        (118,163,217),(77,202,244),(153,198,240),(188,207,238),(203,238,248),(233,246,253))
GOLD = WARM[:7]+((182,116,44),(217,150,52),(243,186,60),(255,211,89),(255,242,199))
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


def _sprite_blocks(image, cool, gold=False):
    palette = GOLD if gold else COOL if cool else WARM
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
            color_key = (63<<5 | 13) if gold else (45<<5 | 31) if cool else (63<<5 | 24)
            endpoints = [(3+2*v)<<11 | color_key for v in (hi,lo)]
            alpha = sum(1 << (3*i) for i,v in enumerate(ids) if v is None)
            selectors = sum(min(range(4),key=lambda j:abs(levels[j]-v)) << (2*i)
                            for i,v in enumerate(ids) if v is not None)
            data = bytes((255,0))+alpha.to_bytes(6,'little')+struct.pack('<HHI',*endpoints,selectors)
            blocks.append((x//4,y//4,data))
    if not blocks:
        raise ValueError('Native minimap icon is empty.')
    return blocks


def skill_boss_image(skull):
    from PIL import Image,ImageDraw
    result=Image.new('RGBA',(64,64))
    skull=skull.crop(skull.getchannel('A').getbbox()).resize((44,54),Image.Resampling.LANCZOS)
    result.alpha_composite(skull,(1,10))
    draw=ImageDraw.Draw(result)
    draw.polygon([(49,0),(54,10),(63,15),(54,20),(49,31),(44,20),(33,15),(44,10)],
                 fill=(53,34,11,255))
    draw.polygon([(49,4),(52,12),(60,15),(52,18),(49,27),(46,18),(38,15),(46,12)],
                 fill=(255,209,75,255))
    draw.line([(46,14),(49,8),(50,14)],fill=(255,248,203,255),width=2)
    return result


def native_boss_cells(texture,rows,names):
    """Replace only the active encounter icons that have no fixed terrain tile."""
    import base64
    from io import BytesIO
    from PIL import Image
    if not names or rows.count(ICON_NAMES['boss'])!=1:
        return {}
    with Image.open(BytesIO(texture)) as sheet:
        columns=sheet.width//64
        y,x=divmod(rows.index(ICON_NAMES['boss']),columns)
        skull=sheet.crop((64*x,64*y,64*x+64,64*y+64)).convert('RGBA')
        glyph=base64.b64encode(skill_boss_image(skull).tobytes()).decode('ascii')
        result={}
        for name in names:
            if rows.count(name)==1:
                y,x=divmod(rows.index(name),columns)
                result[f'{x},{y}']=glyph
        return result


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
            if kind=='boss':
                composite=skill_boss_image(cell).resize((SIDE,SIDE),Image.Resampling.LANCZOS)
                result['boss_skill']=_sprite_blocks(composite,False,gold=True)
            cell = cell.resize((SIDE,SIDE),Image.Resampling.LANCZOS)
            result[kind] = _sprite_blocks(cell,kind in ('portal','waypoint'))
        return result


def placements(path, mtp, width, height, targets=None):
    side=SIDE//4
    for (l,t,r,b),kinds in rectangles(path,mtp,width,height,targets):
        x1,y1,x2,y2=(l+3)//4,(t+3)//4,r//4,b//4
        columns=min(len(kinds),(x2-x1+1)//(side+1))
        if not columns:
            raise ValueError('Terrain tile is too narrow for a landmark: '+path)
        rows=(len(kinds)+columns-1)//columns
        span=rows*(side+1)-1
        if span>y2-y1:
            raise ValueError('Terrain tile is too short for its landmarks: '+path)
        top=(y1+y2-span)//2
        for i,kind in enumerate(kinds):
            row,col=divmod(i,columns)
            cells=min(columns,len(kinds)-row*columns)
            left=(x1+x2-(cells*(side+1)-1))//2
            yield left+col*(side+1),top+row*(side+1),kind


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
        '    bool encodedGold = abs(key.b - 0.419f) < 0.018f && key.g > 0.99f;',
        '    bool gold = (abs(key.b - 0.147f) < 0.016f && key.g > 0.99f) || encodedGold;',
        '    bool warm = (abs(key.b - 0.565f) < 0.027f && key.g > 0.99f) || encodedWarm;',
        '    bool cool = (abs(key.g - 0.468f) < 0.027f && key.b > 0.99f) || encodedCool;',
        '    if (geometry_sample.a > 0.65f && peak > 0.20f && key.r < 0.84f && (warm || cool || gold))',
        '    {',
        '        static const float3 warmColors[12] = {'+colors(WARM)+'};',
        '        static const float3 coolColors[12] = {'+colors(COOL)+'};',
        '        static const float3 goldColors[12] = {'+colors(GOLD)+'};',
        '        float encoded = (encodedWarm || encodedCool || encodedGold) ? key.r : (1.055f * pow(max(key.r,0.0f), 1.0f/2.4f) - 0.055f);',
        '        int i = (int)clamp(round((31.0f*encoded-3.0f)*0.5f),0.0f,11.0f);',
        f'        float alpha = {OPACITY:.2f}f * geometry_sample.a;',
        '        return OutputSDR(float4((gold ? goldColors[i] : warm ? warmColors[i] : coolColors[i]) * alpha, alpha), sdr_scale);',
        '    }',
    ]
    newline=b'\r\n' if b'\r\n' in data else b'\n'
    return data.replace(sample,newline.join(line.encode() for line in code))


