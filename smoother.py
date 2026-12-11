"""Independent graphics profiles for the Steam Bundles2 client."""
from collections import Counter
from contextlib import ExitStack
import base64
import fnmatch
import hashlib
import json
from pathlib import Path
import re
import struct
from bundle_append import BundleAppend
import catalog
import reader
import icon_atlas
import terrain_marks
import campaign_scan

OPTIONS = {
    'particles': 'All particles (.pet)', 'effects': 'All effect packs (.epk)',
    'soft': 'Hit and blood particles', 'weather': 'Weather particles',
    'mtx': 'Cosmetic MTX particles', 'full_mtx': 'MTX effects, particles and materials',
    'materials': 'Visual effect materials', 'terrain': 'Terrain decorations (.ao)',
    'fog': 'Delirium screen fog and effects', 'shadows': 'Directional light shadows',
    'daylight': 'Brighten environment', 'bloom': 'Disable bloom',
    'quiet_skills': 'Mute skill sounds', 'quiet_monsters': 'Mute monster sounds',
    'quiet_environment': 'Mute ambient sounds', 'quiet_dialogue': 'Mute dialogue',
    'trails': 'Disable animation trails', 'creatures': 'Hide monster models',
    'chests': 'Arohongui chest icon', 'monsters': 'Tormented spirit icon',
    'league_marks': 'League object icons', 'atlasfog': 'Hide Atlas fog effects',
    'beams':'Atlas beam color', 'icon_range':'Minimap pointer distance',
    'terrain_marks':'Campaign landmarks (entrances, portals, bosses and quests)',
    'all_materials':'All client materials (.mat)',
}
PRESETS = {'Light': ['soft','weather','bloom'], 'Performance': ['soft','weather','bloom','shadows','fog','mtx','trails'],
           'Minimal effects': ['particles','effects','materials','shadows','fog','bloom','trails'],
           'Map markers': ['chests','monsters','league_marks']}
EMPTY = {'.pet':'metadata/effects/spells/hit_and_blood/fx/00_null.pet',
         '.epk':'metadata/effects/spells/general_fx/epks/empty.epk',
         '.mat':'metadata/effects/spells/monk_hand_of_chayula/mat/empty.mat',
         '.ogg':'audio/dialogue/null.ogg'}
BLOOM = 'shaders/bloomcutoff.hlsl'
# Exact object definitions identified in the PoE 2 branch of PoeSmoother 2.83.
# Only shipped literal icon settings may change. Never create components on a base type.
MARKER_TARGETS = {
    'metadata/terrain/leagues/expedition/objects/chests/karuitotemchest.ot': 'chests',
    'metadata/monsters/tormentedspirits/tormentedspiritbase.ot': 'monsters',
    'metadata/terrain/gallows/leagues/delirium/objects/deliriuminitiator.ot': 'league_marks',
    'metadata/terrain/leagues/breach/breachtower/objects/towerblockageicon.ot': 'league_marks',
    'metadata/miscellaneousobjects/brequel/brequelstabiliser.ot': 'league_marks',
    'metadata/miscellaneousobjects/brequel/brequelstabiliserfortress.ot': 'league_marks',
    'metadata/terrain/leagues/ritual/ritualruneinteractable.ot': 'league_marks',
    'metadata/miscellaneousobjects/expedition/expeditiondetonator.ot': 'league_marks',
}
RETIRED_OPTIONS = frozenset(('quests','rarity','atlas_pins','players','portals','corpses','kill_count',
                             'avatar','gear','dim_ui','titles','rgb','black','poi_fog'))
CUSTOM_TEXT = ('.ao','.ot','.pet','.epk','.mat','.env','.hlsl','.ui','.xml','.txt','.trl','.csd')
COLOR_FILES = {'data/statdescriptions/'+s+'.csd' for s in ('stat_descriptions','map_stat_descriptions','advanced_mod_stat_descriptions')}
CONTENT_LIMIT = 512 * 1024**2


def profile(data=None):
    if data is None: data = {}
    if not isinstance(data, dict): raise ValueError('Expected a profile object.')
    result = {}
    for key in ('options','include','exclude'):
        values = data.get(key, [])
        if not isinstance(values,list) or not all(isinstance(s,str) and s.strip() for s in values):
            raise ValueError('Invalid profile field: ' + key)
        result[key] = sorted(set(s.strip().lower() for s in values))
    result['options'] = [key for key in result['options'] if key not in RETIRED_OPTIONS]
    if set(result['options']).difference(OPTIONS):
        raise ValueError('Unknown profile option.')
    custom = data.get('edits',{})
    if not isinstance(custom,dict): raise ValueError('Invalid resource edits.')
    for path, entry in custom.items():
        if reader.safe_relative(path) != path or path != path.lower() or not path.endswith(CUSTOM_TEXT):
            raise ValueError('Unsupported resource path: '+path)
        if path in reader.TARGETS.values(): raise ValueError('Map and camera settings control this resource.')
        if not isinstance(entry,dict) or not isinstance(entry.get('text'),str) or not re.fullmatch('[a-f0-9]{64}',str(entry.get('sha256',''))):
            raise ValueError('Edits require text and the SHA-256 of the original resource.')
    result['edits'] = custom
    aliases=data.get('aliases',{})
    if not isinstance(aliases,dict):raise ValueError('Invalid replacement table.')
    for path,source in aliases.items():
        if not isinstance(source,str) or not isinstance(path,str) or reader.safe_relative(path)!=path or reader.safe_relative(source)!=source or path!=path.lower() or source!=source.lower():raise ValueError('Invalid replacement path.')
        if path==source or path in reader.TARGETS.values() or path in custom or Path(path).suffix!=Path(source).suffix or not path.endswith(('.ao','.pet','.epk','.mat','.dds','.trl','.ogg','.fmt','.env','.ast','.amd')): raise ValueError('Choose two different resources of the same type.')
    if 'terrain_marks' in result['options'] and set(aliases).intersection(terrain_marks.ATLASES):
        raise ValueError('A selected landmark atlas already has a replacement.')
    result['aliases']=dict(aliases)
    icons=data.get('icons',{})
    if not isinstance(icons,dict) or len(icons)>2048:raise ValueError('Invalid icon collection.')
    for cell,image in icons.items():
        if not isinstance(cell,str) or not re.fullmatch(r'\d{1,3},\d{1,3}',cell) or not isinstance(image,str) or len(image)>22000 or len(base64.b64decode(image,validate=True))!=64*64*4:
            raise ValueError('Invalid icon data.')
    if icons and icon_atlas.PATH in aliases:raise ValueError('The atlas already has a replacement.')
    result['icons']=dict(icons)
    colors=data.get('colors',{})
    if not isinstance(colors,dict) or not all(isinstance(s,str) and s.strip() and isinstance(col,str) and re.fullmatch(r'#[0-9a-fA-F]{6}',col) for s,col in colors.items()):
        raise ValueError('Enter a phrase and a color in #RRGGBB format.')
    result['colors']=colors
    distance=data.get('pointer_distance',600)
    if type(distance) is not int or not 1<=distance<=10000:
        raise ValueError('Pointer distance must be between 1 and 10000.')
    result['pointer_distance']=distance
    entrance_only=data.get('entrance_only',False)
    if type(entrance_only) is not bool:
        raise ValueError('Invalid pointer distance scope.')
    result['entrance_only']=entrance_only
    icon=data.get('marker_icon','ExpeditionPOI')
    if not isinstance(icon,str) or not re.fullmatch(r'[A-Za-z0-9_]{1,80}',icon):raise ValueError('Invalid icon ID.')
    result['marker_icon']=icon
    color=data.get('beam_rgb','#ffb42c')
    if not isinstance(color,str) or not re.fullmatch(r'#[a-fA-F0-9]{6}',color):
        raise ValueError('Invalid RGB value for beam_rgb.')
    result['beam_rgb']=color
    return result


def active(p):
    return bool(p['options'] or p['edits'] or p['colors'] or p['aliases'] or p['icons'])


def included(path, rules):
    def match(rule):
        return fnmatch.fnmatchcase(path, rule) if any(c in rule for c in '*?[') else rule in path
    return not any(match(r) for r in rules['exclude']) and (not rules['include'] or any(match(r) for r in rules['include']))


def action(path, ops):
    stem, _, ext = path.rpartition('.')
    ext = '.' + ext
    if path=='data/balance/minimapicons.datc64' and 'icon_range' in ops:return 'icon_range'
    if ext=='.mat' and 'beams' in ops and '/worldmaps/' in path and '/revealping/' in path and 'beam' in path:return 'beam'
    if ext in EMPTY:
        mtx = 'microtransactions/' in path
        effects = ext in ('.pet','.epk','.mat')
        if ext == '.pet' and ('particles' in ops or ('mtx' in ops and mtx) or
            ('soft' in ops and any(s in path for s in ('hit_and_blood','/blood/','/hit_effects/')))):
            return EMPTY[ext]
        if ext == '.epk' and 'effects' in ops: return EMPTY[ext]
        if ext == '.mat' and 'all_materials' in ops:return EMPTY[ext]
        if effects and 'full_mtx' in ops and mtx: return EMPTY[ext]
        if effects and 'weather' in ops and any(s in path for s in ('/weather','/rain/','/snow/')): return EMPTY[ext]
        if effects and 'fog' in ops and ('fog' in path or 'mist' in path) and ('delirium' in path or 'weather' in path): return EMPTY[ext]
        if effects and 'atlasfog' in ops and '/worldmaps/' in path and 'fog' in path: return EMPTY[ext]
        if ext == '.mat' and 'materials' in ops and path.startswith(('art/particles/','metadata/effects/','metadata/particles/')): return EMPTY[ext]
        if ext == '.ogg' and 'quiet_dialogue' in ops and path.startswith('audio/dialogue/'): return EMPTY[ext]
    if ext == '.env' and ops.intersection(('fog','shadows','daylight','quiet_environment')): return 'env'
    if path == BLOOM and 'bloom' in ops: return 'bloom'
    if ext == '.ao':
        if 'full_mtx' in ops and 'microtransactions/' in path:return 'ao'
        if 'atlasfog' in ops and ('/worldmaps/' in path or '/endgame_world_map/' in path) and ('fog' in path or 'smokecloud' in path):return 'ao'
        monster = path.startswith(('metadata/monsters/','metadata/particles/monster_effects/')) or '/monsters_effects/' in path
        skill = path.startswith(('metadata/effects/spells/','metadata/projectiles/')) and not monster
        if ('quiet_monsters' in ops and monster or 'quiet_skills' in ops and skill or 'trails' in ops or
            'creatures' in ops and path.startswith('metadata/monsters/') or 'terrain' in ops and '/doodads/' in path and '/worldmaps/' not in path):
            return 'ao'
    if ext=='.ot' and MARKER_TARGETS.get(path) in ops: return 'marker'
    return None


def classify(index, p, atlases=None):
    ops=set(p['options'])
    found={path:'colors' for path in COLOR_FILES if p['colors'] and included(path,p)}
    for path in (index.paths() if ops.difference({'terrain_marks'}) else ()):
        if not path.endswith(('.ao','.ot','.pet','.epk','.mat','.ogg','.env','.hlsl','.datc64')): continue
        what=action(path,ops)
        if what and path not in EMPTY.values() and included(path,p): found[path]=what
    found.update(dict.fromkeys(p['edits'],'custom'))
    if 'terrain_marks' in ops:
        selected = {path:'terrain_marks' for path in (terrain_marks.ATLASES if atlases is None else atlases) if included(path,p)}
        if selected.keys() & p['aliases'].keys():
            raise ValueError('A discovered landmark atlas already has a replacement.')
        found.update(selected)
    found.update(p['aliases'])
    if p['icons']:found[icon_atlas.PATH]='atlas_image'
    return found


ICONS=reader.POE2_ICON_TABLE
MARKER_OPTIONS = frozenset(MARKER_TARGETS.values())


def profile_revision(p):
    # Older builds appended the marker to the shared object definition.
    if 'terrain_marks' in p['options']:
        return campaign_scan.REVISION
    if p['entrance_only'] and 'icon_range' in p['options']:
        return 4
    return 3 if MARKER_OPTIONS.intersection(p['options']) else 1


def icon_rows(data):
    rows=struct.unpack_from('<I',data)[0]
    split=4+42*rows
    if not 0<rows<100000 or data[split:split+8]!=b'\xbb'*8:raise ValueError('The MinimapIcons schema has changed.')
    for i in range(rows):
        offset=4+42*i
        namepos=split+struct.unpack_from('<Q',data,offset)[0]
        if namepos<split+8 or namepos+2>len(data):raise ValueError('Corrupt icon ID.')
        end=namepos
        while end+2<=len(data) and data[end:end+2]!=b'\0\0':end+=2
        if end+2>len(data) or end-namepos>1024:raise ValueError('Corrupt icon name.')
        yield offset,data[namepos:end].decode('utf-16-le')


def text_codec(b):
    for bom,codec in ((b'\xff\xfe','utf-16-le'),(b'\xfe\xff','utf-16-be'),(b'\xef\xbb\xbf','utf-8')):
        if b.startswith(bom): return b[len(bom):].decode(codec),bom,codec
    return b.decode('utf-8'),b'','utf-8'


def edit_environment(text, ops):
    try:d=json.loads(text)
    except json.JSONDecodeError:
        # Some shipped area definitions allow a comma after the last field.
        clean=re.sub(r'"(?:\\.|[^"\\])*"|,(?=\s*[}\]])',lambda m:'' if m[0]==',' else m[0],text)
        d=json.loads(clean)
    if not isinstance(d,dict): raise ValueError('Unsupported environment format.')
    before=json.dumps(d,sort_keys=True)
    def change(group,key,value):
        section=d.get(group)
        if isinstance(section,dict) and key in section: section[key]=value
    if 'shadows' in ops: change('directional_light','shadows_enabled',False)
    if 'fog' in ops: change('screenspace_fog','ssf_color_alpha',0.0)
    if 'quiet_environment' in ops: change('audio','ambient_sound','')
    if 'daylight' in ops:
        for group,key,minimum in [('player_light','intensity',2.0),('environment_mapping','env_brightness',1.5)]:
            v=d.get(group,{})
            if isinstance(v,dict) and type(v.get(key)) in (int,float): change(group,key,max(v[key],minimum))
    return text if before==json.dumps(d,sort_keys=True) else json.dumps(d,ensure_ascii=False,indent=2)


# A component's braces can enclose quoted JSON, scripts and comments.
TOKEN = re.compile(r'''//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[{}]|[A-Za-z_]\w*''')
def spans(text, wanted, *, top_level=False, strict=False):
    stack=[]; prev=None; result=[]
    for match in TOKEN.finditer(text):
        token=match[0]
        if token.startswith(("//","/*")): continue
        if token=='{':
            stack.append((prev,match.end()))
        elif token=='}':
            if not stack:
                if strict: raise ValueError('Unexpected closing brace in object definition.')
                return []
            name,begin=stack.pop()
            if name in wanted and (not top_level or not stack): result.append((name,begin,match.start()))
        prev=token
    if stack and strict: raise ValueError('Unclosed section in object definition.')
    return [] if stack else result


def replace_native_icon(text, icon):
    """Replace only literal icon fields already present in the shipped template."""
    if not re.search(r'(?m)^\s*version\s+[23]\s*$', text):
        return text
    sections = spans(text, {'MinimapIcon', 'client'}, top_level=True, strict=True)
    icons = [(a,b) for name,a,b in sections if name=='MinimapIcon']
    for name,start,end in sections:
        if name=='client':
            icons.extend((start+a,start+b) for _,a,b in spans(text[start:end],{'MinimapIcon'},top_level=True))
    for start,end in sorted(icons,reverse=True):
        body=text[start:end]
        depth=0
        # The token stream masks comments, strings and nested event scripts.
        for token in TOKEN.finditer(body):
            word=token[0]
            if word=='{': depth+=1
            elif word=='}': depth-=1
            elif word=='icon' and not depth:
                literal=re.match(r'[ \t]*=[ \t]*"([A-Za-z0-9_]+)"',body[token.end():])
                if literal:
                    left=start+token.end()+literal.start(1)
                    right=start+token.end()+literal.end(1)
                    text=text[:left]+icon+text[right:]
                    break
    return text


def transform(path, what, data, p):
    if what=='atlas_image':return icon_atlas.replace(data,p['icons'])
    if what=='icon_range':
        offsets=[offset for offset,name in icon_rows(data) if not p['entrance_only'] or name=='Entrance']
        if p['entrance_only'] and len(offsets)!=1:
            raise ValueError('Expected one Entrance row in the minimap table.')
        new=bytearray(data)
        for offset in offsets:
            struct.pack_into('<i',new,offset+18,p['pointer_distance'])
        return bytes(new)
    if what is None: return data
    text,bom,codec=text_codec(data)
    ops=set(p['options'])
    if what=='custom':
        entry=p['edits'][path]
        if hashlib.sha256(data).hexdigest()!=entry['sha256']:
            raise ValueError('The source for this custom edit has changed: '+path)
        result=entry['text']
    elif what=='colors':
        rules=[(phrase.casefold(),tuple(bytes.fromhex(value[1:]))) for phrase,value in p['colors'].items()]
        def recolor(match):
            desc=match[2]
            if '<rgb(' not in desc:
                for phrase,rgb in rules:
                    if phrase in desc.casefold():
                        r,g,b=rgb
                        return match[1]+'"<rgb('+f'{r},{g},{b}'+')>{'+desc+'}"'
            return match[0]
        result=re.sub(r'(?m)^([ \t]+(?:[-+\d#|!]+[ \t]+)+)"([^"\r\n]+)"',recolor,text)
    elif what=='env':
        result=edit_environment(text,ops)
    elif what=='beam':
        mat=json.loads(text);dirty=False
        rgb=bytes.fromhex(p['beam_rgb'][1:])
        for graph in mat.get('graphinstances',[]):
            for entry in graph.get('custom_parameters',[]):
                if entry.get('name')!='Color Look Up RGB':continue
                for param in entry.get('parameters',[]):
                    for channel,val in zip('RGB',rgb):
                        for point in param.get(channel,{}).get('points',[]):
                            if 'value' in point:point['value']=val/255;dirty=True
        result=json.dumps(mat,ensure_ascii=False,indent=2) if dirty else text
    elif what=='bloom':
        old='return float4(color_sample.rgb * mult, color_sample.a);'
        if text.count(old)!=1: raise ValueError('The BloomCutoff formula has changed.')
        result=text.replace(old,'return float4(0.0f, 0.0f, 0.0f, color_sample.a);')
    elif what=='ao':
        remove=set()
        monster=path.startswith(('metadata/monsters/','metadata/particles/monster_effects/')) or '/monsters_effects/' in path
        skill=path.startswith(('metadata/effects/spells/','metadata/projectiles/')) and not monster
        if 'quiet_monsters' in ops and monster or 'quiet_skills' in ops and skill: remove.add('SoundEvents')
        if 'trails' in ops: remove.add('TrailsEffects')
        if ('full_mtx' in ops and 'microtransactions/' in path or 'atlasfog' in ops and ('/worldmaps/' in path or '/endgame_world_map/' in path) and ('fog' in path or 'smokecloud' in path)):
            remove.update(('SkinMesh','ParticleEffects','EffectPack','TrailsEffects','SoundEvents','AttachedAnimatedObject'))
        if 'creatures' in ops and path.startswith('metadata/monsters/') or 'terrain' in ops and '/doodads/' in path and '/worldmaps/' not in path: remove.add('SkinMesh')
        if not any(n in text for n in remove):return data
        result=text
        for _,start,end in sorted(spans(text,remove),key=lambda s:-s[1]):
            if text[start:end].strip():result=result[:start]+'\n'+result[end:]
    elif what=='marker' and MARKER_TARGETS.get(path) in ops:
        result=replace_native_icon(text,p['marker_icon'])
    else:
        return data
    return bom+result.encode(codec) if result!=text else data


def apply(base, live, stage, manifest, p, log, idx=None, atlases=None, report=None):
    import engine
    if idx is None:
        idx=catalog.Catalog(base/'_.index.bin')
    if atlases is None and 'terrain_marks' in p['options']:
        atlases,report=campaign_scan.discover(idx,base,live,log)
    found=classify(idx,p,atlases)
    redirects=set(found.values()).intersection(EMPTY.values())|set(p['aliases'].values())
    markers=bool(MARKER_OPTIONS.intersection(p['options']))
    required={ICONS} if markers else set()
    atlas_indices={path:atlases[path]['index'] for path,kind in found.items() if kind=='terrain_marks'}
    for path in atlas_indices:
        if atlases[path].get('pack_only'):
            del found[path]
        else:
            required.add(path)
    required.update(atlas_indices.values())
    if atlas_indices:
        required.update((ICONS,terrain_marks.ICON_TEXTURE))
    optional=set(found).difference(p['edits'],p['aliases'],required,redirects)
    records=idx.records(set(found)|redirects|required,optional)
    unresolved=set(found).difference(records)
    for path in unresolved:del found[path]
    if unresolved:log(f'Paths without an index record ({len(unresolved)}): '+', '.join(sorted(unresolved)[:5]))
    if markers and p['marker_icon'] not in {name for _,name in icon_rows(idx.read(records[ICONS],base,live))}:
        raise ValueError('The current client has no icon named '+p['marker_icon'])
    target=manifest['resources']['blending']['bundle']
    core_donors={r['bundle'] for r in manifest['resources'].values()}
    donors=[target]+[path for path in manifest['files'] if path!=target and path in core_donors]
    donor_ids={row[0]:i for i,row in enumerate(idx.bundles) if row[0] in donors}
    index_path=stage/'_.index.bin'
    ih,chunks=engine.split_bundle(index_path.read_bytes())
    index_bundle=reader.Bundle(index_path)
    changed_chunks={}
    def write(pos,value):
        while value:
            k,offset=divmod(pos,ih[10])
            if k not in changed_chunks: changed_chunks[k]=bytearray(index_bundle.chunk(k))
            length=min(len(value),len(changed_chunks[k])-offset)
            changed_chunks[k][offset:offset+length]=value[:length]
            value=value[length:];pos+=length
    cache={}; changed=Counter(); other_bytes=0
    icons=None
    if atlas_indices:
        rows=[name for _,name in icon_rows(idx.read(records[ICONS],base,live,cache))]
        sheet=idx.read(records[terrain_marks.ICON_TEXTURE],base,live,cache)
        icons=terrain_marks.sprites(sheet,rows)
        if report and not (p['include'] or p['exclude'] or icon_atlas.PATH in p['aliases']):
            cells=terrain_marks.native_boss_cells(sheet,rows,report.get('native_skill_boss_icons',[]))
            if cells:
                p={**p,'icons':{**cells,**p['icons']}}
                found[icon_atlas.PATH]='atlas_image'
    if unresolved:changed['unresolved']=len(unresolved)
    with ExitStack() as stack:
        writers={}
        for path,kind in sorted(found.items(),key=lambda item:records[item[0]][1:3]):
            record=records[path]
            if kind in redirects:
                _,bid,off,size=records[kind]
            else:
                original=idx.read(record,base,live,cache)
                try:
                    if kind=='terrain_marks':
                        mtp=idx.read(records[atlas_indices[path]],base,live,cache)
                        value=terrain_marks.draw(path,original,mtp,icons,atlases[path]['tiles'])
                    else:
                        value=transform(path,kind,original,p)
                except (UnicodeError,json.JSONDecodeError):
                    if kind not in ('env','ao'): raise
                    changed['unknown']+=1
                    if changed['unknown']<=5:log('Skipped resource with a different format: '+path)
                    continue
                if value==original: continue
                terrain=kind=='terrain_marks'
                if not terrain:
                    other_bytes+=len(value)
                    if other_bytes>CONTENT_LIMIT:raise ValueError('Changes exceed 512 MiB. Narrow the path selection.')
                for donor in donors:
                    if donor not in writers:
                        writers[donor]=stack.enter_context(BundleAppend(stage/donor))
                    writer=writers[donor]
                    padding=(record[2]-writer.length)%writer.block_size if terrain else 0
                    if writer.length+padding+len(value)<=reader.MAX_RAW:
                        break
                else:
                    raise ValueError('Landmark textures exceed the available managed bundle capacity.')
                off=(writer.add(value,original,cache[idx.bundles[record[1]][0]],record[2])
                     if terrain else writer.add(value))
                bid,size=donor_ids[donor],len(value)
            write(record[0]+8,struct.pack('<III',bid,off,size))
            changed['written']+=1
        for donor,writer in writers.items():
            if writer.length!=writer.bundle.h[0]:
                writer.finish()
                write(idx.bundles[donor_ids[donor]][2],struct.pack('<I',writer.length))
    for k,data in changed_chunks.items():chunks[k]=engine.raw_block(data)
    if changed_chunks:index_path.write_bytes(engine.assemble(ih,chunks,ih[0]))
    if atlas_indices:
        for pack in catalog.texture_indexes(base,live,idx.hash):
            paths={path for path in atlas_indices if pack.filename in atlases[path].get('packs',())}
            if paths:
                changed['written']+=apply_texture_pack(pack,paths,idx,records,atlases,icons,base,live,stage,cache)
    log(f"Changed resources: {changed['written']}. Skipped due to format: {changed['unknown']}.")
    return changed


def apply_texture_pack(pack,paths,index,records,atlases,icons,base,live,stage,cache):
    import engine
    raw=bytearray(pack.raw)
    refs=pack.records(paths)
    with ExitStack() as stack:
        writers={}
        for path,ref in sorted(refs.items(),key=lambda item:item[1][1:3]):
            data=pack.read(ref,base,live,cache)
            atlas=atlases[path]
            mtp=index.read(records[atlas['index']],base,live,cache)
            marked=terrain_marks.draw(path,data,mtp,icons,atlas['tiles'])
            for donor in pack.donors:
                if donor not in writers:
                    name,expected,_=pack.bundles[donor]
                    writer=stack.enter_context(BundleAppend(stage/name))
                    if writer.length!=expected:
                        raise ValueError('Texture bundle differs from its index: '+name)
                    writers[donor]=writer
                writer=writers[donor]
                padding=(ref[2]-writer.length)%writer.block_size
                if writer.length+padding+len(marked)<=reader.MAX_RAW:
                    break
            else:
                raise ValueError('Landmark textures exceed the installed quality pack capacity.')
            offset=writer.add(marked,data,cache[pack.bundles[ref[1]][0]],ref[2])
            struct.pack_into('<III',raw,ref[0]+8,donor,offset,len(marked))
        for donor,writer in writers.items():
            writer.finish()
            struct.pack_into('<I',raw,pack.bundles[donor][2],writer.length)
    target=stage/pack.filename
    header,chunks=engine.split_bundle(target.read_bytes())
    step=header[10]
    for i,start in enumerate(range(0,len(raw),step)):
        block=raw[start:start+step]
        if block!=pack.raw[start:start+step]:
            chunks[i]=engine.raw_block(bytes(block))
    target.write_bytes(engine.assemble(header,chunks,len(raw)))
    return len(refs)

