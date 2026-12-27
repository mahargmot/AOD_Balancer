"""Headless regression tests for roster rendering."""
from types import SimpleNamespace
from unittest.mock import Mock, patch
import unittest
import friendly
import roster
import test_links

class RosterRegression(unittest.TestCase):
    def setUp(self):
        self.fixture=test_links.Tests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        store=self.fixture.s
        self.entity={'group':'Human_Test','name':'Test','category':'PlayerUnits','modes':['Multiplayer','Survival'],'assets':list(store.assets)}
        self.tree=Mock()
        self.tree.get_children.return_value=[]
        p={'name':Mock(),'mode':Mock(),'status':Mock(),'detail':Mock(),
           'views':{'Stats':(None,self.tree)},'items':{}}
        p['mode'].get.return_value='Both'
        self.app=SimpleNamespace(busy=False,panels={'PlayerUnits':p},
            current=lambda cat:self.entity,in_mode=lambda a,m:True,store=store,
            rowdata=[],edits={},log=Mock(),add_stat=Mock())

    def assert_rendered(self):
        roster.RosterApp.refresh_entity(self.app,'PlayerUnits')
        rows=[call.args for call in self.app.add_stat.call_args_list]
        health=next(r for r in rows if r[3]=='HP')
        self.assertEqual(health[4],'Both')
        self.assertEqual(len(health[2]['targets']),2)
        self.assertEqual(health[5],'MP 120 / SP 100')

    def test_empty_projectile_list(self):
        with patch('friendly.linked_projectiles',return_value=[]):
            self.assert_rendered()

    def test_projectile_lookup_error_is_nonfatal(self):
        with patch('friendly.linked_projectiles',side_effect=ValueError('test error')):
            self.assert_rendered()
        self.app.log.assert_any_call('Projectile reference inspection: test error')

    def test_nonempty_projectile_list(self):
        projectile=self.fixture.row(test_links.MP,'health')
        with patch('friendly.linked_projectiles',return_value=[projectile]):
            self.assert_rendered()

if __name__=='__main__':
    unittest.main(verbosity=2)
