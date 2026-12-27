import tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
import core,editor,friendly,links

class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.root=Path(self.t.name)
        self.store=core.Store(self.root/'cache')
    def test_rosters(self):
        entities=friendly.entities(self.store)
        normal={e['group']:e for e in entities.values() if e['category']=='PlayerUnits'}
        campaign={e['group']:e for e in entities.values() if e['category']=='CampaignUnits'}
        self.assertEqual(set(normal),friendly.SURVIVAL_UNITS)
        self.assertEqual(normal['Human_Ballista']['name'],'Ballista (Impaler)')
        self.assertEqual(normal['Hero_Jasper']['name'],'Cyrus')
        self.assertEqual(normal['Hero_Jasper']['modes'],['Multiplayer','Survival'])
        self.assertIn('Human_YoungEdwin',campaign)
        self.assertNotIn('Human_YoungEdwin',normal)
        self.assertTrue(all(self.store.assets[a]['mode']=='Campaign' for e in campaign.values() for a in e['assets']))
        ordered=friendly.startup_assets(self.store)
        self.assertEqual(len(ordered),544)
        self.assertTrue(all(self.store.assets[a]['mode']!='Campaign' for a in ordered))
        self.assertTrue(set(ordered)<set(self.store.assets))
    def test_cyrus_pair(self):
        sp='Achilles/Content/DataAssets/PlayerUnits/Hero_Jasper/Survival/HeroJasperBaseConstants.uasset'
        mp=sp.replace('/Survival/Hero','/Multpliayer/MPHero')
        self.assertEqual(links.counterpart(self.store,sp),mp)
        self.assertEqual(links.counterpart(self.store,mp),sp)
    def test_simple_stats(self):
        a='ExampleBaseConstants.uasset'
        for f in ('health','health_regen','armour','armour_regen','damage','armour_shred_damage','move_speed','range'):
            for label in (f,f+' / start_value'):
                self.assertEqual(friendly.property_section({'asset':a,'label':'Export / '+label})[0],'Stats',label)
        for f in ('attack_rate','purchase_cost','health / value_array','damage / value_array[1]','vision_range','building_damage_multiplier'):
            self.assertEqual(friendly.property_section({'asset':a,'label':'Export / '+f})[0],'Advanced',f)
    def master_rows(self):
        # Exercise the shipped mapping and production calculation without
        # needing cooked game data on the test machine.
        self.store._master_checked=True
        core.write(self.store.json_path(core.SP),{'Exports':[]})
        with patch.object(self.store,'rogue_sp',return_value=[]):
            return {r['key']:r for r in self.store.master()}
    def test_archer_shred_applies_to_every_serialized_variant(self):
        row=self.master_rows()['archer_armour_shred_damage']
        self.assertEqual(row['mode'],'Both')
        self.assertEqual(row['defaults'],{'base':1.0,'emboldened':1.0,'horrified':1.0,'tower':5.0})
        self.assertEqual(core.master_changes([row],{}),{})
        result=core.master_changes([row],{row['key']:{'base':5}})
        for asset in (friendly.PROJ,friendly.MP_PROJ):
            expected={'Archer Arrow_GEN_VARIABLE':5,'Archer Arrow Emboldened_GEN_VARIABLE':5,
                      'Archer Arrow Horrified_GEN_VARIABLE':5,'ArcherTowerArrow_GEN_VARIABLE':25}
            if asset==friendly.PROJ:expected['Archer Fire Arrow_GEN_VARIABLE']=5
            self.assertEqual({t['export']:t['value'] for t in result.values() if t['asset']==asset},expected)
        result=core.master_changes([row],{row['key']:{'base':5,'tower':1}})
        self.assertTrue(all(t['value']==5 for t in result.values()))
    def test_archer_damage_and_time_both_modes(self):
        rows=self.master_rows();r=rows['archer_damage']
        result=core.master_changes([r],{'archer_damage':{'base':12}})
        for asset in (friendly.PROJ,friendly.MP_PROJ):
            expected={'Archer Arrow_GEN_VARIABLE':12,'Archer Arrow Emboldened_GEN_VARIABLE':12,
                      'Archer Arrow Horrified_GEN_VARIABLE':12,'ArcherTowerArrow_GEN_VARIABLE':12}
            if asset==friendly.MP_PROJ:expected['Archer Fire Arrow_GEN_VARIABLE']=6
            self.assertEqual({t['export']:t['value'] for t in result.values() if t['asset']==asset},expected)
        for key in ('day','night'):
            result=core.master_changes([rows[key]],{key:{'base':300}})
            self.assertEqual(len(result),2)
            self.assertEqual({self.store.assets[t['asset']]['mode'] for t in result.values()},{'Survival','Multiplayer'})
            self.assertTrue(all(t['value']==300 for t in result.values()))
    def test_every_mapped_ranged_stat_links_both_modes(self):
        rows=self.master_rows()
        for k,r in rows.items():
            self.assertEqual(r['mode'],'Both')
            self.assertEqual(core.master_changes([r],{}),{})
            for g,ts in r['groups'].items():
                self.assertEqual({self.store.assets[t['asset']]['mode'] for t in ts},{'Survival','Multiplayer'},(k,g))
        r=rows['grand_ballista_armour_shred_damage']
        self.assertEqual(r['vanilla_display'],'SP 45.0 / MP 30.0')
        self.assertEqual({t['value'] for t in core.master_changes([r],{r['key']:{'base':60}}).values()},{60})
    def test_advanced_projectile_pair_and_new_share_schema(self):
        for sp,mp in ((friendly.PROJ,friendly.MP_PROJ),):
            self.assertEqual(links.counterpart(self.store,sp),mp)
            self.assertEqual(links.counterpart(self.store,mp),sp)
            for a in (sp,mp):
                core.write(self.store.json_path(a),{'Exports':[{'ObjectName':'TestArrow_GEN_VARIABLE','Data':[{'Name':'damage','$type':'FloatPropertyData','Value':10}]}]})
                self.store.index(a)
            target=self.store.query(asset=sp)[0]
            targets,status=links.LinkContext(self.store).targets(target)
            self.assertEqual(status,'Both');self.assertEqual({t['asset'] for t in targets},{sp,mp})
            self.assertEqual(len(links.normalize(self.store,{core.target_id(target):{**target,'value':20}},{})),2)
        with patch.object(self.store,'master',return_value=[]):
            code=friendly.share_code(self.store,{},{})
        self.assertEqual(friendly.decode_share(self.store,code)['schema'],7)
    def test_installs_replaces_and_keeps_other_mod(self):
        mods=self.root/'Paks'/'~mods';mods.mkdir(parents=True)
        old=mods/core.PAK;old.write_bytes(b'old verified pak')
        other=mods/'ArcadeEndless.pak';other.write_bytes(b'other mod')
        build=self.root/'Build';build.mkdir();pak=build/core.PAK;pak.write_bytes(b'new verified pak')
        core.write(build/'Change_Report.json',{'sha256':core.sha(pak)})
        cfg={'mods':str(mods),'repak':'fake'}
        app=SimpleNamespace(log=Mock(),config=Mock(return_value=cfg),store=self.store)
        with patch.object(core,'pak_list',side_effect=lambda c,p:{p.name}),patch.object(editor.messagebox,'showinfo') as info,patch.object(editor.messagebox,'showwarning') as warn:
            editor.App.built(app,pak)
            info.assert_called_once();warn.assert_not_called()
        self.assertEqual(old.read_bytes(),b'new verified pak')
        self.assertEqual(other.read_bytes(),b'other mod')
        backups=list((self.store.home/'Backups').rglob(core.PAK))
        self.assertEqual(len(backups),1);self.assertEqual(backups[0].read_bytes(),b'old verified pak')
        self.assertEqual(app.last_pak,pak)
        # Further build collides with another mod: do not overwrite installed version.
        pak.write_bytes(b'next pak');core.write(build/'Change_Report.json',{'sha256':core.sha(pak)})
        with patch.object(core,'pak_list',return_value={'same_asset.uasset'}),patch.object(editor.messagebox,'showinfo') as info,patch.object(editor.messagebox,'showwarning') as warn:
            editor.App.built(app,pak)
            warn.assert_called_once();info.assert_not_called()
        self.assertEqual(old.read_bytes(),b'new verified pak')
        self.assertEqual(other.read_bytes(),b'other mod')
if __name__=='__main__':unittest.main(verbosity=2)
