"""Independent PoE 2 resource patcher with current-index discovery and versioned backups."""
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import re
import reader
import smoother
import terrain_marks
import campaign_scan
import catalog

APP = Path(__file__).resolve().parent
STORE = '.poe2-view-prototype'
def digest(path):
    return reader.digest(path)


def split_bundle(b):
    if len(b) < 64:
        raise ValueError('Game bundle is too short.')
    h = list(struct.unpack_from('<15I', b))
    n = h[9]
    if n < 1 or n > 100000 or h[10] != 262144 or h[2] != 48 + 4 * n:
        raise ValueError('Unsupported bundle header.')
    sizes = struct.unpack_from('<' + 'I' * n, b, 60)
    pos = 60 + 4 * n
    if h[1] != sum(sizes) or pos + sum(sizes) != len(b):
        raise ValueError('Incorrect game bundle size.')
    chunks = []
    for size in sizes:
        chunks.append(b[pos:pos + size])
        pos += size
    return h, chunks


def raw_block(b):
    if not 0 < len(b) <= 262144:
        raise ValueError('Invalid block length.')
    return b'\xcc\x0a' + b


def assemble(h, chunks, raw_size):
    h = list(h)
    total = sum(map(len, chunks))
    h[0] = raw_size
    h[1] = total
    h[2] = 48 + 4 * len(chunks)
    h[5], h[6] = raw_size, 0
    h[7], h[8] = total, 0
    h[9] = len(chunks)
    return (struct.pack('<15I', *h) +
            struct.pack('<' + 'I' * len(chunks), *map(len, chunks)) + b''.join(chunks))


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError('Source resource does not match the template.')
    return source.replace(old, new, 1)


def clean_ot(text):
    # Preserve offsets while blanking strings and comments for brace matching.
    return re.sub(r'"(?:\\.|[^"\\])*"|//[^\r\n]*|/\*.*?\*/',
                  lambda m: ' ' * len(m.group()), text, flags=re.S)


def replace_pattern(text, pattern, replacement):
    result, n = re.subn(pattern, replacement, text, flags=re.M)
    if n != 1:
        raise ValueError('The resource layout changed. Expected a single matching section.')
    return result


def transform(key, original, zoom):
    if not math.isfinite(zoom) or not 1.0 <= zoom <= 2.0:
        raise ValueError('Camera zoom must be between 1.0 and 2.0.')
    if key == 'camera':
        if original.startswith(b'\xff\xfe'):
            text = original[2:].decode('utf-16-le'); enc='utf-16-le'; bom=b'\xff\xfe'
        elif original.startswith(b'\xfe\xff'):
            text = original[2:].decode('utf-16-be'); enc='utf-16-be'; bom=b'\xfe\xff'
        else:
            text = original.decode('utf-8-sig'); enc='utf-8'; bom=b'\xef\xbb\xbf' if original.startswith(b'\xef\xbb\xbf') else b''
        plain = clean_ot(text)
        starts = list(re.finditer(r'(?m)^\s*client\s*\{', plain))
        if len(starts)!=1: raise ValueError('Expected one client block in the character definition.')
        start = starts[0].end(); depth=1; end=start
        while end<len(plain) and depth:
            if plain[end]=='{': depth+=1
            elif plain[end]=='}': depth-=1
            end+=1
        if depth: raise ValueError('Invalid character resource layout.')
        body=plain[start:end-1]
        if re.search(r'\bPositioned\s*\{|\bCreateCameraZoomNode\s*\(', body):
            raise ValueError('The character resource already has a camera handler. Automatic editing stopped.')
        nl='\r\n' if '\r\n' in text else '\n'
        extra = nl.join(['', '\t// poe2-view:auto-v2 camera', '\tPositioned', '\t{',
                         f'\t\ton_initial_position_set = {{ CreateCameraZoomNode(5000.0, 5000.0, {zoom:.3f}); }}', '\t}', ''])
        return bom+(text[:end-1]+extra+text[end-1:]).encode(enc)
    text=original.decode('utf-8-sig');bom=b'\xef\xbb\xbf' if original.startswith(b'\xef\xbb\xbf') else b''
    if 'poe2-view:auto-v2' in text:
        raise ValueError('The shader has been modified. Original resources are required for a new backup.')
    if key=='visibility':
        if not re.search(r'\bfloat4\s+RenderVisibility\s*\(',text): raise ValueError('The minimap visibility function has changed.')
        if re.search(r'res_color(?:\.r)?\s*=\s*max\(\s*res_color',text):
            raise ValueError('The minimap visibility function already contains an edit.')
        pattern=r'(?P<indent>^[ \t]*)if\s*\(\s*visibility_walkable_revealed\s*>\s*0\.5f?\s*\)'
        nl='\r\n' if '\r\n' in text else '\n'
        text=replace_pattern(text,pattern,lambda m: m['indent']+'// poe2-view:auto-v2 visibility'+nl+
                             m['indent']+'res_color.r = max(res_color.r, 0.18f);'+nl+m.group())
    elif key=='blending':
        if not re.search(r'\bfloat4\s+BlendMinimap\s*\(',text): raise ValueError('The minimap rendering function has changed.')
        text=replace_pattern(text,r'float4\s+walkable_color\s*=\s*float4\(\s*1\.0f?\s*,\s*1\.0f?\s*,\s*1\.0f?\s*,\s*0\.01f?\s*\)\s*;',
                             'float4 walkable_color = float4(0.0f, 0.0f, 0.0f, 0.3f); /* poe2-view:auto-v2 contrast */')
        text=replace_pattern(text,r'float4\(\s*0\.5f?\s*,\s*0\.5f?\s*,\s*1\.0f?\s*,\s*0\.5f?\s*\)\s*,\s*walkable_to_edge_ratio\s*\)',
                             'float4(12.0f, 12.0f, 12.0f, 0.1f), walkable_to_edge_ratio)')
    else: raise ValueError('Unknown resource.')
    return bom+text.encode('utf-8')


def build(base, destination, manifest, assets, zoom_on, reveal_on, zoom, landmarks=False):
    base, destination = Path(base), Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    ih, compressed = split_bundle((base/'_.index.bin').read_bytes())
    blocks={int(i):bytearray(assets[name]) for i,name in manifest['index_chunks'].items()};touched=set()
    def put(offset,data):
        for j,value in enumerate(data):
            chunk,within=divmod(offset+j,ih[10]);blocks[chunk][within]=value;touched.add(chunk)
    grouped={}
    for key,r in manifest['resources'].items(): grouped.setdefault(r['bundle'],[]).append((key,r))
    for rel,resources in grouped.items():
        target=destination/rel;target.parent.mkdir(parents=True,exist_ok=True)
        enabled={'camera':zoom_on,'visibility':reveal_on,'blending':reveal_on or landmarks}
        active=[(k,r) for k,r in resources if enabled[k]]
        if not active: shutil.copyfile(base/rel,target);continue
        h,chunks=split_bundle((base/rel).read_bytes());tail=assets[resources[0][1]['tail']]
        if len(tail)!=h[0]-(len(chunks)-1)*h[10]: raise ValueError('The final bundle block does not match.')
        joined=bytearray(tail);size=h[0]
        for key,r in active:
            source=assets[r['template']]
            modified=transform(key,source,zoom) if key=='camera' or reveal_on else source
            if landmarks and key=='blending':
                modified=terrain_marks.blend(modified)
            put(r['record_field']+12,struct.pack('<II',size,len(modified)))
            joined.extend(modified);size+=len(modified)
        put(resources[0][1]['bundle_size_field'],struct.pack('<I',size))
        new_chunks=chunks[:-1]+[raw_block(bytes(joined[i:i+h[10]])) for i in range(0,len(joined),h[10])]
        target.write_bytes(assemble(h,new_chunks,size))
    for i in touched:compressed[i]=raw_block(bytes(blocks[i]))
    for rel in manifest['files'].keys()-grouped.keys()-{'_.index.bin'}:
        target=destination/rel
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(base/rel,target)
    if touched:(destination/'_.index.bin').write_bytes(assemble(ih,compressed,ih[0]))
    else:shutil.copyfile(base/'_.index.bin',destination/'_.index.bin')


def atomic_json(path, data):
    temp = path.with_suffix('.new')
    with open(temp, 'w', encoding='utf-8') as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, path)


def game_closed():
    if os.name != 'nt':
        return
    result = subprocess.run(['tasklist', '/FO', 'CSV', '/NH'], capture_output=True,
                            text=True, errors='replace', creationflags=0x08000000)
    if result.returncode:
        raise ValueError('Could not check running processes. Close the game and try again.')
    if 'pathofexile' in result.stdout.lower():
        raise ValueError('Close Path of Exile before changing its files.')


def normalize_root(root):
    root = Path(root).expanduser().resolve()
    if (root / 'Bundles2' / '_.index.bin').is_file():
        root = root / 'Bundles2'
    return root


def verify(root, files):
    for rel, info in files.items():
        p = root / rel
        expected = info['sha256'] if isinstance(info, dict) else info
        if not p.is_file() or digest(p) != expected:
            raise ValueError('File missing or different from the expected version:\n' + str(p) +
                             '\nThe game may have updated or another program may have changed these files. '
                             'This editor version cannot safely overwrite them.')


def recover(root, store, manifest=None):
    journal = store / 'journal.json'
    if not journal.exists():
        return
    data = json.loads(journal.read_text(encoding='utf-8'))
    if (set(data['before']) != set(data['after']) or
        data['old_state'].get('hashes') != data['before']):
        raise ValueError('Corrupt recovery journal.')
    for rel in data['before']:
        reader.safe_relative(rel)
        for group in ('before','after'):
            if not re.fullmatch('[0-9a-f]{64}', data[group][rel]):
                raise ValueError('Invalid recovery journal hash.')
    verify(store / 'rollback', data['before'])
    # Do not undo Steam updates or unrelated changes made after an interruption.
    for rel in data['before']:
        current = digest(root / rel) if (root / rel).is_file() else None
        if current not in (data['before'][rel], data['after'][rel]):
            raise ValueError('An interrupted operation was followed by an external change to: ' + rel +
                             '\nAutomatic recovery stopped. Keep this folder: ' + STORE + '.')
    for rel in data['before']:
        target = root / rel
        temp = target.with_name(target.name + '.view-recovery')
        shutil.copyfile(store / 'rollback' / rel, temp)
        os.replace(temp, target)
    atomic_json(store / 'state.json', data['old_state'])
    journal.unlink()


def read_state(store):
    p=store/'state.json'
    if not p.exists(): return None
    state=json.loads(p.read_text(encoding='utf-8'))
    if not isinstance(state.get('hashes'),dict) or '_.index.bin' not in state['hashes']:
        raise ValueError('Corrupt backup data.')
    for rel,h in state['hashes'].items():
        reader.safe_relative(rel)
        if not isinstance(h,str) or not re.fullmatch('[0-9a-f]{64}',h): raise ValueError('Invalid backup hash.')
    originals=state.get('original_hashes')
    if 'original_hashes' in state and (not isinstance(originals,dict) or originals.keys()!=state['hashes'].keys()
            or any(not isinstance(h,str) or not re.fullmatch('[0-9a-f]{64}',h) for h in originals.values())):
        raise ValueError('Invalid original backup file list.')
    return state


def matches(root, hashes):
    return all((root/p).is_file() and digest(root/p)==h for p,h in hashes.items())


def baseline(root,store,state,restore,log):
    if state and matches(root,state['hashes']):
        rel=reader.safe_relative(state.get('base','original'))
        base=(store/rel).resolve()
        if not base.is_relative_to(store.resolve()):raise ValueError('Invalid backup path.')
        if state.get('original_hashes'):verify(base,state['original_hashes'])
        m,a=reader.prepare(base,log,require_poe2=not restore)
        return base,m,a,False
    if state:
        if restore:
            raise ValueError('Game files changed after applying the profile. Restoring this backup would overwrite the Steam update.')
        if digest(root/'_.index.bin')==state['hashes']['_.index.bin']:
            raise ValueError('The bundles changed while the index stayed the same. Wait for Steam to finish updating or verify the game files.')
        for rel,original in state.get('original_hashes',{}).items():
            reader.safe_relative(rel)
            if rel.lower().startswith(('_.index.high.','_.index.low.','highq/','lowq/')):
                previous=state['hashes'].get(rel)
                if previous and previous!=original and (root/rel).is_file() and digest(root/rel)==previous:
                    raise ValueError('A previously modified texture pack is still installed. Verify the game files in Steam before applying the profile: '+rel)
        log('Game files have changed. Checking compatibility…')
    m,a=reader.prepare(root,log)
    return root,m,a,True


def validate_templates(m,a,zoom):
    # Check all three resources before accepting a fresh baseline. Never adopt our own patched resources as originals.
    for key,r in m['resources'].items():
        try:transform(key,a[r['template']],zoom)
        except (ValueError,UnicodeError) as e:raise ValueError(r['path']+'\n'+str(e)) from e


def inspect(root,log=lambda s:None):
    root=normalize_root(root)
    if not (root/'_.index.bin').is_file(): raise ValueError('Choose the game folder or its Bundles2 folder.')
    store=root/STORE
    if (store/'journal.json').exists():return {'message':'An interrupted operation needs recovery. Click Restore originals.','recovery':True}
    state=read_state(store);base,m,a,fresh=baseline(root,store,state,False,log)
    validate_templates(m,a,1.6)
    previous=smoother.profile(state.get('profile')) if state else smoother.profile()
    has_marks='terrain_marks' in previous['options']
    refresh=has_marks and (fresh or state.get('profile_revision')!=smoother.profile_revision(previous)
                           or any(name not in state['hashes'] for _,name in catalog.installed_texture_indexes(root)))
    message='Compatible. Resources found and verified.'
    if refresh:
        message+=' Campaign landmarks are due for refresh.'
    elif has_marks and state.get('campaign_summary'):
        message+=' '+state['campaign_summary']
    return {'message':message,'recovery':False,'refresh_campaign':refresh,
            'fresh':fresh,'files':list(m['files']),'active':bool(state and not fresh and (state.get('zoom_on') or state.get('reveal_on') or smoother.active(smoother.profile(state.get('profile')))))}


def operate(root, zoom_on=False, reveal_on=False, zoom=1.6, restore=False, log=lambda s:None, profile=None, refresh_campaign=False):
    profile=smoother.profile(None if restore else profile)
    game_closed();root=normalize_root(root)
    if not (root/'_.index.bin').is_file():raise ValueError('Choose the game folder or its Bundles2 folder.')
    store=root/STORE;store.mkdir(exist_ok=True)
    lock=open(store/'lock','a+b')
    try:
        lock.seek(0)
        if os.name=='nt':
            import msvcrt
            if (store/'lock').stat().st_size==0:lock.write(b'0');lock.flush();lock.seek(0)
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        recover(root,store)
        state=read_state(store)
        if refresh_campaign:
            profile=smoother.profile(state.get('profile') if state else None)
            if 'terrain_marks' not in profile['options']:
                log('Campaign landmarks are disabled.');return
            zoom_on,reveal_on,zoom=state['zoom_on'],state['reveal_on'],state['zoom']
        base,m,a,fresh=baseline(root,store,state,restore,log)
        if restore and state is None:
            log('This editor has no changes to restore.');return
        if not restore:validate_templates(m,a,zoom)
        # Side indexes have independent bundle IDs. Track their indexes and
        # native donors in the same journal as the primary files.
        if not fresh and 'original_hashes' not in state:
            state['original_hashes']={p:x['sha256'] for p,x in m['files'].items()}
        tracked=set(state['original_hashes']) if state and not fresh else set()
        extras=tracked-m['files'].keys()
        if not restore and 'terrain_marks' in profile['options']:
            for pack in catalog.texture_indexes(base,root):
                extras.update(pack.bundles[i][0] for i in pack.donors)
                extras.add(pack.filename)
        expanded=False
        for rel in sorted(extras):
            source=base/rel if rel in tracked else root/rel
            info={'sha256':digest(source),'size':source.stat().st_size}
            m['files'][rel]=info
            if not fresh and rel not in tracked:
                dst=base/rel
                dst.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(source,dst)
                verify(base,{rel:info})
                state['original_hashes'][rel]=info['sha256']
                state['hashes'][rel]=info['sha256']
                expanded=True
        revision=smoother.profile_revision(profile)
        old_options=(state.get('profile') or {}).get('options',[]) if state else []
        if (not fresh and not expanded and not restore and not smoother.RETIRED_OPTIONS.intersection(old_options)
            and state.get('profile_revision',1)==revision and state.get('zoom_on')==zoom_on and
            state.get('reveal_on')==reveal_on and smoother.profile(state.get('profile'))==profile and (not zoom_on or state.get('zoom')==zoom)):
            log('These settings are already applied. '+state.get('campaign_summary',''));return
        required=sum(x['size'] for x in m['files'].values())*4+64*1024**2
        if shutil.disk_usage(root).free<required:raise ValueError('Insufficient disk space for the backup and write.')
        if fresh:
            identity=hashlib.sha256(json.dumps(m['files'],sort_keys=True).encode()).hexdigest()[:24]
            rel='baselines/'+identity;newbase=store/rel;newbase.mkdir(parents=True,exist_ok=True)
            log('Backing up the original files for this version…')
            for path in m['files']:
                p=newbase/path;p.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(root/path,p)
            verify(newbase,m['files']);verify(root,m['files']);base=newbase
            state={'base':rel,'hashes':{p:x['sha256'] for p,x in m['files'].items()},
                   'original_hashes':{p:x['sha256'] for p,x in m['files'].items()},
                   'zoom_on':False,'reveal_on':False,'zoom':zoom}
        else:
            # Adopt legacy 0.1 backups without touching current game files.
            state=dict(state)
            state.setdefault('base','original')
            state.setdefault('original_hashes',{p:x['sha256'] for p,x in m['files'].items()})
        verify(root,state['hashes']);verify(base,state['original_hashes'])
        stage,rollback=store/'stage',store/'rollback'
        for folder in (stage,rollback):
            if folder.exists():shutil.rmtree(folder)
            folder.mkdir()
        if restore:zoom_on=reveal_on=False
        log('Preparing changes…')
        idx=atlases=report=None
        try:
            if 'terrain_marks' in profile['options']:
                idx=catalog.Catalog(base/'_.index.bin')
                atlases,report=campaign_scan.discover(idx,base,root,log)
                report['index_sha256']=m['files']['_.index.bin']['sha256']
                report['selected_atlases']=sum(smoother.included(path,profile) for path in atlases)
            landmarks=bool(report and report['selected_atlases'])
            build(base,stage,m,a,zoom_on,reveal_on,zoom,landmarks)
            if smoother.active(profile):
                smoother.apply(base,root,stage,m,profile,log,idx,atlases,report)
            after={p:digest(stage/p) for p in m['files']}
            rollback_bytes=sum((root/path).stat().st_size for path in m['files'])
            if shutil.disk_usage(root).free < rollback_bytes:
                raise ValueError('Insufficient disk space for the rollback copy.')
            for path in m['files']:
                p=rollback/path;p.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(root/path,p)
            verify(rollback,state['hashes']);game_closed();verify(root,state['hashes'])
        except BaseException:
            shutil.rmtree(stage,ignore_errors=True)
            shutil.rmtree(rollback,ignore_errors=True)
            raise
        atomic_json(store/'journal.json',{'before':state['hashes'],'after':after,'old_state':state})
        try:
            log('Applying changes…')
            for path in [p for p in m['files'] if p!='_.index.bin']+['_.index.bin']:
                os.replace(stage/path,root/path)
            verify(root,after)
            state.update(hashes=after,zoom_on=zoom_on,reveal_on=reveal_on,zoom=zoom,profile=profile,profile_revision=revision)
            if report:
                state['campaign_summary']=campaign_scan.summary(report)
                state['campaign_report']=report
            else:
                state.pop('campaign_summary',None)
                state.pop('campaign_report',None)
            atomic_json(store/'state.json',state);(store/'journal.json').unlink()
        except BaseException:
            recover(root,store);raise
        shutil.rmtree(stage);shutil.rmtree(rollback)
        log('Original files restored.' if not (zoom_on or reveal_on or smoother.active(profile)) else
            ('Done. '+state.get('campaign_summary','You can start the game.')))
    finally:lock.close()
