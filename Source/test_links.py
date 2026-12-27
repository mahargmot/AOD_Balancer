import copy, hashlib, io, json, tempfile, unittest, zipfile
from pathlib import Path
from unittest.mock import patch
import core, links, friendly, toolsetup, prepare_bundle

SP='Achilles/Content/DataAssets/PlayerUnits/Human_Test/Survival/HumanTestBaseConstants.uasset'
MP='Achilles/Content/DataAssets/PlayerUnits/Human_Test/Multiplayer/MPHumanTestBaseConstants.uasset'
def prop(name,v,typ='FloatPropertyData',idx=0):
    return {'$type':typ,'Name':name,'ArrayIndex':idx,'Value':v}
class Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();root=Path(self.temp.name);self.root=root
        data=root/'data';data.mkdir()
        core.write(data/'catalog.json',{'archive_sha256':'synthetic','assets':[{'path':p,'mode':m,'category':'PlayerUnits'} for p,m in ((SP,'Survival'),(MP,'Multiplayer'))]})
        core.write(data/'mapping.json',{'fields':[],'assets':{}})
        self.s=core.Store(root/'home',data)
        for asset,val in ((SP,8),(MP,10)):
            base=prop('damage',[prop('start_value',val),prop('value_array',val*2)],'StructPropertyData')
            arr=[prop('health',100 if asset==SP else 120),base,prop('unique_'+('SP' if asset==SP else 'MP'),1)]
            if asset==SP:arr.reverse()
            core.write(self.s.json_path(asset),{'Exports':[{'ObjectName':Path(asset).stem,'Data':arr}]})
            self.s.index(asset)
    def tearDown(self):self.temp.cleanup()
    def row(self,a,label):
        return next(t for t in self.s.query(asset=a) if t['label'].endswith(label))
    def test_one_value_both_modes(self):
        ctx=links.LinkContext(self.s);targets,status=ctx.targets(self.row(MP,'health'))
        self.assertEqual(status,'Both');self.assertEqual([t['original'] for t in targets],[120,100])
        self.assertEqual(ctx.group_value(targets,{}),'Vanilla differs')
        edits={};links.apply(edits,links.change(self.s,targets,175))
        self.assertEqual(len(edits),2);self.assertTrue(all(t['value']==175 for t in edits.values()))
        self.assertEqual(set(links.normalize(self.s,edits,{})),set(edits))
        self.assertEqual(links.LinkContext(self.s).targets(self.row(SP,'health'))[0],targets)
        for t in targets:edits.pop(core.target_id(t),None)
        self.assertFalse(edits)
    def test_one_mode_legacy_import(self):
        t=self.row(MP,'health');raw={core.target_id(t):{**t,'value':100}}
        normalized=links.normalize(self.s,raw,{})
        self.assertEqual(len(normalized),1) # SP already has exactly 100
        self.assertEqual(next(iter(normalized.values()))['asset'],MP)
        t=self.row(SP,'health');raw={core.target_id(t):{**t,'value':200}}
        self.assertEqual(len(links.normalize(self.s,raw,{})),2)
    def test_conflicting_old_edits_rejected(self):
        raw={}
        for a,v in ((SP,234),(MP,345)):
            t=self.row(a,'health');raw[core.target_id(t)]={**t,'value':v}
        with self.assertRaisesRegex(ValueError,'Conflicting'):links.normalize(self.s,raw,{})
    def test_unmatched_stays_mode_specific(self):
        targets,status=links.LinkContext(self.s).targets(self.row(MP,'unique_MP'))
        self.assertEqual(len(targets),1);self.assertIn('unmatched',status)
    def test_damage_base_and_variants_auto(self):
        targets,status=links.LinkContext(self.s).targets(self.row(MP,'start_value'))
        updates=links.change_with_variants(self.s,targets,30)
        self.assertEqual(sorted(t['value'] for t in updates.values()),[30,30,60,60])
    def test_master_link_and_reset(self):
        def row(mode,base,variant):
            asset=MP if mode=='Multiplayer' else SP
            return core.Store.row('rogue_'+('mp' if mode=='Multiplayer' else 'sp')+'_damage','Rogue','Damage',mode,base,{'base':[{'asset':asset,'path':['base'],'original':base}],'variants':[{'asset':asset,'path':['variant'],'original':variant}]})
        r=core.link_master(row('Multiplayer',10,20),row('Survival',8,24))
        self.assertEqual(r['key'],'rogue_damage')
        self.assertEqual(core.master_changes([r],{}),{})
        vals=core.master_changes([r],{'rogue_damage':{'base':40}})
        self.assertEqual(sorted(t['value'] for t in vals.values()),[40,40,80,120])
    def test_mode_missing_index(self):
        t=self.row(MP,'health');self.s.json_path(SP).unlink()
        self.assertEqual(links.LinkContext(self.s).targets(t)[1],'Waiting for counterpart')
    def test_legacy_master_migration(self):
        self.assertEqual(friendly.migrate_master({'rogue_mp_damage':{'base':20}}),{'rogue_damage':{'base':20}})
        with self.assertRaisesRegex(ValueError,'conflicting'):friendly.migrate_master({'rogue_mp_damage':{'base':20},'rogue_sp_damage':{'base':25}})
    def test_plain_text_share_code_and_legacy_compatibility(self):
        t=self.row(MP,'health')
        raw={core.target_id(t):{**t,'value':175}}
        with patch.object(self.s,'master',return_value=[]):
            code=friendly.share_code(self.s,{},raw)
        self.assertRegex(code,r'^AOD6-[A-Za-z0-9+/]+$')
        self.assertNotIn('_',code)
        legacy=code[:5]+code[5:].replace('+','-').replace('/','_')
        self.assertEqual(friendly.decode_share(self.s,code),friendly.decode_share(self.s,legacy))
        decoded=friendly.decode_share(self.s,code)
        self.assertEqual(decoded['indexed'][core.target_id(t)]['value'],175)
        self.assertEqual(friendly.decode_share(self.s,code[:20]+'\n'+code[20:]),decoded)
        with self.assertRaisesRegex(ValueError,'Invalid settings code'):
            friendly.decode_share(self.s,code[:15]+'!'+code[16:])
    def test_bundle_local_activation(self):
        bundle=self.root/'Bundle';bundle.mkdir()
        files={'UAssetGUI.exe':b'MZfake','repak.exe':b'MZfake2','dotnet/dotnet.exe':b'MZruntime','Notices/license':b'license'}
        manifest={'files':{k:hashlib.sha256(v).hexdigest() for k,v in files.items()}}
        with zipfile.ZipFile(bundle/'payload.zip','w') as z:
            for k,v in files.items():z.writestr(k,v)
            z.writestr('bundle_manifest.json',json.dumps(manifest))
        result=toolsetup.activate_bundle(self.root,self.root/'local')
        self.assertEqual(Path(result['repak']).read_bytes(),files['repak.exe'])
        self.assertEqual(result,toolsetup.activate_bundle(self.root,self.root/'local'))
        toolsetup.BUNDLED.clear()
    def test_runtime_manifest(self):
        meta={'latest-release':'8.0.99','releases':[{'release-version':'8.0.99','runtime':{'version':'8.0.99','files':[{'name':'dotnet-runtime-win-x64.zip','rid':'win-x64','url':'https://builds.dotnet.microsoft.com/dotnet/runtime.zip','hash':'a'*128}]},'windowsdesktop':{'version':'8.0.99','files':[{'name':'windowsdesktop-runtime-win-x64.zip','rid':'win-x64','url':'https://builds.dotnet.microsoft.com/dotnet/desktop.zip','hash':'b'*128}]}}]}
        self.assertEqual(len(prepare_bundle.runtime_files(meta,'x64')),2)
if __name__=='__main__':unittest.main(verbosity=2)
