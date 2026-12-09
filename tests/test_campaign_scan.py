import struct
import unittest
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import campaign_scan
import terrain_marks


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

    def test_room_actor_must_be_inside_a_specific_tagged_cell(self):
        text='version 31\n1\n"ritual_site"\nk 2 1 0\nk 1 1 1 0 n 0\n5 5 0 0 1 "visual.ao" "mapboss"'
        self.assertEqual(campaign_scan.room_evidence(text),({'ritual_site'},{('ritual_site','boss')}))
        self.assertEqual(campaign_scan.room_evidence(text.replace('5 5 0','67 5 0'))[1],set())
        self.assertEqual(campaign_scan.room_evidence(text.replace('ritual_site','forcedblank'))[1],set())
