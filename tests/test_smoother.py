import hashlib
import json
import struct
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import client_options
import profile_tools
import smoother


class ProfileTests(unittest.TestCase):
    def test_old_fade_profile_imports_as_permanent_markers(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'profile.json'
            path.write_text(json.dumps({'format':'poe2-view-profile-3','game':'poe2',
                'profile':{'options':['terrain_marks'],'hide_explored_landmarks':True}}))
            p=profile_tools.read_profile(path)
            self.assertEqual(p['options'],['terrain_marks'])
            self.assertNotIn('hide_explored_landmarks',p)
            self.assertGreater(smoother.profile_revision(p),8)

    def test_terrain_marks_use_named_regions_only(self):
        import terrain_marks
        atlas = 'minimap/test.dds'
        name = 'metadata/terrain/exit.tdt'
        names = (atlas+'\0'+name+'\0').encode('utf-16le')
        rows = [terrain_marks.ENTRY.pack(len(atlas)+1, i, 64, 2, 0, i*64, i*64+64, 64, 0)
                for i in range(4)]
        mtp = struct.pack('<4I',1,1,0,4)+b''.join(rows)+struct.pack('<I',len(names)//2)+names
        header = bytearray(148)
        header[:4] = b'DDS '
        header[84:88] = b'DX10'
        struct.pack_into('<2I',header,12,64,256)
        struct.pack_into('<I',header,28,1)
        struct.pack_into('<4I',header,128,78,3,0,1)
        original = bytes(header)+bytes(64*256)
        glyph = b'\xff\xff' + bytes(14)
        icons = {'exit':[(3,3,glyph)]}
        with patch.dict(terrain_marks.ATLASES,{atlas:{name:[['exit'],15]}},clear=True):
            result = terrain_marks.draw(atlas,original,mtp,icons)
            self.assertEqual(result[:148],original[:148])
            for i in range(4):
                center = 148+16*(8*64+i*16+8)
                self.assertEqual(result[center:center+2],b'\xff\xff')
                corner = 148+16*i*16
                self.assertEqual(result[corner:corner+16],original[corner:corner+16])
            with self.assertRaises(ValueError):
                terrain_marks.draw(atlas,original,mtp[:-2],icons)
            p = smoother.profile({'options':['terrain_marks']})
            self.assertEqual(smoother.classify(None,p),{atlas:'terrain_marks'})
            self.assertEqual(smoother.classify(None,{**p,'exclude':[atlas]}),{})
        self.assertEqual(smoother.profile({'options':['poi_fog']})['options'],[])

    def test_distance_only_changes_entrance(self):
        names=['Portal','Entrance','EntrancePortal']
        body=bytearray(42*len(names))
        strings=bytearray(b'\xbb'*8)
        for i,name in enumerate(names):
            struct.pack_into('<Q',body,i*42,len(strings))
            struct.pack_into('<i',body,i*42+18,250)
            strings.extend(name.encode('utf-16-le')+b'\0\0')
        data=struct.pack('<I',len(names))+body+strings
        p=smoother.profile({'options':['icon_range'],'pointer_distance':1000,'entrance_only':True})
        out=smoother.transform(smoother.ICONS,'icon_range',data,p)
        expected=bytearray(data)
        struct.pack_into('<i',expected,4+42+18,1000)
        self.assertEqual(out,expected)
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'profile.json';profile_tools.save_profile(path,p)
            self.assertEqual(profile_tools.read_profile(path),p)
            self.assertEqual(json.loads(path.read_bytes())['format'],'poe2-view-profile-2')
        with self.assertRaisesRegex(ValueError,'Entrance'):
            smoother.transform(smoother.ICONS,'icon_range',data.replace('Entrance'.encode('utf-16-le'),'NoTarget'.encode('utf-16-le')),p)
        old=smoother.profile({'options':['icon_range'],'pointer_distance':600})
        all_rows=smoother.transform(smoother.ICONS,'icon_range',data,old)
        self.assertTrue(all(struct.unpack_from('<i',all_rows,row+18)[0]==600 for row,_ in smoother.icon_rows(data)))

    def test_profile_roundtrip_and_selection(self):
        p=smoother.profile({'options':['particles','monsters'],'include':['spells/*'],'exclude':['boss'],
                            'colors':{'Monsters':'#aa1000'},'pointer_distance':42,
                            'aliases':{'art/old.ao':'art/new.ao'}})
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/'profile.json';profile_tools.save_profile(f,p)
            self.assertEqual(p,profile_tools.read_profile(f))
        self.assertTrue(smoother.included('spells/arc.pet',p))
        self.assertFalse(smoother.included('spells/boss/arc.pet',p))
        with self.assertRaises(ValueError):smoother.profile({'aliases':{'../fake.ao':'new.ao'}})
        with self.assertRaises(ValueError):smoother.profile({'options':['unknown']})

    def test_native_markers_only_change_existing_literal(self):
        path=next(iter(smoother.MARKER_TARGETS))
        p=smoother.profile({'options':[smoother.MARKER_TARGETS[path]],'marker_icon':'QuestObject'})
        original=('version 3\r\n// MinimapIcon { icon = "comment" }\r\n'
                  'MinimapIcon { on_event = { icon = "nested" }\r\n icon = "Old" }\r\n'
                  'client { MinimapIcon { icon = "Other" } }\r\n').encode('utf-16')
        expected=original.decode('utf-16').replace('"Old"','"QuestObject"').replace('"Other"','"QuestObject"').encode('utf-16')
        self.assertEqual(smoother.transform(path,'marker',original,p),expected)
        self.assertEqual(smoother.transform(path,'marker',expected,p),expected)

    def test_no_new_components_on_chests_monsters_or_league_objects(self):
        ops={'chests','monsters','league_marks'}
        profile=smoother.profile({'options':list(ops)})
        for name in ('metadata/chests/chest.ot','metadata/monsters/monster.ot',
                     'metadata/chests/graveyarddungeondungeonchests/tombwallchest_01.ot',
                     'metadata/questobjects/unrelated.ot','metadata/terrain/ritual/objects/unrelated.ot'):
            self.assertIsNone(smoother.action(name,ops))
            self.assertEqual(smoother.transform(name,'marker',b'version 3\nclient {}',profile),b'version 3\nclient {}')
        for path in smoother.MARKER_TARGETS:
            for body in ('Chest {}','client {}','client { MinimapIcon {} }','MinimapIcon { hide_flag = "name" }'):
                data=('version 2\n'+body).encode()
                self.assertEqual(smoother.transform(path,'marker',data,profile),data)
        with self.assertRaises(ValueError):
            smoother.replace_native_icon('version 3\nclient {','ExpeditionPOI')

    def test_old_profile_drops_retired_rules_and_keeps_user_edits(self):
        data={'options':list(smoother.RETIRED_OPTIONS|{'chests'}),'pointer_distance':42,
              'boss_ao':None,'rarity_mask':-1,'colors':{'Monsters':'#701200'}}
        p=smoother.profile(data)
        self.assertEqual(p['options'],['chests'])
        self.assertNotIn('boss_ao',p)
        self.assertEqual(p['pointer_distance'],42)
        self.assertEqual(p['colors'],data['colors'])
        self.assertFalse(smoother.RETIRED_OPTIONS.intersection(smoother.OPTIONS))
        for items in smoother.PRESETS.values():
            self.assertTrue(set(items).issubset(smoother.OPTIONS))
        with tempfile.TemporaryDirectory() as d:
            file=Path(d)/'profile.json'
            file.write_text(json.dumps({'format':'poe2-view-profile-1','game':'poe1','profile':data}))
            with self.assertRaisesRegex(ValueError,'different game'):
                profile_tools.read_profile(file)
            file.write_text(json.dumps({'format':'poe2-view-profile-1','profile':data}))
            self.assertEqual(profile_tools.read_profile(file),p)

    def test_environment_trailing_commas_and_unknown_values(self):
        original='{"audio":{"music":"tricky,}",},"player_light":{"intensity":0,},}'
        changed=smoother.edit_environment(original,{'daylight'})
        self.assertEqual(json.loads(changed),{'audio':{'music':'tricky,}'},'player_light':{'intensity':2.0}})
        self.assertEqual(smoother.edit_environment(original,set()),original)

    def test_color_text_preserves_numeric_rules(self):
        data='description\n  1 map_damage\n  1\n    #|99 "More damage {0}" negate 1\n'.encode('utf-16')
        p=smoother.profile({'colors':{'damage':'#eec010'}})
        out=smoother.transform('data/statdescriptions/map_stat_descriptions.csd','colors',data,p)
        self.assertIn('    #|99 "<rgb(238,192,16)>{More damage {0}}" negate 1',out.decode('utf-16'))

    def test_custom_source_hash_and_encoding(self):
        data='before'.encode('utf-16')
        p=smoother.profile({'edits':{'metadata/a.ao':{'text':'after','sha256':hashlib.sha256(data).hexdigest()}}})
        self.assertEqual(smoother.transform('metadata/a.ao','custom',data,p),'after'.encode('utf-16'))
        with self.assertRaises(ValueError):smoother.transform('metadata/a.ao','custom',b'other',p)

    def test_ini_preserves_other_changes_and_detects_conflict(self):
        with tempfile.TemporaryDirectory() as d,patch.object(client_options.engine,'game_closed'):
            folder=Path(d);cfg=folder/'poe2.ini'
            initial=b'\xef\xbb\xbf[UI]\r\nshow_enemy_mini_life_bars=false ; preferred\r\nOther=42\r\n'
            cfg.write_bytes(initial);field=('UI','show_enemy_mini_life_bars')
            client_options.change(cfg,{field:'true'},folder/'state')
            self.assertEqual(cfg.read_bytes(),initial.replace(b'false',b'true'))
            cfg.write_bytes(cfg.read_bytes().replace(b'Other=42',b'Other=43'))
            client_options.change(cfg,{},folder/'state',True)
            self.assertEqual(cfg.read_bytes(),initial.replace(b'Other=42',b'Other=43'))
            client_options.change(cfg,{field:'true'},folder/'state')
            cfg.write_bytes(cfg.read_bytes().replace(b'true',b'custom'))
            with self.assertRaises(ValueError):client_options.change(cfg,{},folder/'state',True)

    def test_profile_validation_includes_colors(self):
        with self.assertRaises(ValueError):smoother.profile({'colors':{'map':'red'}})
        with self.assertRaises(ValueError):smoother.profile({'pointer_distance':0})

if __name__=='__main__':unittest.main()

