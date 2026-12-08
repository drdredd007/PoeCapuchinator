"""Optional readback test against copies of the reference Steam resources. Usage: py tests/verify_steam.py GAME --work TEMP_DIR."""
from pathlib import Path
import argparse, base64, hashlib, json, shutil, sys, tempfile, time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import engine,reader,smoother,catalog,profile_tools
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('game',type=Path)
parser.add_argument('--work',type=Path,default=Path(tempfile.gettempdir()))
args=parser.parse_args()
work=args.work
live=args.game
live,base=profile_tools.original(live)
m,a=reader.prepare(base)
opt={'include':[], 'options':list(smoother.OPTIONS),'colors':{'Monsters':'#d99e13'}}
paths=['metadata/effects/spells/vaal_skills/lightning_arrow/vaal_lightning_arrow.ao','metadata/monsters/zombies/upperprison/prisonzombie2.ao','metadata/environmentsettings/gallows/leagues/delirium_vastirioutskirts.env','metadata/chests/chest.ot','metadata/monsters/monster.ot','shaders/bloomcutoff.hlsl','metadata/terrain/worldmaps/maps/doodads/pins/vfx/fx/pathripple/expedition_pulse.pet','metadata/terrain/worldmaps/maps/doodads/pins/vfx/epks/pathripple/pinripple_abyss.epk','data/statdescriptions/map_stat_descriptions.csd','metadata/terrain/worldmaps/maps/doodads/pins/vfx/fx/egm_deliriumfogplacement/mat/idle/floaty_shards_r.mat','metadata/characters/character.ao']
paths[10:10]=[smoother.ICONS,'metadata/terrain/worldmaps/maps/doodads/pins/vfx/mat/revealping/expedition/upbeam_r.mat',
              smoother.icon_atlas.PATH,*smoother.MARKER_TARGETS]
opt['marker_icon']='QuestObject'
p=smoother.profile(opt);p['icons']={'3,5':base64.b64encode(bytes((0,255,0,255))*4096).decode()};p['include']=paths[:-1];ci=catalog.Catalog(base/'_.index.bin')
refs=ci.records(set(paths)|set(smoother.EMPTY.values()))
custom=paths[-1];cb=ci.read(refs[custom],base,live)
p['edits'][custom]={'sha256':hashlib.sha256(cb).hexdigest(),'text':smoother.text_codec(cb)[0]+'\n// PoE2View test\n'}
p=smoother.profile(p)
start=time.monotonic()
def log(t):print(round(time.monotonic()-start,1),t,flush=True)
files=set(m['files'])|{ci.bundles[r[1]][0] for r in refs.values()}
with tempfile.TemporaryDirectory(dir=work,prefix='test-install-') as td:
 dest=Path(td)/'Bundles2';dest.mkdir()
 for rel in files:
    source=(base/rel) if (base/rel).is_file() else live/rel
    target=dest/rel;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source,target)
 before={rel:reader.digest(dest/rel) for rel in files}
 engine.operate(dest,False,True,log=log,profile=p)
 after=catalog.Catalog(dest/'_.index.bin');out=after.records(set(paths))
 changes={}
 for path in paths:
    data=after.read(out[path],dest,dest);old=ci.read(refs[path],base,live)
    kind=smoother.action(path,set(p['options']))
    if path==smoother.icon_atlas.PATH:kind='atlas_image'
    if path in p['edits']:kind='custom'
    if path in smoother.COLOR_FILES:kind='colors'
    if kind in smoother.EMPTY.values(): expected=ci.read(refs[kind],base,live)
    else:expected=smoother.transform(path,kind,old,p)
    assert data==expected,path
    changes[path]=data!=old
 print('readback',json.dumps(changes),flush=True)
 assert all(changes[name] for name in smoother.MARKER_TARGETS),changes
 assert not changes['metadata/chests/chest.ot'] and not changes['metadata/monsters/monster.ot']
 assert sum(changes.values())>=9,changes
 assert b'217,158,19' in (smoother.text_codec(after.read(out[paths[8]],dest,dest))[0]).encode(), 'color markup'
 stamp=(dest/'_.index.bin').stat().st_mtime_ns
 engine.operate(dest,False,True,log=log,profile=p);assert (dest/'_.index.bin').stat().st_mtime_ns==stamp
 engine.operate(dest,restore=True,log=log)
 assert all(reader.digest(dest/rel)==h for rel,h in before.items())
 print('RESTORED',len(files),'FILES')

