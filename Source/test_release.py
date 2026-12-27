"""Synthetic offline tests, no game data or Windows executables required."""
import json,hashlib,tempfile,threading,time,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
import core,startup

class ReleaseTest(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.root=Path(self.t.name);data=self.root/'data';data.mkdir()
        self.assets=[]
        for i in range(18):
            path=f'Achilles/Content/DataAssets/Test{i}.uasset'
            self.assets.append(dict(path=path,member=path.removeprefix('Achilles/'),mode='Shared',category='Test',sha256=hashlib.sha256(b'raw').hexdigest(),uexp_sha256=hashlib.sha256(b'export').hexdigest()))
        core.write(data/'catalog.json',{'archive_sha256':'test','assets':self.assets})
        core.write(data/'mapping.json',{'assets':{},'fields':[]})
        self.store=core.Store(self.root/'home',data)
        self.game=self.root/'SteamLibrary/steamapps/common/Age of Darkness - Final Stand'
        self.paks=self.game/'Achilles/Content/Paks';self.paks.mkdir(parents=True)
        self.pak=self.paks/'pakchunk0-WindowsNoEditor.pak';self.pak.write_bytes(b'fake')
        self.archive=self.root/'export.zip'
        with zipfile.ZipFile(self.archive,'w') as z:
            for a in self.assets:
                z.writestr(a['member'],b'raw');z.writestr(str(Path(a['member']).with_suffix('.uexp')).replace('\\','/'),b'export')
    def tearDown(self):self.t.cleanup()
    def test_connection_closes_after_commit_and_rollback(self):
        # sqlite3's connection context commits/rolls back but does NOT
        # close the handle on its own. A live handle prevents Windows cleanup.
        with self.store.conn() as c:
            c.execute('CREATE TABLE connection_test (value INTEGER)')
            c.execute('INSERT INTO connection_test VALUES (1)')
        with self.assertRaises(core.sqlite3.ProgrammingError):c.execute('SELECT 1')
        with self.assertRaisesRegex(RuntimeError,'rollback'):
            with self.store.conn() as failed:
                failed.execute('INSERT INTO connection_test VALUES (2)')
                raise RuntimeError('rollback')
        with self.assertRaises(core.sqlite3.ProgrammingError):failed.execute('SELECT 1')
        with self.store.conn() as verify:
            self.assertEqual(verify.execute('SELECT value FROM connection_test').fetchall(),[(1,)])
        with self.assertRaises(core.sqlite3.ProgrammingError):verify.execute('SELECT 1')
    def test_no_open_handles_after_store_operations(self):
        created=[];real_connect=core.sqlite3.connect
        def tracked(*args,**kwargs):
            c=real_connect(*args,**kwargs);created.append(c);return c
        with patch.object(core.sqlite3,'connect',tracked):
            store=core.Store(self.root/'other_home',self.root/'data')
            asset=self.assets[0]['path']
            core.write(store.json_path(asset),{'Exports':[{'ObjectName':'Test','Data':[{'Name':'damage','$type':'FloatPropertyData','Value':10}]}]})
            store.index(asset);store.index(asset)
            self.assertIn(asset,store.indexed())
            self.assertEqual(len(store.query(asset=asset)),1)
            store.load(asset)
        self.assertGreaterEqual(len(created),6)
        for c in created:
            with self.assertRaises(core.sqlite3.ProgrammingError):c.execute('SELECT 1')
    def test_detect_unmodded_steam(self):
        self.assertEqual(startup.find_game([self.root/'SteamLibrary']),self.game)
        self.assertFalse((self.paks/'~mods').exists())
        self.assertEqual(startup.game_root(self.paks/'~mods'),self.game)
    def test_custom_library_manifest(self):
        steam=self.root/'Steam/steamapps';steam.mkdir(parents=True)
        (steam/'libraryfolders.vdf').write_text('"path" "'+str(self.root/'SteamLibrary')+'"')
        self.assertEqual(startup.find_game([self.root/'Steam']),self.game)
    def test_import_and_integrity(self):
        startup.import_zip(self.store,self.archive,lambda s:None,threading.Event())
        self.assertEqual(self.store.extract(self.assets[0]['path']).read_bytes(),b'raw')
        self.store.extract(self.assets[0]['path']).write_bytes(b'edited')
        with self.assertRaises(ValueError):self.store.extract(self.assets[0]['path'])
    def test_parallel_resume_cancel(self):
        startup.import_zip(self.store,self.archive,lambda s:None,threading.Event())
        active=0;peak=0;calls=0;lock=threading.Lock()
        def fake(cmd,log=lambda s:None,timeout=180):
            nonlocal active,peak,calls
            with lock:active+=1;peak=max(peak,active);calls+=1
            time.sleep(.025)
            core.write(cmd[3],{'Exports':[{'ObjectName':'Test','Data':[{'Name':'damage','$type':'FloatPropertyData','Value':10}]}]})
            with lock:active-=1
            return ''
        with patch.object(core,'run',fake):
            stop=threading.Event();cfg={'uassetgui':'fake','workers':6}
            start=time.monotonic();self.store.bulk(list(self.store.assets),cfg,lambda s:None,stop)
            elapsed=time.monotonic()-start
            self.assertEqual(len(self.store.indexed()),18);self.assertGreaterEqual(peak,2);self.assertLessEqual(peak,6)
            self.assertEqual(len(self.store.query('damage')),18)
            self.store.bulk(list(self.store.assets),cfg,lambda s:None,stop);self.assertEqual(calls,18)
            stop.set();self.store.bulk(list(self.store.assets),cfg,lambda s:None,stop);self.assertEqual(calls,18)
            print(f'Parallel mock: peak {peak}, {elapsed:.3f}s, {calls} converter calls, zero on resume.')
    def test_pak_filtered_extraction(self):
        names=startup.files_for(self.store)
        def fake(cmd,log=lambda s:None,timeout=180):
            if cmd[1]=='list':return '\n'.join(names)
            if cmd[1]=='info':return 'compression: None'
            self.assertEqual(cmd[1],'unpack');out=Path(cmd[3])
            for i,x in enumerate(cmd):
                if x=='--include':
                    p=out/cmd[i+1];p.parent.mkdir(parents=True,exist_ok=True)
                    p.write_bytes(b'raw' if p.suffix=='.uasset' else b'export')
            return ''
        def fake_unpack(repak,pak,staging,filters,entries,log,stop):
            for _,actual in entries:
                p=staging/actual;p.parent.mkdir(parents=True,exist_ok=True)
                p.write_bytes(b'raw' if p.suffix=='.uasset' else b'export')
        with patch.object(core,'run',fake),patch.object(startup,'unpack_filtered',fake_unpack):
            startup.extract_game(self.store,self.game,'fake-repak',lambda s:None,threading.Event())
            self.assertTrue(all(self.store.extract(a['path']).exists() for a in self.assets))
            (self.paks/'pakchunk1-WindowsNoEditor.pak').write_bytes(b'fake2')
            with self.assertRaisesRegex(ValueError,'duplicate'):startup.extract_game(self.store,self.game,'fake',lambda s:None,threading.Event())
    def test_catalog_extension_reuses_verified_raw_cache(self):
        names=startup.files_for(self.store);requested=[]
        def fake(cmd,log=lambda s:None,timeout=180):
            if cmd[1]=='list':return '\n'.join(names)
            if cmd[1]=='info':return 'compression: None'
            raise AssertionError(cmd)
        def fake_unpack(repak,pak,staging,filters,entries,log,stop):
            requested.extend(p for p,_ in entries)
            for _,actual in entries:
                p=staging/actual;p.parent.mkdir(parents=True,exist_ok=True)
                p.write_bytes(b'raw' if p.suffix=='.uasset' else b'export')
        with patch.object(core,'run',fake),patch.object(startup,'unpack_filtered',fake_unpack):
            cfg=lambda:startup.extract_game(self.store,self.game,'fake-repak',lambda s:None,threading.Event())
            cfg();self.assertEqual(len(requested),36);requested.clear()
            a=dict(self.assets[0]);a['path']='Achilles/Content/Code/MPProjectile.uasset';a['member']='Content/Code/MPProjectile.uasset'
            self.store.assets[a['path']]=a;names.update(startup.files_for(self.store))
            cfg();self.assertEqual(set(requested),{a['path'],a['path'].replace('.uasset','.uexp')})
            self.assertTrue(self.store.extract(a['path']).is_file())
    def test_version_signature_changes(self):
        a=startup.signature(self.game);self.pak.write_bytes(b'new version')
        self.assertNotEqual(a,startup.signature(self.game))
if __name__=='__main__':unittest.main(verbosity=2)
