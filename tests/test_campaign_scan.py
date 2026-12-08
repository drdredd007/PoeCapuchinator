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

    def test_fade_checks_sprite_capacity_during_discovery(self):
        index=FixtureIndex(self.data)
        with self.assertRaisesRegex(ValueError,'No verified landmark regions'):
            campaign_scan.discover(index,None,None,reviewed={},hide_explored=True)
        self.assertIn(self.sheet,campaign_scan.discover(index,None,None,reviewed={})[0])

    def test_room_actor_must_be_inside_a_specific_tagged_cell(self):
        text='version 31\n1\n"ritual_site"\nk 2 1 0\nk 1 1 1 0 n 0\n5 5 0 0 1 "visual.ao" "mapboss"'
        self.assertEqual(campaign_scan.room_evidence(text),({'ritual_site'},{('ritual_site','boss')}))
        self.assertEqual(campaign_scan.room_evidence(text.replace('5 5 0','67 5 0'))[1],set())
        self.assertEqual(campaign_scan.room_evidence(text.replace('ritual_site','forcedblank'))[1],set())
