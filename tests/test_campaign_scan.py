import struct
import unittest
from pathlib import Path
import sys
import shutil
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import campaign_scan
import terrain_marks
import catalog
import smoother
from test_auto import pack


class FixtureIndex:
    def __init__(self, resources):
        self.data=resources

    def paths(self):
        return iter(self.data)

    def records(self,paths,optional=()):
        return {p:(p,0,0,len(self.data[p])) for p in paths if p in self.data}

    def read(self,record,*args,limit=None):
        return self.data[record[0]][:limit]


class CampaignTests(unittest.TestCase):
    def test_badge_requires_boss_pin_and_passive_reward(self):
        body=bytearray()
        tail=bytearray(b'\xbb'*8)
        for key,description,icon in (
                ('boss','Grants Two Weapon Set Passive Skill Points','WorldMapContentBossDone'),
                ('lute','Grants Two Weapon Set Passive Skill Points','Act1/WorldMapContentUnaLuteDone'),
                ('spirit','Grants Maximum Spirit','WorldMapContentBossUpgradeDone')):
            row=bytearray(202)
            for offset,text in ((0,key),(48,description),(124,icon)):
                struct.pack_into('<Q',row,offset,len(tail))
                tail.extend((text+'\0').encode('utf-16le'))
            body.extend(row)
        data=struct.pack('<I',3)+body+tail
        self.assertEqual(campaign_scan.skill_boss_pins(data),{'boss'})
        extended=b''.join(body[pos:pos+202]+bytes(24) for pos in range(0,len(body),202))
        self.assertEqual(campaign_scan.skill_boss_pins(struct.pack('<I',3)+extended+tail),{'boss'})
        with self.assertRaises(ValueError):
            campaign_scan.skill_boss_pins(data[1:])

    def test_tools_mark_the_smithy_alongside_existing_roles(self):
        tag='blacksmith'
        model='metadata/terrain/gallows/act1/1_13/objects/renlystools'
        self.assertEqual(campaign_scan.actor_role(model),'quest')
        self.assertTrue(campaign_scan.room_feature('metadata/terrain/woods/village/blacksmith.tdt',tag,'quest'))
        room=f'version 36\n1\n"{tag}"\nk 2 1 0\nk 1 1 0 1 0 n\n8 12 0 0 1 "visual.ao" "{model}"'
        self.assertIn((tag,'quest'),campaign_scan.room_evidence(room)[1])
        self.data['metadata/terrain/gallows/act6/6_2/rooms/smith.arm']=room.encode('utf-16')
        # Use the same reviewed tile for both the exit and the new quest object.
        smith=self.tile.replace('a.tdt','blacksmith.tdt')
        tags=(tag+'\0').encode('utf-16le')
        self.data[smith]=struct.pack('<2I',15,len(tags)//2)+tags
        tst='metadata/terrain/gallows/act6/6_2/tiles.tst'
        self.data[tst]=self.data[tst].decode('utf-16').replace(self.tile,smith).encode('utf-16')
        names=self.sheet+'\0'+smith+'\0'
        entry=terrain_marks.ENTRY.pack(len(self.sheet)+1,3,64,0,0,0,64,64,0)
        self.data[self.mtp]=struct.pack('<4I',1,1,0,1)+entry+struct.pack('<I',len(names))+names.encode('utf-16le')
        groups,_=campaign_scan.discover(FixtureIndex(self.data),None,None,reviewed={self.sheet:{smith:[['exit'],8]}})
        self.assertEqual(groups[self.sheet]['tiles'][smith],[['exit','quest'],8])

    def setUp(self):
        self.tile='metadata/terrain/marble/a.tdt'
        self.wall='metadata/terrain/marble/bosswall.tdt'
        self.model='metadata/terrain/marble/a.tmd'
        self.sheet='minimap/future.dds'
        self.mtp='minimap/different_name.mtp'
        area='metadata/terrain/gallows/act6/6_2/'
        def tile(*strings):
            data=('\0'.join(strings)+'\0').encode('utf-16le')
            return struct.pack('<2I',15,len(data)//2)+data
        rows=[]
        names=self.sheet+'\0'
        for i,(name,turn) in enumerate(((self.tile,3),(self.wall,0))):
            rows.append(terrain_marks.ENTRY.pack(len(names),turn,64,0,0,i*64,i*64+64,64,0))
            names+=name+'\0'
        dds=bytearray(148+128*64)
        dds[:4]=b'DDS ';dds[84:88]=b'DX10'
        struct.pack_into('<2I',dds,12,64,128)
        struct.pack_into('<I',dds,28,1)
        struct.pack_into('<4I',dds,128,78,3,0,1)
        self.data={
            area+'tiles.tst':('\n'.join('"'+s+'"' for s in (self.tile,self.wall))).encode('utf-16'),
            self.tile:tile('art/moved.tgt',self.model,'area_transition'),
            self.wall:tile('art/decorative_bosswall.tgt','boss_wall'),
            self.model:'version 8\n1 2 0 1 0 "visual.ao" "" "" "Metadata/Chests/QuestChests/NewRelic"'.encode('utf-16'),
            self.mtp:struct.pack('<4I',1,1,0,2)+b''.join(rows)+struct.pack('<I',len(names))+names.encode('utf-16le'),
            self.sheet:bytes(dds),
        }

    def test_discovers_new_campaign_actor_and_rotation_without_reviewed_names(self):
        atlases,report=campaign_scan.discover(FixtureIndex(self.data),None,None,reviewed={})
        self.assertEqual(atlases,{self.sheet:{'index':self.mtp,'tiles':{self.tile:[['exit','quest'],8]}}})
        self.assertEqual(report['zones']['act6/6_2']['roles'],{'exit':1,'quest':1})
        self.assertEqual(report['tiles'],1)
        del self.data[self.model]
        _,updated=campaign_scan.discover(FixtureIndex(self.data),None,None,reviewed={})
        self.assertEqual(updated['roles'],{'exit':1})
        self.assertIn(self.model,updated['skipped']['missing_record'])

    def test_unknown_texture_stops_when_no_supported_atlases_remain(self):
        self.data[self.sheet]=bytes(148)
        with self.assertRaisesRegex(ValueError,'No verified landmark regions'):
            campaign_scan.discover(FixtureIndex(self.data),None,None,reviewed={})

    def test_quality_packs_use_independent_offsets_and_restore_sources(self):
        primary=FixtureIndex(dict(self.data))
        original=primary.data.pop(self.sheet)
        # 1.0 lists the atlas name in the primary directory, its record in the quality index.
        primary.paths=lambda: iter(self.data)
        primary.hash=lambda path: 100 if path==self.sheet else 101
        unrelated='minimap/unchanged.dds'
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/'original'
            stage=Path(temp)/'stage'
            for quality,prefix in (('High',b'high'),('Low',b'low')):
                name=(quality+'Q/Streaming/minimap_0').encode()
                bundle=root/(name.decode()+'.bundle.bin')
                bundle.parent.mkdir(parents=True)
                bundle.write_bytes(pack(prefix+original))
                raw=struct.pack('<2I',1,len(name))+name+struct.pack('<2I',len(prefix)+len(original),2)
                raw+=catalog.FILE.pack(100,0,len(prefix),len(original))+catalog.FILE.pack(101,0,0,len(prefix))
                (root/('_.index.'+quality.lower()+'.bin')).write_bytes(pack(raw))
            shutil.copytree(root,stage)
            groups,_=campaign_scan.discover(primary,root,root,reviewed={})
            atlas=groups[self.sheet]
            self.assertTrue(atlas['pack_only'])
            self.assertEqual(set(atlas['packs']),{'_.index.high.bin','_.index.low.bin'})
            icons={role:[(3,3,b'\xff'*16)] for role in ('quest','exit')}
            expected=terrain_marks.draw(self.sheet,original,self.data[self.mtp],icons,atlas['tiles'])
            self.assertNotEqual(original,expected)
            paths={self.sheet,unrelated}
            for table in catalog.texture_indexes(root,root,primary.hash):
                refs=table.records(paths)
                smoother.apply_texture_pack(table,{self.sheet},primary,primary.records([self.mtp]),groups,icons,root,root,stage,{})
                out=catalog.TextureIndex(stage/table.filename,table.filename.split('.')[2],primary.hash)
                new=out.records(paths)
                self.assertEqual(out.read(new[self.sheet],stage,stage),expected)
                self.assertEqual(new[unrelated],refs[unrelated])
                self.assertEqual(out.read(new[unrelated],stage,stage),table.read(refs[unrelated],root,root))
                self.assertEqual(table.read(refs[self.sheet],root,root),original)
            (root/'HighQ').rename(root/'removed')
            self.assertEqual([p.filename for p in catalog.texture_indexes(root,root,primary.hash)],['_.index.low.bin'])

    def test_reviewed_exit_tiles_require_matching_tag_and_animated_actor(self):
        actor='metadata/miscellaneousobjects/areatransition_animate_toggleable'
        text=f'version 36\n1\n"tower_exit"\nk 2 1 0\nk 1 1 1 0 n 0\n5 5 0 0 1 "visual.ao" "{actor}"'
        self.assertEqual(campaign_scan.room_evidence(text)[1],{('tower_exit','exit')})
        self.assertIsNone(campaign_scan.actor_role(actor+'_controller'))
        self.assertTrue(campaign_scan.room_feature('domeslookouttower_01.tdt','tower_exit','exit'))
        self.assertFalse(campaign_scan.room_feature('domeslookouttower_01.tdt','town','exit'))

    def test_room_actor_must_be_inside_a_specific_tagged_cell(self):
        text='version 31\n1\n"ritual_site"\nk 2 1 0\nk 1 1 1 0 n 0\n5 5 0 0 1 "visual.ao" "mapboss"'
        self.assertEqual(campaign_scan.room_evidence(text),({'ritual_site'},{('ritual_site','boss')}))
        self.assertEqual(campaign_scan.room_evidence(text.replace('5 5 0','67 5 0'))[1],set())
        self.assertEqual(campaign_scan.room_evidence(text.replace('ritual_site','forcedblank'))[1],set())
