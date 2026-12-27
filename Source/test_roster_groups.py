"""Headless roster section regressions with the real asset catalog."""
import tempfile,unittest
from types import SimpleNamespace
from unittest.mock import Mock
import core,friendly,roster

class FakeTree:
    def __init__(self):
        self.rows={};self.selected=()
    def get_children(self,parent=''):
        return tuple(k for k,v in self.rows.items() if v['parent']==parent)
    def exists(self,iid):return iid in self.rows
    def item(self,iid,opt):return self.rows[iid].get(opt,False)
    def insert(self,parent,index,iid,**kw):
        self.rows[iid]={'parent':parent,**kw}
    def delete(self,*ids):
        for iid in ids:
            self.delete(*self.get_children(iid));self.rows.pop(iid,None)
        if self.selected and self.selected[0] not in self.rows:self.selected=()
    def selection(self):return self.selected
    def selection_set(self,iid):self.selected=(iid,)
    def see(self,iid):pass

class GroupTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        entities=friendly.entities(core.Store(self.tmp.name))
        self.tree=FakeTree();self.search=Mock();self.search.get.return_value=''
        self.panel={'tree':self.tree,'search':self.search}
        self.app=SimpleNamespace(busy=False,panels={'PlayerUnits':self.panel},entities=entities,refresh_entity=Mock())
    def refresh(self):roster.RosterApp.refresh_roster(self.app,'PlayerUnits')
    def test_separates_six_heroes_and_fifteen_units(self):
        self.refresh()
        self.assertEqual(self.tree.get_children(),('section:regular','section:heroes'))
        self.assertEqual(len(self.tree.get_children('section:regular')),15)
        self.assertEqual(len(self.tree.get_children('section:heroes')),6)
        self.assertIn('PlayerUnits:Hero_Aelis/LoyalGuard',self.tree.get_children('section:regular'))
        self.assertEqual({self.app.entities[k]['group'] for k in self.tree.get_children('section:heroes')},friendly.SURVIVAL_HEROES)
        self.assertIn(self.tree.selection()[0],self.app.entities)
    def test_search_and_selection(self):
        self.refresh()
        self.tree.selection_set('PlayerUnits:Hero_Jasper')
        self.refresh()
        self.assertEqual(self.tree.selection(),('PlayerUnits:Hero_Jasper',))
        self.search.get.return_value='Cyrus';self.refresh()
        self.assertEqual(self.tree.get_children(),('section:heroes',))
        self.assertEqual(self.tree.get_children('section:heroes'),('PlayerUnits:Hero_Jasper',))
    def test_group_header_is_not_an_editable_unit(self):
        self.refresh()
        self.tree.selection_set('section:heroes')
        self.assertIsNone(roster.RosterApp.current(self.app,'PlayerUnits'))

if __name__=='__main__':unittest.main(verbosity=2)
