"""Headless interaction and validation regression tests for the inline editor."""
import hashlib,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace,MethodType
from unittest.mock import Mock,patch
import core,editor,links,roster,test_links,toolsetup

class FakeEntry:
    def __init__(self,tree):
        self.text='';self.handlers={};self.destroyed=False
    def insert(self,i,value):self.text=value
    def place(self,**kw):self.geometry=kw
    def bind(self,event,fn):self.handlers[event]=fn
    def focus_set(self):pass
    def selection_range(self,*a):pass
    def get(self):return self.text
    def destroy(self):self.destroyed=True
    def press(self,event):return self.handlers[event](None)

class InlineTests(unittest.TestCase):
    def setUp(self):
        self.app=SimpleNamespace(_inline=None)
        for name in ('cancel_inline','begin_inline','advance_inline','inline_click_row'):
            setattr(self.app,name,MethodType(getattr(editor.App,name),self.app))
        self.tree=Mock()
        self.tree.exists.return_value=True
        self.tree.bbox.return_value=(150,30,90,25)
        self.tree.winfo_width.return_value=550
        self.tree.get_children.return_value=('a','b','c','d')
        self.report=Mock();self.apply=Mock();self.refresh=Mock()
        self.begin_next=Mock(side_effect=lambda row,quiet=False:row!='c')
        self.entry_patch=patch.object(editor.ttk,'Entry',FakeEntry)
        self.entry_patch.start()
        self.addCleanup(self.entry_patch.stop)
    def start(self,iid='b'):
        self.assertTrue(self.app.begin_inline(self.tree,iid,20,self.apply,self.refresh,
            lambda row,direction:self.app.advance_inline(self.tree,row,direction,self.begin_next),self.report))
        return self.app._inline['entry']
    def test_tab_saves_skips_uneditable_and_advances(self):
        e=self.start();e.text='35'
        self.assertEqual(e.press('<Tab>'),'break')
        self.apply.assert_called_once_with('35')
        self.refresh.assert_called_once()
        self.assertEqual([x.args[0] for x in self.begin_next.call_args_list],['c','d'])
        self.assertTrue(e.destroyed)
    def test_shift_tab_moves_previous(self):
        e=self.start();e.press('<Shift-Tab>')
        self.begin_next.assert_called_once_with('a',quiet=True)
    def test_enter_save_no_advance(self):
        e=self.start();e.press('<Return>')
        self.apply.assert_called_once_with('20');self.begin_next.assert_not_called()
    def test_escape_and_focusout_cancel(self):
        for event in ('<Escape>','<FocusOut>'):
            e=self.start();e.text='99';e.press(event);self.assertIsNone(self.app._inline)
        self.apply.assert_not_called();self.refresh.assert_not_called()
    def test_invalid_keeps_editor_active(self):
        e=self.start();e.text='invalid';self.apply.side_effect=ValueError('Use a number')
        e.press('<Tab>')
        self.assertIs(self.app._inline['entry'],e)
        self.assertFalse(e.destroyed);self.begin_next.assert_not_called();self.refresh.assert_not_called()
        self.report.assert_called_with('Invalid value: Use a number')
    def test_click_by_column_id(self):
        self.tree.identify_region.return_value='cell';self.tree.identify_row.return_value='b'
        self.tree.identify_column.return_value='#2';self.tree.column.return_value='new'
        self.assertEqual(self.app.inline_click_row(self.tree,SimpleNamespace(x=1,y=2),('stat','new')),'b')
        self.tree.column.return_value='original'
        self.assertIsNone(self.app.inline_click_row(self.tree,SimpleNamespace(x=1,y=2),('stat','new')))

class SaveTests(unittest.TestCase):
    def setUp(self):
        f=test_links.Tests();f.setUp();self.addCleanup(f.tearDown);self.f=f
    def test_linked_value_and_rollback(self):
        t=self.f.row(test_links.MP,'health')
        targets,_=links.LinkContext(self.f.s).targets(t)
        updates=links.change_with_variants(self.f.s,targets,'250')
        app=SimpleNamespace(edits={},profile={},rowdata=[],collect=Mock(),persist=Mock())
        editor.App.save_numeric_updates(app,updates)
        self.assertEqual(len(app.edits),2);self.assertTrue(all(t['value']==250 for t in app.edits.values()))
        old=dict(app.edits);app.persist.side_effect=OSError('write failed')
        with self.assertRaises(OSError):
            editor.App.save_numeric_updates(app,links.change_with_variants(self.f.s,targets,'400'))
        self.assertEqual(app.edits,old)
    def test_cached_tool_bundle_checks_hash(self):
        with tempfile.TemporaryDirectory() as d:
            home=Path(d);root=home/'BundledTools'/'verified';root.mkdir(parents=True)
            files={'UAssetGUI.exe':b'mz1','repak.exe':b'mz2','dotnet/dotnet.exe':b'mz3'}
            for n,v in files.items():
                p=root/n;p.parent.mkdir(exist_ok=True,parents=True);p.write_bytes(v)
            core.write(root/'bundle_manifest.json',{'uassetgui':'v1.1.0','repak':'v0.2.2',
                'files':{n:hashlib.sha256(v).hexdigest() for n,v in files.items()}})
            self.assertEqual(toolsetup.activate_bundle(home/'noarchive',home)['repak'],str(root/'repak.exe'))
            (root/'repak.exe').write_bytes(b'tampered')
            self.assertEqual(toolsetup.activate_bundle(home/'noarchive',home),{})
        toolsetup.BUNDLED.clear()

if __name__=='__main__':unittest.main(verbosity=2)
