"""Discover fixed campaign landmarks from the original client resource index."""
from collections import Counter, defaultdict
import re
import struct

import terrain_marks
import catalog


REVISION = 10
MAP_PINS = 'data/balance/mappins.datc64'
SILVERFIST_ICON = 'metadata/monsters/quadrilla/objects/bossroomminimapicon.ot'
NATIVE_REWARD_ICONS = {
    'G3_3_SilverbackSlain': ('act3/3_3', SILVERFIST_ICON, 'SilverbackBlackfistBossActive'),
    'G6_5_BossDone': ('act6/6_5', 'metadata/terrain/gallows/act6/6_5/objects/bossroomminimapicon.ot', 'G6_5_BossActive'),
}
# Only an encounter-specific terrain tile can carry a permanent reward badge.
# The pin's completion description is read from the installed English table.
SKILL_ARENAS = {
    'G1_11_CrowbellSlain': ('act1/1_11', 'woods/features_cairns/',
                            ('cairnbrecon','dolmendeazutan_01','dolmendeazutan_03')),
    'G2_4_1_KabalaSlain': ('act2/2_4','desert/buriedcity/features/',('queenkabalaroom_01',)),
    'G4_4_2_YamaBossSlain': ('act4/4_4_2','islands/tiles/coraldungeon/thickwall/coralsinkhole/arena/',('yamaarena_01',)),
    'G5_4_BossDone': ('act5/5_4','oriath/denofpleasure/features/',('den_pleasuredaddy_02',)),
    'G5_6_BossDone': ('act5/5_6','oriath/arena/feature/',('arenaarena_01',)),
    'P1_5_BossComplete': ('act4_interlude/part1/p1_5','interlude/part1/p1_5/',('holten_prison_bossroom',)),
    'P3_4_BossComplete': ('act4_interlude/part3/p3_4','interlude/part3/p3_4/',('cave_bossroom',)),
}
QUEST_ACTORS = {
    'metadata/terrain/gallows/act1/1_13/objects/renlystools',
    'metadata/terrain/gallows/act1/1_13_2/objects/blacksmithchest',
    'metadata/questobjects/four_act1/graveyardbitterguytrigger',
}
EXIT_TILE_NAMES = {
    'tower_exit': {'domeslookouttower_01.tdt','altgt_domeslookouttower_01.tdt'},
    'gatehouse_lower': {'town_gatehouse_lower_01.tdt'},
    'gatehouse_upper_right': {'town_gatehouse_upper_right_01.tdt'},
    'cathedral_heart': {'cathedralheart_01.tdt'},
    'large_wakeup_scene': {'large_wakeup_scene_01.tdt'},
}


def skill_boss_pins(data):
    count = struct.unpack_from('<I',data)[0] if len(data)>=4 else 0
    width = next((w for w in (202,226) if count and data[4+w*count:12+w*count]==b'\xbb'*8),None)
    if width is None:
        raise ValueError('Unknown MapPins layout')
    table_end = 4+width*count
    def field(row,offset):
        pos = table_end + struct.unpack_from('<Q',data,row+offset)[0]
        if not table_end+8<=pos<len(data):
            return ''
        end=pos
        while end+1<len(data) and data[end:end+2]!=b'\0\0':
            end+=2
        return data[pos:end].decode('utf-16le')
    pins=set()
    for row in range(4,table_end,width):
        if ('passive skill points' in field(row,48).lower()
                and field(row,124).startswith('WorldMapContentBoss')):
            pins.add(field(row,0))
    return pins


AREA = re.compile(r'^metadata/terrain/gallows/((?:act\d+(?:_interlude)?|interlude)/.+?)/')
TAG_ROLES = {
    'waypoint': 'waypoint', 'townportal': 'portal', 'timeportal': 'portal',
    'area_transition': 'exit', 'areatransition': 'exit', 'area_entrance': 'exit',
    'bossarena': 'boss', 'boss_arena': 'boss', 'mapboss': 'boss',
    'questaltar': 'quest', 'quest_altar': 'quest', 'questchest': 'quest',
}
QUOTED = re.compile(r'"([^"\r\n]*)"')
PLACED = re.compile(r'^(-?\d+(?:\.\d+)?) (-?\d+(?:\.\d+)?) [-.\d ]+ "')
CELL = re.compile(r'(?:^| )([a-z]+(?: -?\d+)*)')


def zone(path):
    match = AREA.match(path)
    if not match:
        return None
    parts = path.split('/')
    depth = 6 if parts[4].startswith('part') and 'interlude' in parts[3] else 5
    return '/'.join(parts[3:depth])


def resource_text(raw):
    if raw.startswith((b'\xff\xfe', b'\xfe\xff')):
        return raw.decode('utf-16')
    return raw.decode('utf-16le' if raw[1:2] == b'\0' else 'utf-8-sig')


def tile_strings(raw):
    if len(raw) < 8:
        raise ValueError('Missing tile header')
    version, units = struct.unpack_from('<II',raw)
    end = 8 + units * 2
    if version not in (14, 15) or units < 1 or end > len(raw) or raw[end-2:end] != b'\0\0':
        raise ValueError('Unsupported tile string table')
    return raw[8:end].decode('utf-16le').lower().split('\0')[:-1]


def actor_role(name):
    if name in QUEST_ACTORS:
        return 'quest'
    if name.startswith('metadata/monsters/') and name.endswith('/bossroomminimapicon'):
        return 'boss'
    if name.startswith('metadata/chests/questchests/') and not name.endswith(('spawner','trigger','controller')):
        return 'quest'
    if name.startswith('metadata/questobjects/') and (name.endswith(('/treeofsoulsroots','/watergoddess_fire')) or
            re.search(r'(altar|questchest|questitem|questshrine)\d*$',name)):
        return 'quest'
    if name in ('metadata/miscellaneousobjects/waypoint','metadata/miscellaneousobjects/waypoint_longactivationradius'):
        return 'waypoint'
    if name == 'metadata/miscellaneousobjects/townportal' or name.endswith('/objects/timeportal'):
        return 'portal'
    if re.fullmatch(r'(?:force:)?mapboss\d*',name):
        return 'boss'
    if re.fullmatch(r'entrance\d*',name) or name in ('metadata/miscellaneousobjects/areatransition',
                                                     'metadata/miscellaneousobjects/areatransition_animate',
                                                     'metadata/miscellaneousobjects/areatransition_animate_toggleable',
                                                     'metadata/miscellaneousobjects/shipropeladdertransition'):
        return 'exit'
    return None


def tagged_role(tile,tag):
    leaf=tile.rsplit('/',1)[-1][:-4]
    if any(token in leaf for token in ('thickwall','pillarbase','pillartall','cliffborder','bannister','bosswall')):
        return None
    if ('boss' in tag or 'arena' in tag) and re.search(r'entrance|stairs|exit|transition',leaf):
        return None
    if tag in TAG_ROLES:
        return TAG_ROLES[tag]
    # Generic tags such as "entrance" also appear on decorative pieces.
    # Require the tile itself to name the same feature.
    stem=re.sub(r'[_-]?\d+$','',tile.rsplit('/',1)[-1][:-4]).replace('_','')
    name=tag.replace('_','')
    if (re.search(r'(entrance|exit|transition)(up|down)?$',name) and
        re.search(r'(entrance|exit|transition)(up|down)?$',stem)):
        return 'exit'
    if (re.search(r'(boss\d*|arena|bossroom|bossarena|bossarenacore)$',name) and
        re.search(r'(boss|bossroom|arena)$',stem)):
        return 'boss'
    if re.search(r'(quest\d*|questaltar|sacrificialaltar|sacrificealtar|ritualsite|bitteraltar)$',stem):
        if re.search(r'(quest\d*|sacrifice|ritualsite|bitteraltar|questaltar)$',name):
            return 'quest'
    return None


def room_tags(lines,count):
    defs = [s.strip('" ') for s in lines[2:2+count]]
    tags = {s for s in defs if re.fullmatch(r'[a-z][a-z0-9_]{2,}', s) and
            not re.fullmatch(r'forced.*|blank.*|empty.*|door|stairs.*|nospawner|center|centre|pillar.*|none|ruin|floor|wall|rock|deco.*',s)}
    return defs,tags


def room_feature(tile,tag,kind):
    # A room entrance may lead to another cell of the same room. Generic
    # walls, clean floors and arena sections cannot locate a campaign exit.
    cues={'exit':r'entrance|areatransition|area_transition|exit',
          'boss':r'boss|arena', 'waypoint':r'waypoint',
          'portal':r'portal|time_door|timedoor',
          'quest':r'quest|altar|yurt|ritual|shrine|sacrifice|lute|blacksmith'}
    leaf=tile.rsplit('/',1)[-1]
    if re.search(r'wall|pillar|cliffborder|courtyard_side|bannister|_closed|_blank',leaf):
        return False
    if kind=='exit':
        # Called only for a tag whose every room use placed an exit in this
        # exact cell. Dream entrances also use tags like pathtransition or bridge_mid.
        return leaf in EXIT_TILE_NAMES.get(tag,()) or bool(re.search(r'entrance|transition|exit',leaf))
    return bool(re.search(cues[kind],tag) and re.search(cues[kind],leaf))


def room_evidence(text):
    """Resolve placed objects to their single occupied terrain cell (v31/v36)."""
    lines = text.lower().splitlines()
    if len(lines) < 3 or lines[0].strip() not in ('version 31','version 36') or not lines[1].isdigit():
        raise ValueError('Unsupported room layout')
    count = int(lines[1])
    if count > len(lines)-2:
        raise ValueError('Incomplete room definitions')
    defs,tags = room_tags(lines,count)
    actors = []
    for line in lines[2+count:]:
        coord = PLACED.match(line)
        if coord:
            names = QUOTED.findall(line)
            role = actor_role(names[1] if len(names)>1 and names[1] else names[0])
            if role:
                actors.append((float(coord[1])/23,float(coord[2])/23,role))
    if not actors or not tags:
        return tags, set()
    start = next((i for i in range(2+count,len(lines)) if re.match(r'^k \d+ \d+ ',lines[i])),None)
    if start is None:
        return tags, set()
    width,height = map(int,lines[start].split()[1:3])
    row = next((i for i in range(start+1,len(lines)) if lines[i].startswith(('k ','f ','s ','n ')) and
                len(CELL.findall(lines[i]))==width),None)
    if row is None or height==0 or row+height>len(lines):
        return tags, set()
    cells = []
    for y,line in enumerate(lines[row:row+height]):
        fields = CELL.findall(line)
        if len(fields)!=width:
            return tags, set()
        for x,field in enumerate(fields):
            if field.startswith('k '):
                nums = [int(v) for v in field.split()[1:]]
                if len(nums)<4:
                    return tags, set()
                sx,sy,tag = nums[0],nums[1],nums[-2]
                if 0<tag<=len(defs):
                    cells.append((x,y,x+sx,y+sy,defs[tag-1]))
    found = set()
    for x,y,role in actors:
        matches = [t for l,top,r,b,t in cells if l<=x<r and top<=y<b]
        if len(matches)==1 and matches[0] in tags:
            found.add((matches[0],role))
    return tags,found


def discover(index, base, live, log=lambda s:None, reviewed=None):
    paths = {p for p in index.paths() if p.endswith(('.tdt','.tst','.tmd','.arm','.mtp','.dds'))}
    cache = {}
    skipped = defaultdict(list)

    def resources(names):
        names = set(names)
        if not names:
            return
        refs = index.records(names,optional=names)
        skipped['missing_record'].extend(sorted(names-refs.keys()))
        for path,ref in sorted(refs.items(), key=lambda item:item[1][1:3]):
            yield path,index.read(ref,base,live,cache)

    log('Reading campaign tile sets…')
    zones = defaultdict(set)
    for p,raw in resources(p for p in paths if p.endswith('.tst') and zone(p)):
        area = zone(p)
        try:
            tiles = {t for t in QUOTED.findall(resource_text(raw).lower()) if t.endswith('.tdt')}
        except UnicodeError:
            tiles = set()
        zones[area].update(tiles)
        if not tiles:
            skipped['unreadable_tile_set'].append(p)
    if not any(zones.values()):
        raise ValueError('No supported campaign tile sets found in this build.')
    tiles = set.union(*zones.values())
    reviewed = terrain_marks.ATLASES if reviewed is None else reviewed
    known = {t:kinds for group in reviewed.values() for t,(kinds,_) in group.items()}
    roles = defaultdict(set)
    # A shipped TST and MTP can reference a reviewed tile without a standalone TDT record.
    for tile in tiles & known.keys():
        roles[tile].update(known[tile])
    tag_tiles = defaultdict(set)
    models = defaultdict(set)
    for tile,raw in resources(tiles):
        try:
            strings = tile_strings(raw)
        except ValueError:
            skipped['unsupported_tile'].append(tile)
            continue
        for value in strings:
            if value.endswith('.tmd'):
                models[value].add(tile)
            elif re.fullmatch(r'[a-z][a-z0-9_]{2,}',value):
                tag_tiles[value].add(tile)
                kind=tagged_role(tile,value)
                if kind and tile not in known:
                    roles[tile].add(kind)
    log('Matching placed quest objects, transitions and arenas…')
    for p,raw in resources(models):
        try:
            lines = resource_text(raw).lower().splitlines()
        except UnicodeError:
            lines = []
        if not lines or lines[0].strip()!='version 8':
            skipped['unsupported_object_layout'].append(p)
            continue
        kinds = set()
        for line in lines[1:]:
            if PLACED.match(line):
                names = QUOTED.findall(line)
                if len(names)==4:
                    kind = actor_role(names[-1])
                    if kind:
                        kinds.add(kind)
                    elif names[-1].startswith('metadata/questobjects/'):
                        skipped['unclassified_quest_actor'].append(names[-1])
        for tile in models[p]:
            roles[tile].update(kinds)
    uses, proofs = Counter(), Counter()
    unreadable_rooms = set()
    for p,raw in resources(p for p in paths if p.endswith('.arm') and zone(p) in zones):
        try:
            text = resource_text(raw)
            tags, evidence = room_evidence(text)
        except ValueError:
            skipped['unsupported_room'].append(p)
            # An older room can still declare the tags it uses. Count these
            # uses without inferring any actor positions from its grid.
            try:
                lines=resource_text(raw).lower().splitlines()
                count=int(lines[1])
                if not 0<=count<=len(lines)-2 or not all(re.fullmatch(r'"[^"]+"',s) for s in lines[2:2+count]):
                    raise ValueError()
                _,tags=room_tags(lines,count)
                evidence=set()
            except (ValueError,IndexError):
                unreadable_rooms.add(zone(p))
                continue
        area = zone(p)
        uses.update((area,tag) for tag in tags)
        proofs.update((area,tag,kind) for tag,kind in evidence)
    room_tiles=defaultdict(set)
    for (area,tag,kind),count in proofs.items():
        if area not in unreadable_rooms and count==uses[area,tag]:
            for tile in tag_tiles[tag] & zones[area]:
                graveyard_object = (area=='act1/1_7' and kind=='quest' and (tag,tile) in {
                    ('arena','metadata/terrain/woods/graveyard/feature/graveyardarena.tdt'),
                    ('grimtangle','metadata/terrain/woods/graveyard/feature/graveyardtogrimtangle_transition_01.tdt')})
                if graveyard_object or room_feature(tile,tag,kind):
                    room_tiles[tile,kind].add(area)
    for (tile,kind),areas in room_tiles.items():
        if all(area in areas for area,group in zones.items() if tile in group):
            roles[tile].add(kind)
    pins=set()
    for _,raw in resources([MAP_PINS]):
        try:
            pins=skill_boss_pins(raw)
        except ValueError as exc:
            skipped['unreadable_reward_table'].append(str(exc))
    for pin,(area,folder,stems) in SKILL_ARENAS.items():
        if pin not in pins:
            continue
        for stem in stems:
            tile='metadata/terrain/'+folder+stem+'.tdt'
            if {z for z,group in zones.items() if tile in group}=={area}:
                roles[tile].discard('boss')
                roles[tile].add('boss_skill')
    candidates = {t:sorted(k) for t,k in roles.items() if k}
    log('Validating landmark rotations and atlas regions…')
    sheets = {p for p in paths if p.startswith('minimap/') and p.endswith('.dds')}
    atlas_refs = index.records(sheets,optional=sheets)
    packs=catalog.texture_indexes(base,live,getattr(index,'hash',None))
    pack_refs=[(pack,pack.records(sheets,optional=sheets)) for pack in packs]
    atlases = {}
    multiple = set()
    for p,raw in resources(p for p in paths if p.startswith('minimap/') and p.endswith('.mtp')):
        try:
            atlas, rows = terrain_marks.atlas_index(raw,p)
            if not any(row[0] in candidates for row in rows):
                continue
            sources=[(pack,refs[atlas]) for pack,refs in pack_refs if atlas in refs]
            if atlas in atlas_refs:
                sources.insert(0,(index,atlas_refs[atlas]))
            if not sources:
                raise ValueError('Missing indexed DDS')
            sizes={terrain_marks.dimensions(atlas,table.read(ref,base,live,cache,limit=148),ref[3])
                   for table,ref in sources}
            if len(sizes)!=1:
                raise ValueError('Different atlas sizes in installed quality packs')
            w,h=sizes.pop()
            targets = {}
            for t,turn,_,_,top,left,right,bottom,_ in rows:
                if t in candidates and right<=w and bottom<=h:
                    if turn>3:
                        raise ValueError('Unsupported rotation')
                    targets.setdefault(t,[candidates[t],0])[1] |= 1<<turn
            if not targets:
                continue
            list(terrain_marks.placements(atlas,raw,w,h,targets))
            if atlas in atlases or atlas in multiple:
                multiple.add(atlas)
                atlases.pop(atlas,None)
                raise ValueError('Multiple indices for atlas')
            atlases[atlas] = {'index':p,'tiles':targets}
            if sources[0][0] is not index:
                atlases[atlas]['pack_only']=True
            if any(table is not index for table,_ in sources):
                atlases[atlas]['packs']=[table.filename for table,_ in sources if table is not index]
        except ValueError as exc:
            skipped['unsupported_atlas'].append(f'{p} ({exc})')
    marked = {t for group in atlases.values() for t in group['tiles']}
    if not marked:
        raise ValueError('No verified landmark regions in this build. Game files were not changed.')
    by_zone = {}
    for area,group in sorted(zones.items()):
        used = group & marked
        by_zone[area] = {'tiles':len(used),'roles':dict(Counter(k for t in used for k in candidates[t])),
                         'unmapped_candidates':sorted((group & candidates.keys())-marked)}
    native_icons=[]
    for pin,(area,path,name) in NATIVE_REWARD_ICONS.items():
        if pin in pins and area in zones:
            for _,raw in resources([path]):
                if re.search(r'^\s*icon\s*=\s*"'+re.escape(name)+r'"\s*$',resource_text(raw),re.M):
                    native_icons.append(name)
    report = {'scanner_revision':REVISION,'atlases':len(atlases),'tiles':len(marked),
              'skill_boss_pins':sorted(pins),
              'native_skill_boss_icons':native_icons,
              'zones':by_zone,'skipped':{key:sorted(set(items)) for key,items in skipped.items() if items},
              'roles':dict(Counter(k for t in marked for k in candidates[t]))}
    return atlases,report


def summary(report):
    zones = report['zones']
    covered = sum(bool(v['tiles']) for v in zones.values())
    return f"Campaign map: {report['tiles']} tiles, {report['atlases']} atlases, {covered}/{len(zones)} zones."
