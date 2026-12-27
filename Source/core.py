"""Local data engine for AOD Balancer. Standard library only."""
from __future__ import annotations
import sys, concurrent.futures, threading, time, copy, hashlib, json, math, os, re, shutil, sqlite3, struct, subprocess, tempfile, zipfile
from pathlib import Path, PurePosixPath
from datetime import datetime
from contextlib import contextmanager

ROOT = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent))
APP_HOME = Path(os.environ.get('LOCALAPPDATA', str(Path.home()/'.local/share'))) / 'AODBalanceEditor' / 'V6'
DATA = ROOT / 'data'
SP = 'Achilles/Content/DataAssets/PlayerUnits/Human_Rogue/Survival/HumanRogueMeleeAttackConstants.uasset'
MP = 'Achilles/Content/DataAssets/PlayerUnits/Human_Rogue/Multiplayer/MPHumanRogueMeleeAttackConstants.uasset'
PAK = 'AOD_Balance_P.pak'
FLOATS = {'FloatPropertyData','DoublePropertyData'}
INTS = {'IntPropertyData':(-2**31,2**31-1),'Int8PropertyData':(-128,127),'Int16PropertyData':(-32768,32767),'Int64PropertyData':(-2**63,2**63-1),'UInt16PropertyData':(0,65535),'UInt32PropertyData':(0,2**32-1),'UInt64PropertyData':(0,2**64-1)}
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def read(p): return json.loads(Path(p).read_text(encoding='utf-8'))
def write(p,d):
    p=Path(p); p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_name(p.name+'.tmp');tmp.write_text(json.dumps(d,indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf-8');os.replace(tmp,p)
def get(doc,path):
    for k in path: doc=doc[k]
    return doc
def kind(n): return str(n.get('$type','')).split(',')[0].split('.')[-1]
def number(n):
    v=n.get('Value'); k=kind(n)
    if k in FLOATS and v in ('+0','-0'):return 0.0
    if k in FLOATS|INTS.keys() and type(v) in (int,float) and math.isfinite(v):return v
    raise ValueError('Not an editable finite numeric property')
def convert_value(n,value):
    k=kind(n)
    if k in INTS:
        try: v=int(str(value))
        except ValueError:
            f=float(value)
            if not f.is_integer() or abs(f)>2**53:raise ValueError('Use an exact integer')
            v=int(f)
        if not INTS[k][0]<=v<=INTS[k][1]:raise ValueError('Integer out of range')
        return v
    if k not in FLOATS:raise ValueError('Unsupported property type')
    v=float(value)
    if not math.isfinite(v):raise ValueError('Value must be finite')
    if k=='FloatPropertyData':
        try: v=struct.unpack('<f',struct.pack('<f',v))[0]
        except OverflowError:raise ValueError('Float out of range')
        if not math.isfinite(v):raise ValueError('Float out of range')
    return '+0' if v==0 else v
def numeric_properties(doc):
    """Yield only actual serialized numeric PropertyData leaves under exports."""
    def visit(obj,path,labels):
        if isinstance(obj,dict):
            lab=labels
            if 'Name' in obj and '$type' in obj:
                lab=labels+[str(obj['Name'])+('['+str(obj.get('ArrayIndex',0))+']' if obj.get('ArrayIndex',0) else '')]
                try: v=number(obj)
                except ValueError: pass
                else:
                    yield path, ' / '.join(lab),kind(obj),v
                    return
            # Traverse only Value inside a property, not GUIDs/metadata.
            if 'Value' in obj: yield from visit(obj['Value'],path+['Value'],lab)
        elif isinstance(obj,list):
            for i,item in enumerate(obj):yield from visit(item,path+[i],labels)
    for i,e in enumerate(doc.get('Exports',[])):
        for j,p in enumerate(e.get('Data') or []):
            if isinstance(p,dict):yield from visit(p,['Exports',i,'Data',j],[str(e.get('ObjectName',i))])
def run(cmd, log=lambda s:None, timeout=180):
    exe=Path(cmd[0]).resolve()
    if not exe.is_file():raise ValueError(f'Tool not found: {exe}')
    # Avoid shell interpolation; tools execute in their own folder, without invoking a shell.
    flags=getattr(subprocess,'CREATE_NO_WINDOW',0)
    env=os.environ.copy()
    if exe.name.casefold()=='uassetgui.exe' and (exe.parent/'dotnet/dotnet.exe').is_file():
        env={k:v for k,v in env.items() if not k.upper().startswith('DOTNET_ROOT')}
        env.update(DOTNET_ROOT=str(exe.parent/'dotnet'),DOTNET_MULTILEVEL_LOOKUP='0',DOTNET_CLI_TELEMETRY_OPTOUT='1')
    r=subprocess.run([str(exe),*map(str,cmd[1:])],env=env,cwd=exe.parent,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,errors='replace',timeout=timeout,creationflags=flags)
    if r.returncode:raise RuntimeError(f'{exe.name} exited {r.returncode}: {r.stdout[-3500:]}')
    return r.stdout
def utcstamp():return datetime.now().strftime('%Y%m%d_%H%M%S_%f')
def normalized(s):return s.strip().replace('\\','/').removeprefix('../../../').lstrip('/').casefold()

class Store:
    def __init__(self,home=APP_HOME, data=DATA):
        self.home=Path(home).resolve(); self.data=Path(data).resolve()
        self.catalog=read(self.data/'catalog.json')
        self.assets={a['path']:a for a in self.catalog['assets']}
        self.manifest=read(self.data/'mapping.json')
        self.cache=self.home/'Cache';self.cache.mkdir(parents=True,exist_ok=True)
        self.db=self.cache/'index.sqlite'
        self._master_checked=False
        with self.conn() as c:
            c.execute('PRAGMA journal_mode=WAL')
            c.execute('CREATE TABLE IF NOT EXISTS props(asset TEXT, path TEXT, label TEXT, type TEXT, original TEXT, PRIMARY KEY(asset,path))')
            c.execute('CREATE TABLE IF NOT EXISTS indexed(asset TEXT PRIMARY KEY, digest TEXT)')
    @contextmanager
    def conn(self):
        # SQLite's native context manager controls transactions, not the
        # connection lifetime. Always close the handle, even on exceptions.
        c=sqlite3.connect(self.db,timeout=30)
        try:
            with c:yield c
        finally:
            c.close()
    def json_path(self,asset):
        if asset not in self.assets:raise ValueError('Unknown source asset')
        return self.cache/'JSON'/Path(asset).with_suffix('.json')
    def index(self,asset):
        p=self.json_path(asset); digest=sha(p)
        with self.conn() as c:
            r=c.execute('SELECT digest FROM indexed WHERE asset=?',(asset,)).fetchone()
            if r:
                if r[0]!=digest:raise ValueError('Original cached JSON changed: '+asset)
                return
            doc=read(p)
            if not isinstance(doc.get('Exports'),list):raise ValueError('Not UAssetAPI JSON')
            rows=[(asset,json.dumps(path,separators=(',',':')),label,k,json.dumps(v)) for path,label,k,v in numeric_properties(doc)]
            c.execute('DELETE FROM props WHERE asset=?',(asset,))
            c.executemany('INSERT INTO props VALUES (?,?,?,?,?)',rows)
            c.execute('INSERT OR REPLACE INTO indexed VALUES (?,?)',(asset,digest))
    def indexed(self):
        with self.conn() as c:return {r[0] for r in c.execute('SELECT asset FROM indexed') if self.json_path(r[0]).is_file()}
    def query(self,search='',mode='All',category='All',asset=None,limit=2500):
        # Fetch bounded results; all terms are literal substrings, not SQL syntax.
        terms=search.casefold().split()
        candidates=((asset,self.assets[asset]),) if asset in self.assets else (() if asset else self.assets.items())
        allowed={p for p,x in candidates if (mode=='All' or x['mode']==mode) and (category=='All' or x['category']==category)}
        with self.conn() as c:
            rows=c.execute('SELECT asset,path,label,type,original FROM props WHERE asset=? ORDER BY label' if asset else 'SELECT asset,path,label,type,original FROM props ORDER BY asset,label',(asset,) if asset else ())
            out=[]
            for a,p,l,k,v in rows:
                if a in allowed and all(t in (a+' '+l+' '+k).casefold() for t in terms):
                    out.append({'asset':a,'path':json.loads(p),'label':l,'type':k,'original':json.loads(v)})
                    if len(out)>=limit:break
        return out
    def extract(self,asset):
        a=self.assets[asset]; raw=self.cache/'Raw'/Path(asset)
        for p,digest in ((raw,a['sha256']),(raw.with_suffix('.uexp'),a['uexp_sha256'])):
            if not p.is_file():raise ValueError('Original game file is missing: '+str(p))
            if sha(p)!=digest:raise ValueError('Original game file differs from supported version: '+str(p))
        return raw
    def convert_json(self,asset,cfg,log=lambda s:None):
        dest=self.json_path(asset)
        # Check raw version even when resuming a cached conversion.
        raw=self.extract(asset)
        if dest.exists():return 'cached'
        dest.parent.mkdir(parents=True,exist_ok=True)
        tmp=dest.with_name(dest.stem+'.part.json')
        if tmp.exists():tmp.unlink()
        try:
            args=[cfg['uassetgui'],'tojson',raw,tmp,cfg.get('engine','VER_UE4_26')]
            if cfg.get('mapping'):args.append(cfg['mapping'])
            run(args,log)
            doc=read(tmp)
            if not isinstance(doc.get('Exports'),list) or not doc['Exports']:raise ValueError('Invalid or empty JSON export')
            os.replace(tmp,dest)
        finally:
            if tmp.exists():tmp.unlink()
        return 'converted'
    def convert(self,asset,cfg,log=lambda s:None):
        result=self.convert_json(asset,cfg,log);self.index(asset);return result
    def bulk(self,assets,cfg,log,stop):
        # Bounded parallel converter processes; only this coordinator writes SQLite.
        assets=list(dict.fromkeys(assets));ready=self.indexed()
        pending=[a for a in assets if a not in ready]
        total=len(assets);ok=total-len(pending);done=ok;failures=[]
        workers=max(1,min(12,int(cfg.get('workers') or min(12,max(2,(os.cpu_count() or 4)//2)))))
        started=time.monotonic()
        log(f'Indexing {len(pending)} uncached assets using {workers} workers; {ok} already ready.')
        def report():
            elapsed=max(.001,time.monotonic()-started)
            rate=(done-(total-len(pending)))/elapsed
            log(f'Indexed {done}/{total}: {ok} ready, {len(failures)} failed; {rate:.1f}/sec')
        it=iter(pending)
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            active={}
            def submit():
                if stop.is_set():return
                try:a=next(it)
                except StopIteration:return
                active[pool.submit(self.convert_json,a,cfg,log)]=a
            for _ in range(workers):submit()
            while active:
                complete,_=concurrent.futures.wait(active,return_when=concurrent.futures.FIRST_COMPLETED)
                for f in complete:
                    a=active.pop(f);done+=1
                    try:f.result();self.index(a);ok+=1
                    except Exception as e:
                        failures.append({'asset':a,'error':str(e)})
                        if len(failures)<=3:log('Conversion failed: '+Path(a).name+' — '+str(e))
                    if done%10==0 or done==total:report()
                    submit()
        report();write(self.cache/'conversion_failures.json',failures)
        return f'{ok}/{total} assets ready, {len(failures)} failures'+(' (cancelled)' if stop.is_set() else '')
    def load(self,asset):
        p=self.json_path(asset)
        if not p.is_file():raise ValueError(f'Convert asset first: {asset}')
        # Every indexed original is immutable to the editor. If manually edited, refuse stale cache.
        with self.conn() as c:r=c.execute('SELECT digest FROM indexed WHERE asset=?',(asset,)).fetchone()
        if not r or sha(p)!=r[0]:raise ValueError(f'Original JSON cache changed: {asset}. Restore/reconvert it.')
        return read(p)
    def master(self):
        """Mapped gameplay targets and strict Survival Rogue schema detection."""
        fs={f['key']:f for f in self.manifest['fields']}
        if not self._master_checked:
            documents={a['asset_path']:self.load(a['asset_path']) for a in self.manifest['assets'].values()}
            for f in fs.values():
                for t in f['targets']:
                    doc=documents[self.manifest['assets'][t['asset']]['asset_path']]
                    n=get(doc,t['path'][:-1]); export=doc['Exports'][t['path'][1]]
                    if export.get('ObjectName')!=t['export'] or n.get('Name')!=t['property'] or n.get('ArrayIndex',0)!=t['array_index'] or number(n)!=t['original']:
                        raise ValueError('Core mapping does not match local game data: '+f['key'])
            self._master_checked=True

        def targets(key):
            f=fs[key];out=[]
            for t in f['targets']:
                a=self.manifest['assets'][t['asset']]['asset_path']
                out.append({'asset':a,'path':t['path'][:-1],'original':t['original'],'export':t['export'],'property':t['property'],'index':t['array_index']})
            return out
        rows=[]
        def add(key,label,stat,base,mode='Survival',tower=None):
            def mode_row(field,suffix,mode,tower_field):
                orig=fs[field]['original']; groups={'base':[]}
                for t in targets(field):
                    tag='emboldened' if 'emboldened' in t['export'].lower() else 'horrified' if 'horrified' in t['export'].lower() else 'base'
                    groups.setdefault(tag,[]).append(t)
                if tower_field:groups['tower']=targets(tower_field)
                return self.row(key+suffix,label,stat,mode,orig,groups)
            sp=mode_row(base,'_sp','Survival',tower)
            mp=mode_row('mp_'+base,'_mp','Multiplayer','mp_'+tower if tower else None)
            # Use Survival defaults so V6.3 profiles preserve their existing
            # base and multiplier meaning; each mode retains its vanilla ratios.
            rows.append(link_master(sp,mp,key))
        add('day','Day / night','Day length','time_daylength')
        add('night','Day / night','Night length','time_nightlength')
        for unit,prefix in [('Arbalest','arbalest'),('Hunter','hunter'),('Archer','archer'),('Harbinger','harbinger'),('Impaler','impaler'),('Ballista','ballista'),('Grand Ballista','grand_ballista')]:
            for label,prop in [('Damage','damage'),('Armor shred','armour_shred_damage')]:
                has=prefix in ('arbalest','hunter','archer','harbinger')
                add(prefix+'_'+prop,unit,label,prefix+('_field_' if has else '_')+prop,tower=prefix+'_tower_'+prop if has else None)
        mp=[self.row('rogue_mp_damage','Rogue','Damage','Multiplayer',fs['rogue_damage']['original'],{'base':targets('rogue_damage'),'variants':targets('rogue_damage_variants')}),
            self.row('rogue_mp_shred','Rogue','Armor shred','Multiplayer',fs['rogue_armour_shred_damage']['original'],{'base':targets('rogue_armour_shred_damage')})]
        # The linked controls claim the two mode-specific assets but publish one base setting.
        self.sp_warning=''
        if not self.json_path(SP).exists():raise ValueError('Survival Rogue must be converted before linked controls can be opened.')
        sp=self.rogue_sp()
        rows.extend(link_master(a,b) for a,b in zip(mp,sp))
        return rows
    @staticmethod
    def row(key,label,stat,mode,orig,groups):
        # Group multipliers use each group's first vanilla value; per-target ratios
        # within that group are preserved, even if the raw variants differ.
        return {'key':key,'unit':label,'stat':stat,'mode':mode,'original':orig,'groups':groups,
                'defaults':{'base':orig,**{g:(ts[0]['original']/orig if orig else 1) for g,ts in groups.items() if g!='base'}}}
    def rogue_sp(self):
        doc=self.load(SP); rows=[]
        es=[(i,e) for i,e in enumerate(doc['Exports']) if e.get('ObjectName')=='HumanRogueMeleeAttackConstants']
        if len(es)!=1:raise ValueError('Survival Rogue export does not match expected name')
        i,e=es[0]
        for key,prop,stat in [('rogue_sp_damage','damage','Damage'),('rogue_sp_shred','armour_shred_damage','Armor shred')]:
            match=[(j,p) for j,p in enumerate(e.get('Data',[])) if p.get('Name')==prop and kind(p)=='StructPropertyData']
            if len(match)!=1:raise ValueError('Survival Rogue struct schema mismatch: '+prop)
            j,p=match[0]; groups={'base':[],'variants':[]}
            for n,q in enumerate(p['Value']):
                if q.get('Name') not in ('start_value','value_array') or kind(q)!='FloatPropertyData':raise ValueError('Unexpected Rogue numeric layout')
                g='base' if q['Name']=='start_value' else 'variants'
                groups[g].append({'asset':SP,'path':['Exports',i,'Data',j,'Value',n],'original':number(q),'export':e['ObjectName'],'property':q['Name'],'index':q.get('ArrayIndex',0)})
            if len(groups['base'])!=1 or groups['base'][0]['index']!=0:raise ValueError('Rogue base is ambiguous')
            if sorted(t['index'] for t in groups['variants'])!=list(range(len(groups['variants']))):raise ValueError('Rogue variant indices are ambiguous')
            if not groups['variants']:del groups['variants']
            rows.append(self.row(key,'Rogue',stat,'Survival',groups['base'][0]['original'],groups))
        return rows

def link_master(primary,secondary,key=None):
    if primary['stat']!=secondary['stat']:raise ValueError('Mismatched mode-specific master controls')
    groups={}
    for child in (primary,secondary):
        for g,targets in child['groups'].items():groups.setdefault(g,[]).extend(targets)
    defaults={**secondary['defaults'],**primary['defaults']}
    modes={'Survival':'SP','Multiplayer':'MP'}
    vanilla=primary['original']
    if primary['original']!=secondary['original']:
        vanilla=f"{modes[primary['mode']]} {primary['original']} / {modes[secondary['mode']]} {secondary['original']}"
    return {'key':key or primary['key'].replace('_mp_','_'),'unit':primary['unit'],'stat':primary['stat'],'mode':'Both',
            'original':primary['original'],'groups':groups,'defaults':defaults,
            'linked_rows':[primary,secondary],'vanilla_display':vanilla}

def target_id(t):return t['asset']+'|'+json.dumps(t['path'],separators=(',',':'))
def master_changes(rows,profile):
    result={}
    for r in rows:
        entered=profile.get(r['key'],{})
        d=r['defaults']; v={k:float(entered.get(k,d[k])) for k in d}
        if any(not math.isfinite(x) or x<0 for x in v.values()):raise ValueError(r['unit']+' values must be finite and nonnegative')
        if r['key'] in ('day','night') and v['base']<=0:raise ValueError('Day/night lengths must be positive')
        if 'linked_rows' in r:
            if v==d:continue
            for child in r['linked_rows']:
                cv={'base':v['base']}
                for g,old in child['defaults'].items():
                    if g=='base':continue
                    # User changes one base, both bases become equal. Each mode retains its
                    # own original variant/morale ratio unless the shared multiplier is edited.
                    cv[g]=old*(v[g]/d[g]) if d[g] else (old if v[g]==d[g] else v[g])
                result.update(master_changes([child],{child['key']:cv}))
            continue
        for g,ts in r['groups'].items():
            first=ts[0]['original']
            for t in ts:
                # Unmodified controls return exact raw values, independent of rounding.
                if v==d:val=t['original']
                elif g=='base':val=v['base']*(t['original']/r['original']) if r['original'] else v['base']
                else:val=v['base']*v[g]*(t['original']/first if first else 1)
                if not math.isclose(val,t['original'],rel_tol=1e-12,abs_tol=1e-12):
                    result[target_id(t)]={**t,'value':val,'label':r['unit']+' '+r['stat']+' / '+g,'source':'master'}
    return result

def build(store,cfg,profile,raw,log=lambda s:None,stop=None):
    rows=store.master()
    unknown=set(profile)-{r['key'] for r in rows}
    if unknown:raise ValueError('Profile contains unavailable master controls: '+str(unknown))
    changes=master_changes(rows,profile)
    import friendly
    raw=friendly.normalize_raw(store,raw,cfg,log,stop)
    claimed={target_id(t) for r in rows for ts in r['groups'].values() for t in ts}
    for k,t in raw.items():
        if k in claimed:raise ValueError('Indexed edit overlaps a master control. Reset it and edit the master control instead.')
        if target_id(t)!=k:raise ValueError('Invalid indexed edit identity')
        changes[k]={**t,'source':'index'}
    if not changes:raise ValueError('No changed properties. Edit a value first (or remove the installed mod to use vanilla).')
    grouped={}
    for t in changes.values():grouped.setdefault(t['asset'],[]).append(t)
    out=store.home/'Builds'/('Build_'+utcstamp());out.mkdir(parents=True)
    stage=out/'Stage';report=[]
    for asset,ts in sorted(grouped.items()):
        if stop and stop.is_set():raise RuntimeError('Build cancelled')
        original=store.load(asset);doc=copy.deepcopy(original)
        for t in ts:
            node=get(doc,t['path'])
            if number(node)!=t['original']:raise ValueError('Stale original: '+t['label'])
            if 'property' in t and (node['Name']!=t['property'] or node.get('ArrayIndex',0)!=t['index'] or doc['Exports'][t['path'][1]]['ObjectName']!=t['export']):raise ValueError('Master mapping mismatch: '+t['label'])
            if 'type' in t and kind(node)!=t['type']:raise ValueError('Indexed property type mismatch')
            node['Value']=convert_value(node,t['value'])
            if t['label'].startswith('Day / night') and number(node)<=0:raise ValueError('Duration underflows to zero')
            report.append({**t,'effective':number(node)})
        check=copy.deepcopy(doc)
        for t in ts:get(check,t['path'])['Value']=get(original,t['path'])['Value']
        if check!=original:raise AssertionError('Unexpected unrelated mutations')
        jp=out/'JSON'/Path(asset).with_suffix('.json');write(jp,doc)
        dest=stage/Path(asset);dest.parent.mkdir(parents=True,exist_ok=True)
        args=[cfg['uassetgui'],'fromjson',jp,dest]
        if cfg.get('mapping'):args.append(cfg['mapping'])
        log('Converting '+Path(asset).name);run(args,log)
        for f in (dest,dest.with_suffix('.uexp')):
            if not f.is_file() or f.stat().st_size==0:raise RuntimeError('Missing output '+str(f))
        # Verify actual cooked output by re-exporting and checking the changed leaves.
        verify=out/'Verify'/Path(asset).with_suffix('.json');verify.parent.mkdir(parents=True,exist_ok=True)
        args=[cfg['uassetgui'],'tojson',dest,verify,cfg.get('engine','VER_UE4_26')]
        if cfg.get('mapping'):args.append(cfg['mapping'])
        run(args,log);vd=read(verify)
        for t in ts:
            a=get(doc,t['path']);b=get(vd,t['path'])
            if kind(a)!=kind(b) or a.get('Name')!=b.get('Name') or (number(a)!=number(b) if kind(a) in INTS else not math.isclose(number(a),number(b),rel_tol=1e-7,abs_tol=1e-8)):
                raise RuntimeError('Binary roundtrip verification failed: '+t['label'])
    if stop and stop.is_set():raise RuntimeError('Build cancelled')
    pak=out/PAK
    log('Packing V11')
    run([cfg['repak'],'pack','--version','V11','-m','../../../',stage,pak],log)
    if not pak.is_file() or not pak.stat().st_size:raise RuntimeError('PAK not created')
    info=run([cfg['repak'],'info',pak],log)
    if not re.search(r'version:\s*V11\b',info,re.I) or not re.search(r'mount point:\s*\.\./\.\./\.\./',info,re.I):raise RuntimeError('PAK metadata mismatch')
    files=pak_list(cfg,pak)
    expected={normalized(p.relative_to(stage).as_posix()) for p in stage.rglob('*') if p.is_file()}
    if files!=expected:raise RuntimeError('PAK listing did not match staging files')
    # Extract and compare packed binary bytes; use standard repak unpack output option.
    verify_dir=out/'PakVerify'
    run([cfg['repak'],'unpack','-o',str(verify_dir)+os.sep,pak],log)
    for p in stage.rglob('*'):
        if p.is_file():
            q=verify_dir/p.relative_to(stage)
            if not q.is_file() or sha(p)!=sha(q):raise RuntimeError('PAK byte verification failed: '+str(p))
    write(out/'Change_Report.json',{'changes':report,'sha256':sha(pak),'files':sorted(files),'info':info})
    return pak

def pak_list(cfg,pak):return {normalized(l) for l in run([cfg['repak'],'list',pak]).splitlines() if l.strip().lower().endswith(('.uasset','.uexp','.ubulk','.uptnl','.umap'))}
def conflicts(cfg,pak):
    folder=Path(cfg.get('mods',''))
    if not cfg.get('mods') or not folder.parent.is_dir():raise ValueError('Select the game ~mods folder.')
    if not folder.exists():return []
    mine=pak_list(cfg,pak); found=[]
    for other in sorted(folder.rglob('*.pak')):
        if other.parent==folder and other.name.casefold()==PAK.casefold():continue
        for p in sorted(mine & pak_list(cfg,other)):found.append(f'{other.name}: {p}')
    return found
def install(store,cfg,pak):
    pak=Path(pak).resolve(); folder=Path(cfg['mods']).resolve()
    if not folder.parent.is_dir():raise ValueError('Game Paks folder not found')
    report=read(pak.parent/'Change_Report.json')
    if sha(pak)!=report['sha256']:raise ValueError('Built PAK changed since verification')
    overlap=conflicts(cfg,pak)
    if overlap:raise ValueError('Conflicts detected; installation blocked:\n'+'\n'.join(overlap))
    folder.mkdir(exist_ok=True)
    dest=folder/PAK;backup=None
    if dest.exists():
        backup=store.home/'Backups'/utcstamp()/PAK;backup.parent.mkdir(parents=True);shutil.copy2(dest,backup)
        if sha(backup)!=sha(dest):raise RuntimeError('Previous PAK backup checksum mismatch; replacement cancelled')
    temp=folder/(PAK+'.tmp')
    if temp.exists():raise ValueError('Temporary install file already exists; investigate before retrying')
    try:
        shutil.copy2(pak,temp)
        if sha(temp)!=report['sha256']:raise RuntimeError('Copy checksum mismatch')
        os.replace(temp,dest)
    finally:
        if temp.exists():temp.unlink()
    return dest,backup
