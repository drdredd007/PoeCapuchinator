"""Single-window regressions. Use a disposable client and disposable preferences."""
from pathlib import Path
import sys
import tempfile
import time
import tkinter as tk
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import app
import client_options
import engine
import profile_tools
import settings
import smoother
from test_auto import fixture


class EditorTests(unittest.TestCase):
    def test_explored_marker_switch(self):
        editor=self.editor
        editor.set_options([])
        self.assertEqual(str(editor.hide_toggle.cget('state')),'disabled')
        editor.set_options(['terrain_marks'])
        self.assertEqual(str(editor.hide_toggle.cget('state')),'normal')
        editor.hide_toggle.invoke()
        self.assertFalse(editor.value()['hide_explored_landmarks'])
        editor.query_options.set('explored')
        self.a.show('options')
        self.root.update()
        self.assertTrue(editor.hide_toggle.winfo_ismapped())

    def test_update_button_and_failed_install_preserve_editor(self):
        a = self.a
        with patch.object(app.updates,'available',return_value=None):
            a.update_button.invoke()
            self.settle()
        self.assertIn('up to date',a.status.get())
        release=app.updates.Release('99.0.0','',5,'0'*64)
        with patch.object(app.updates,'portable',return_value=True),patch.object(app.updates,'available',return_value=release):
            a.update_button.invoke()
            self.settle()
            self.assertEqual(a.update_button.cget('text'),'Update')
            with patch.object(app.updates,'install',side_effect=ValueError('Download failed')):
                a.update_button.invoke()
                self.settle()
        self.assertEqual(a.status.get(),'Download failed')
        self.assertFalse(a.restarting)

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name).resolve()
        self.addCleanup(self.temp.cleanup)
        for obj,name,result in [(settings,'location',self.base/'prefs'/'settings.json'),
                                (client_options,'locate',None),(engine,'game_closed',None)]:
            p = patch.object(obj,name,return_value=result)
            p.start()
            self.addCleanup(p.stop)
        self.errors = []
        self.root.report_callback_exception = lambda typ,value,tb:self.errors.append(str(value))
        self.a = app.App(self.root)
        self.root.geometry('800x565+32000+32000')
        self.root.update()
        self.editor = self.a.profile

    def tearDown(self):
        a = self.a
        if a.timer:
            a.timer.stop()
        for job in (a.poll_id,a.save_timer,a.startup_id):
            if job:
                self.root.after_cancel(job)
        self.root.destroy()
        self.assertEqual(self.errors,[])

    def settle(self):
        deadline = time.monotonic()+15
        while self.a.busy and time.monotonic()<deadline:
            self.root.update()
            time.sleep(.015)
        self.assertFalse(self.a.busy,self.a.status.get())

    def test_navigation_search_and_preset(self):
        a = self.a
        for key,(button,_) in a.nav.items():
            button.invoke()
            self.root.update()
            self.assertTrue(a.pages[key].winfo_ismapped())
            self.assertEqual(bool(a.apply.winfo_ismapped()),key in app.PROFILE_PAGES)
            self.assertFalse(any(isinstance(w,tk.Toplevel) for w in self.root.winfo_children()))
        a.show('options')
        keys = [k for _,_,rows in self.editor.groups for k,_ in rows]
        self.assertCountEqual(keys,smoother.OPTIONS)
        self.editor.presets.set('Light')
        self.editor.presets.event_generate('<<ComboboxSelected>>')
        self.assertCountEqual(self.editor.value()['options'],smoother.PRESETS['Light'])
        self.editor.query_options.set('Delirium')
        self.root.update()
        shown = [k for _,_,rows in self.editor.groups for k,w in rows if w.winfo_ismapped()]
        self.assertEqual(shown,['fog'])
        self.editor.query_options.set('unmatched search text')
        self.root.update()
        self.assertTrue(self.editor.no_matches.winfo_ismapped())
        self.editor.query_options.set('')
        self.assertTrue(a.save())
        self.assertEqual(settings.load()['profile'],self.editor.value())

    def test_invalid_draft_never_applied(self):
        a = self.a
        a.folder.set(str(self.base))
        self.assertTrue(a.save())
        original = settings.location().read_bytes()
        self.editor.params['pointer_distance'].set('')
        with patch.object(engine,'operate') as op:
            a.run('apply')
            self.assertFalse(a.busy)
            op.assert_not_called()
        self.assertEqual(settings.location().read_bytes(),original)
        self.assertIn('MinimapIconPointerMaxDistance',a.validation.get())
        self.editor.params['pointer_distance'].set('1300')
        a.show('filters')
        self.editor.filters['exclude'].insert('1.0','skill/arc')
        a.show('options')
        self.assertTrue(a.save())
        self.assertEqual(settings.load()['profile']['exclude'],['skill/arc'])
        self.assertEqual(settings.load()['profile']['pointer_distance'],1300)

    def test_apply_and_restore_through_main_window(self):
        a = self.a
        game = self.base/'Bundles2'
        game.mkdir()
        original = fixture(game)
        a.folder.set(str(game))
        a.run('check')
        self.settle()
        self.root.after(400,self.root.quit)
        self.root.mainloop()
        self.assertIn('Compatible',a.status.get())
        a.apply.invoke()
        self.assertTrue(a.busy)
        self.settle()
        self.assertTrue(engine.read_state(game/engine.STORE)['reveal_on'])
        a.run('restore')
        self.settle()
        engine.verify(game,original)

    def test_inline_text_and_profile_exchange(self):
        a = self.a
        ed = self.editor
        a.show('resources')
        name = 'metadata/example.ao'
        ed.results.insert('end',name)
        ed.results.selection_set(0)
        with patch.object(profile_tools,'read_original',return_value=b'first\r\nsecond\r\n'):
            ed.open_text()
            self.settle()
        self.assertTrue(ed.editor.winfo_ismapped())
        ed.editor.insert('end-1c','third\n')
        a.show('options')
        self.assertTrue(a.save())
        self.assertEqual(settings.load()['profile']['edits'][name]['text'],'first\r\nsecond\r\nthird\r\n')
        path = self.base/'profile.json'
        with patch.object(profile_tools.filedialog,'asksaveasfilename',return_value=str(path)):
            ed.export()
        ed.set_options(['weather'])
        with patch.object(profile_tools.filedialog,'askopenfilename',return_value=str(path)):
            ed.load()
        self.assertEqual(ed.value(),profile_tools.read_profile(path))
        self.assertIsNone(ed.editor_name)

    def test_ini_preserves_draft_and_roundtrips(self):
        a = self.a
        path = self.base/'client.ini'
        original = b'[UI]\r\nshow_enemy_mini_life_bars=false\r\n'
        path.write_bytes(original)
        a.show('ini')
        a.ini.load(path)
        key = ('UI','show_enemy_mini_life_bars')
        a.ini.controls[key][0].set('true')
        a.show('options')
        a.show('ini')
        self.assertEqual(a.ini.controls[key][0].get(),'true')
        a.ini.apply.invoke()
        self.settle()
        self.assertEqual(path.read_bytes(),original.replace(b'false',b'true'))
        a.ini.restore.invoke()
        self.settle()
        self.assertEqual(path.read_bytes(),original)

    def test_audio_keeps_selection_and_targets_one_bank(self):
        a = self.a
        banks = self.base/'FMOD'/'Desktop'
        banks.mkdir(parents=True)
        (banks/'test.bank').write_bytes(b'test fixture')
        a.folder.set(str(self.base/'Bundles2'))
        a.show('audio')
        self.assertIn('test.bank',a.audio.selector['values'])
        with patch.object(app.audio_banks,'Bank') as decoder:
            decoder.return_value.entries = [(0,0,'hit',0,0),(0,0,'door',0,0)]
            a.audio.selector.set('test.bank')
            a.audio.load()
            self.settle()
        a.audio.samples.selection_set(1)
        a.show('options')
        a.show('audio')
        with patch.object(app.audio_banks,'process') as process:
            a.audio.run(False)
            self.settle()
            process.assert_called_once_with(self.base,'test.bank',(1,),False)
            a.audio.run(True)
            self.settle()
            self.assertTrue(process.call_args.args[-1])
        a.folder.set(str(self.base/'elsewhere'/'Bundles2'))
        self.assertEqual(a.audio.samples.size(),0)

    def test_pack_fields_select_correct_destinations(self):
        a = self.a
        a.show('pack')
        page = a.pack_page
        original = self.base/'Content.ggpk'
        original.touch()
        page.pack.set(str(original))
        page.dest.set(str(self.base))
        with patch.object(app.ggpk_tools,'export') as extract:
            page.run(True)
            self.settle()
            extract.assert_called_once_with(str(original),self.base/'Bundles2')
        folder = str(self.base/'Bundles2')
        output = str(self.base/'copy.ggpk')
        page.folder.set(folder)
        page.output.set(output)
        with patch.object(app.ggpk_tools,'write_copy') as write:
            page.run(False)
            self.settle()
            write.assert_called_once_with(str(original),folder,output)

    def test_inline_icon_editor_replaces_and_restores_cell(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest('Pillow is optional')
        import struct
        import icon_atlas
        from tkinter import ttk
        data = bytearray(148)
        data[:4] = b'DDS '
        struct.pack_into('<7I',data,4,124,0x81007,64,64,4096,0,1)
        struct.pack_into('<II4s',data,76,32,4,b'DX10')
        struct.pack_into('<I',data,108,0x1000)
        struct.pack_into('<5I',data,128,98,3,0,1,0)
        data += icon_atlas.block([(20,20,20,255)]*16)*256
        png = self.base/'tile.png'
        Image.new('RGBA',(64,64),'red').save(png)
        self.a.show('icons')
        with patch.object(profile_tools,'read_original',return_value=bytes(data)):
            self.editor.open_icons()
            self.settle()
        frame = self.editor.atlas_frame
        self.assertIsNotNone(frame,self.a.status.get())
        self.root.update()
        children = [w for row in frame.winfo_children() for w in row.winfo_children()]
        canvas = next(w for w in children if isinstance(w,tk.Canvas))
        buttons = [w for w in children if isinstance(w,ttk.Button)]
        canvas.event_generate('<Button-1>',x=4,y=4)
        with patch.object(icon_atlas.filedialog,'askopenfilename',return_value=str(png)):
            buttons[0].invoke()
        self.assertIn('0,0',self.editor.value()['icons'])
        buttons[1].invoke()
        self.assertFalse(self.editor.value()['icons'])

    def test_timer_shares_state_with_optional_display(self):
        a = self.a
        (self.base/'logs').mkdir()
        (self.base/'logs'/'Client.txt').write_text('2026/12/08 15:00:00 X] Generating level 2 area "Test"\n')
        a.folder.set(str(self.base/'Bundles2'))
        a.show('timer')
        self.assertIn('Test',a.timer.display.get())
        a.float_timer()
        self.assertEqual(str(a.floating.winfo_children()[0].cget('textvariable')),str(a.timer.display))
        a.folder.set('')
        self.assertIsNone(a.timer)
        self.assertFalse(a.floating.winfo_exists())


if __name__=='__main__':
    unittest.main()
