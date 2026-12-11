import hashlib,json,os,struct,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import engine,reader,settings

SAMPLES={
 'camera':b'\xff\xfe'+('version 3\r\nextends "nothing"\r\nclient\r\n{\r\n\tBuffOrbs\r\n\t{\r\n\t}\r\n}\r\n').encode('utf-16-le'),
 'visibility':b'float4 RenderVisibility(const PS_INPUT input) {\nfloat4 res_color;\n\tif(visibility_walkable_revealed > 0.5f) {}\nreturn res_color;\n}\n',
 'blending':b'float4 BlendMinimap(const PS_INPUT input) {\nfloat4 walkable_color = float4(1.0f, 1.0f, 1.0f, 0.01f);\nfloat4 walkability_map_color = lerp(walkable_color, float4(0.5f, 0.5f, 1.0f, 0.5f), walkable_to_edge_ratio);\n}\n'
}

def pack(raw):
 chunks=[b'\xcc\x0a'+raw[i:i+262144] for i in range(0,len(raw),262144)]
 n=len(chunks);size=sum(map(len,chunks))
 return struct.pack('<15I',len(raw),size,48+4*n,9,1,len(raw),0,size,0,n,262144,0,0,0,0)+struct.pack('<'+'I'*n,*map(len,chunks))+b''.join(chunks)

def fixture(root,version=1,bad=False):
 # Changes names, ordering, offsets, grouping, seed, and harmless resource whitespace.
 names=['packs/shared'] if version==1 else ['new/camera','new/maps']
 bodies=[bytearray(b'padding-version-'+str(version).encode()) for _ in names];records=[]
 seed=0x1337b33f+version
 for key in (['camera','visibility','blending'] if version==1 else ['blending','camera','visibility']):
  bi=0 if version==1 or key=='camera' else 1
  b=SAMPLES[key]
  if version>1 and key!='camera':b=b.replace(b'\n',b'\r\n').replace(b'float4 ',b'float4  ')
  if bad and key=='visibility':b=b.replace(b'visibility_walkable_revealed',b'new_visibility_api')
  off=len(bodies[bi]);bodies[bi].extend(b);records.append((reader.murmur(reader.TARGETS[key],seed),bi,off,len(b)))
 records.append((reader.murmur(reader.POE2_ICON_TABLE,seed),0,0,1))
 index=bytearray(struct.pack('<I',len(names)))
 for name,raw in zip(names,bodies):
  b=name.encode();index+=struct.pack('<I',len(b))+b+struct.pack('<I',len(raw))
  p=root/(name+'.bundle.bin');p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(pack(raw))
 index+=struct.pack('<I',len(records))
 for rec in records:index+=struct.pack('<QIII',*rec)
 index+=struct.pack('<IQIII',1,reader.murmur('',seed),0,0,0)+b'\0'*8
 (root/'_.index.bin').write_bytes(pack(index))
 return {str(p.relative_to(root)):engine.digest(p) for p in root.rglob('*.bundle.bin')}|{'_.index.bin':engine.digest(root/'_.index.bin')}

class AutoTests(unittest.TestCase):
 def test_append_reuses_aligned_blocks_and_preserves_partial_edges(self):
  from bundle_append import BundleAppend
  block=262144
  source_data=bytes(range(256))*4096
  source=self.root/'source.bundle.bin'
  source.write_bytes(pack(source_data))
  target=self.root/'target.bundle.bin'
  prefix=b'prefix'*50000
  target.write_bytes(pack(prefix))
  original=source_data[37:-29]
  edited=bytearray(original)
  edited[2*block:2*block+4]=b'edit'
  with BundleAppend(target) as writer:
   offset=writer.add(edited,original,reader.Bundle(source),37)
   tail=writer.add(b'end')
   writer.finish()
  raw=reader.Bundle(target).read()
  self.assertEqual(raw[:len(prefix)],prefix)
  self.assertEqual(offset%block,37)
  self.assertEqual(raw[offset:tail],edited)
  self.assertEqual(raw[tail:],b'end')
 def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.original=fixture(self.root)
 def tearDown(self):self.tmp.cleanup()
 def test_discovery_and_shared_bundle_roundtrip(self):
  m,a=reader.prepare(self.root);self.assertEqual(len(m['files']),2)
  original=reader.Bundle(self.root/'packs/shared.bundle.bin').read()
  engine.operate(self.root,True,True,1.7)
  raw=reader.Bundle(self.root/'packs/shared.bundle.bin').read();self.assertEqual(raw[:len(original)],original)
  m2,a2=reader.prepare(self.root)
  self.assertIn(b'0.18f',a2['visibility-original.bin'])
  self.assertIn('1.700',a2['camera-original.bin'].decode('utf-16'))
  self.assertIn(b'12.0f',a2['blending-original.bin'])
  # Idempotent application must not touch the index.
  stamp=(self.root/'_.index.bin').stat().st_mtime_ns
  engine.operate(self.root,True,True,1.7);self.assertEqual((self.root/'_.index.bin').stat().st_mtime_ns,stamp)
  engine.operate(self.root,False,True,1.6);_,a3=reader.prepare(self.root)
  self.assertEqual(a3['camera-original.bin'],SAMPLES['camera'])
  engine.operate(self.root,restore=True);engine.verify(self.root,self.original)
 def test_new_version_auto_baseline_and_restore(self):
  engine.operate(self.root,True,True,1.6)
  current=fixture(self.root,2)
  engine.operate(self.root,True,True,1.8)
  _,a=reader.prepare(self.root);self.assertIn('1.800',a['camera-original.bin'].decode('utf-16'))
  engine.operate(self.root,restore=True);engine.verify(self.root,current)
  self.assertEqual(len(list((self.root/engine.STORE/'baselines').iterdir())),2)
 def test_incompatible_update_no_game_writes(self):
  engine.operate(self.root,True,True,1.6);current=fixture(self.root,2,bad=True)
  with self.assertRaises(ValueError):engine.operate(self.root,True,True,1.6)
  engine.verify(self.root,current)
 def test_steam_update_cannot_adopt_still_modified_texture_pack(self):
  engine.operate(self.root,True,True)
  store=self.root/engine.STORE
  state=engine.read_state(store)
  rel='_.index.high.bin'
  (self.root/rel).write_bytes(b'old patched side index')
  state['original_hashes'][rel]=hashlib.sha256(b'old untouched side index').hexdigest()
  state['hashes'][rel]=engine.digest(self.root/rel)
  engine.atomic_json(store/'state.json',state)
  current=fixture(self.root,2)
  with self.assertRaisesRegex(ValueError,'previously modified texture pack'):
   engine.operate(self.root,True,True)
  engine.verify(self.root,current|{rel:state['hashes'][rel]})
  self.assertEqual(engine.read_state(store),state)
 def test_refuse_stale_restore(self):
  engine.operate(self.root,True,True,1.6);current=fixture(self.root,2)
  with self.assertRaises(ValueError):engine.operate(self.root,restore=True)
  engine.verify(self.root,current)
 def test_partial_update_refused(self):
  engine.operate(self.root,True,True,1.6)
  p=self.root/'packs/shared.bundle.bin';p.write_bytes(p.read_bytes()+b'x')
  before={r:engine.digest(self.root/r) for r in self.original}
  with self.assertRaises(ValueError):engine.operate(self.root,True,True,1.6)
  engine.verify(self.root,before)
 def test_rollback(self):
  real=engine.os.replace;fired=False
  def fail(src,dst):
   nonlocal fired
   if not fired and '/stage/' in Path(src).as_posix() and str(dst).endswith('_.index.bin'):
    fired=True;raise OSError('test write failure')
   return real(src,dst)
  engine.os.replace=fail
  try:
   with self.assertRaises(OSError):engine.operate(self.root,True,True,1.6)
  finally:engine.os.replace=real
  self.assertTrue(fired);engine.verify(self.root,self.original)
 def test_interrupted_transaction_recovers(self):
  class PowerLoss(BaseException):pass
  real_replace,real_recover=engine.os.replace,engine.recover;fired=False
  def cut(src,dst):
   nonlocal fired
   if not fired and '/stage/' in Path(src).as_posix():
    real_replace(src,dst);fired=True;raise PowerLoss()
   return real_replace(src,dst)
  def defer(*args,**kwargs):
   if fired:raise PowerLoss()
   return real_recover(*args,**kwargs)
  engine.os.replace=cut;engine.recover=defer
  try:
   with self.assertRaises(PowerLoss):engine.operate(self.root,True,True,1.6)
  finally:engine.os.replace=real_replace;engine.recover=real_recover
  self.assertTrue((self.root/engine.STORE/'journal.json').exists())
  engine.operate(self.root,restore=True);engine.verify(self.root,self.original)
 def test_legacy_backup_migration(self):
  engine.operate(self.root,True,True,1.6)
  store=self.root/engine.STORE;state=json.loads((store/'state.json').read_text())
  (store/state['base']).rename(store/'original');state.pop('base');state.pop('original_hashes')
  engine.atomic_json(store/'state.json',state)
  engine.operate(self.root,True,False,1.9);engine.operate(self.root,restore=True);engine.verify(self.root,self.original)
 def test_existing_marker_profile_rebuilds_once(self):
  from unittest.mock import patch
  profile=engine.smoother.profile({'options':['chests']})
  statepath=self.root/engine.STORE/'state.json'
  with patch.object(engine.smoother,'apply') as render:
   engine.operate(self.root,False,True,profile=profile)
   old=json.loads(statepath.read_text());old.pop('profile_revision');engine.atomic_json(statepath,old)
   render.reset_mock()
   engine.operate(self.root,False,True,profile=profile)
   self.assertEqual(json.loads(statepath.read_text())['profile_revision'],3)
   engine.operate(self.root,False,True,profile=profile)
   render.assert_called_once()
  engine.operate(self.root,restore=True);engine.verify(self.root,self.original)
 def test_first_game_index_is_rejected_before_writing(self):
  raw=bytearray(reader.Bundle(self.root/'_.index.bin').read())
  old=struct.pack('<Q',reader.murmur(reader.POE2_ICON_TABLE,0x1337b340))
  self.assertEqual(raw.count(old),1)
  (self.root/'_.index.bin').write_bytes(pack(raw.replace(old,struct.pack('<Q',reader.murmur('data/minimapicons.datc64',0x1337b340)))))
  before={k:engine.digest(self.root/k) for k in self.original}
  with self.assertRaisesRegex(ValueError,'Path of Exile 2'):engine.operate(self.root,False,True)
  engine.verify(self.root,before)
 def test_legacy_retired_only_selection_is_rebuilt(self):
  engine.operate(self.root,False,True)
  store=self.root/engine.STORE
  state=engine.read_state(store);state['profile']['options']=['quests'];engine.atomic_json(store/'state.json',state)
  engine.operate(self.root,False,True,profile={'options':['quests']})
  self.assertEqual(engine.read_state(store)['profile']['options'],[])
 def test_bad_index_path(self):
  raw=bytearray(reader.Bundle(self.root/'_.index.bin').read());raw[8:20]=b'../outside/x'
  (self.root/'_.index.bin').write_bytes(pack(raw))
  with self.assertRaises(ValueError):reader.prepare(self.root)
 def test_preferences_roundtrip(self):
  p=self.root/'settings.json';d=settings.defaults();d.update(folder='D:/Steam Library/Path of Exile 2/Bundles2',auto_apply=True,zoom=1.8)
  settings.save(d,p);self.assertEqual(settings.load(p),d)
  p.write_text('broken');self.assertEqual(settings.load(p),settings.defaults())

if __name__=='__main__':unittest.main(verbosity=2)
