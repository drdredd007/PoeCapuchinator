import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import profile_tools
import smoother
import terrain_marks as marks


def marked_texture():
    atlas='minimap/fade.dds'
    names=atlas+'\0feature\0'
    row=marks.ENTRY.pack(len(atlas)+1,0,64,0,0,0,64,64,0)
    mtp=struct.pack('<4I',1,1,0,1)+row+struct.pack('<I',len(names))+names.encode('utf-16le')
    width,height=128,256
    header=bytearray(148)
    header[:4]=b'DDS '
    header[84:88]=b'DX10'
    struct.pack_into('<2I',header,12,height,width)
    struct.pack_into('<I',header,28,1)
    struct.pack_into('<4I',header,128,78,3,0,1)
    terrain=bytes(header)+marks._solid_block(255,0x001f)*(width*height//16)
    icons={kind:[(x,y,marks._solid_block(255,color)) for x in range(6) for y in range(6)]
           for kind,color in [('exit',0xf800),('quest',0x07e0)]}
    targets={'feature':[['exit','quest'],1]}
    return terrain,marks.draw_explorable(atlas,terrain,mtp,icons,targets)


class LandmarkFadeTests(unittest.TestCase):
    def test_native_terrain_and_two_independent_sprite_slots(self):
        source,result=marked_texture()
        area=128*256
        self.assertEqual(source[148:],result[148:148+area])
        self.assertEqual(struct.unpack_from('<I',result,28)[0],3)
        self.assertEqual(len(result),148+area+area//4+area//16)
        lookup=result[148+area:148+area+area//4:16]
        self.assertCountEqual([c for c in lookup if c],range(1,19))
        sheet=result[148+area+area//4:]
        self.assertEqual(sheet[:16],marks._solid_block(120,0xf81f))
        self.assertEqual(sheet[112:128],marks._solid_block(197,0x07ff))
        self.assertEqual(sheet[144:160],marks._solid_block(255,0xf800))
        self.assertEqual(sheet[1168:1184],marks._solid_block(255,0x07e0))

    def test_patch_only_changes_terrain_pass(self):
        sample=b'float4 texcolour = SAMPLE_TEX2D( tilemap_sampler, SamplerLinearClampOffsetNoBias, input.texture_uv );'
        prefix=b'float4 ReadVisibilitySample(float4 p);\r\n'
        icons=b'float4 RenderIcons() { '+sample+b' }'
        shader=prefix+b'float4 RenderTiles() { '+sample+b' }\r\n'+icons
        patched=marks.tile_shader(shader)
        self.assertTrue(patched.startswith(prefix))
        self.assertTrue(patched.endswith(icons))
        self.assertEqual(patched.count(b'LandmarkTileSample(input, texcolour);'),1)
        with self.assertRaises(ValueError):
            marks.tile_shader(patched)

    def test_profile_migration_and_opt_out(self):
        enabled=smoother.profile({'options':['terrain_marks']})
        disabled=smoother.profile({**enabled,'hide_explored_landmarks':False})
        self.assertTrue(enabled['hide_explored_landmarks'])
        self.assertNotEqual(smoother.profile_revision(enabled),smoother.profile_revision(disabled))
        self.assertFalse(smoother.active(smoother.profile()))
        with self.assertRaises(ValueError):
            smoother.profile({'hide_explored_landmarks':'false'})
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'profile.json'
            for value in (enabled,disabled):
                profile_tools.save_profile(path,value)
                self.assertEqual(profile_tools.read_profile(path),value)
