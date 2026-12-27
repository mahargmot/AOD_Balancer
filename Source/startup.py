"""Local game discovery and verified source extraction. No game files are shipped."""
from __future__ import annotations
import hashlib, os, re, shutil, subprocess, tempfile, time, zipfile
from pathlib import Path, PurePosixPath
from collections import defaultdict
import core

def game_root(path):
    p=Path(path).expanduser()
    for root in (p,*p.parents):
        if (root/'Achilles/Content/Paks').is_dir():return root.resolve()
    return None

def find_game(roots=None):
    if roots is None:
        roots=[Path(os.environ.get('ProgramFiles(x86)',r'C:\Program Files (x86)'))/'Steam',
               Path(os.environ.get('ProgramFiles',r'C:\Program Files'))/'Steam']
        try:
            import winreg
            for hive,key in ((winreg.HKEY_CURRENT_USER,r'Software\Valve\Steam'),(winreg.HKEY_LOCAL_MACHINE,r'SOFTWARE\WOW6432Node\Valve\Steam')):
                try:
                    with winreg.OpenKey(hive,key) as k:
                        for val in ('SteamPath','InstallPath'):
                            try:roots.append(Path(winreg.QueryValueEx(k,val)[0]))
                            except OSError:pass
                except OSError:pass
        except ImportError:pass
        for drive in 'CDEFGHIJKLMNOPQRSTUVWXYZ':
            roots.extend([Path(drive+':/Steam'),Path(drive+':/SteamLibrary')])
    libs=list(roots)
    for root in list(libs):
        v=Path(root)/'steamapps/libraryfolders.vdf'
        if v.is_file():
            for value in re.findall(r'"path"\s+"([^"]+)"',v.read_text(encoding='utf-8',errors='replace')):
                libs.append(Path(value.replace('\\\\','\\')))
    for lib in dict.fromkeys(libs):
        steam=Path(lib)/'steamapps'
        if not steam.is_dir():continue
        for manifest in steam.glob('appmanifest_*.acf'):
            try:t=manifest.read_text(encoding='utf-8',errors='replace')
            except OSError:continue
            name=re.search(r'"name"\s+"([^"]+)"',t,re.I); folder=re.search(r'"installdir"\s+"([^"]+)"',t,re.I)
            if name and folder and 'age of darkness' in name.group(1).lower():
                p=game_root(steam/'common'/folder.group(1))
                if p:return p
        for name in ('Age of Darkness - Final Stand','Age of Darkness: Final Stand'):
            p=game_root(steam/'common'/name)
            if p:return p
    return None

def paks(root):
    # Unreal may name its standalone game archive after the project rather
    # than "pakchunk0". Restrict discovery to the top-level Paks directory
    # and recognizable cooked game archive names; never traverse ~mods.
    folder=Path(root)/'Achilles/Content/Paks'
    patterns=(r'pakchunk\d+(?:[-_].*)?\.pak',
              r'Achilles(?:[-_](?:WindowsNoEditor|WindowsClient|Windows|Win64)(?:[-_][A-Za-z0-9]+)*)?\.pak')
    return sorted((p for p in folder.iterdir() if p.is_file()
                   and any(re.fullmatch(pattern,p.name,re.I) for pattern in patterns)),
                  key=lambda p:p.name.casefold())

def signature(root):
    containers=sorted(p for p in (Path(root)/'Achilles/Content/Paks').iterdir() if p.is_file() and p.suffix.lower() in ('.pak','.utoc','.ucas'))
    return {'game':str(Path(root).resolve()),'paks':[[p.name,p.stat().st_size,p.stat().st_mtime_ns] for p in containers]}

def files_for(store):
    out={}
    for a in store.assets.values():
        out[a['path']]=(a['member'],a['sha256'])
        out[str(Path(a['path']).with_suffix('.uexp')).replace('\\','/')]=(str(Path(a['member']).with_suffix('.uexp')).replace('\\','/'),a['uexp_sha256'])
    return out

def import_zip(store,source,log,stop):
    files=files_for(store)
    with zipfile.ZipFile(source) as z:
        names=set(z.namelist())
        for i,(path,(member,digest)) in enumerate(files.items(),1):
            if stop.is_set():raise RuntimeError('Cancelled')
            matches=[n for n in (member,path) if n in names]
            if len(matches)!=1:raise ValueError('Missing or ambiguous archive file: '+member)
            raw=z.read(matches[0])
            if hashlib.sha256(raw).hexdigest()!=digest:raise ValueError('Unsupported source version: '+member)
            target=store.cache/'Raw'/path;target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes(raw)
            if i%500==0:log(f'Checked {i}/{len(files)} local source files')
    log(f'Validated {len(files)} source files from local export.')

def fast_filters(entries):
    """Use one include per known gameplay root rather than thousands of exact filenames."""
    selected=set()
    for _,actual in entries:
        parts=PurePosixPath(actual).parts
        if (len(parts)>4 and tuple(x.casefold() for x in parts[:3])==('achilles','content','dataassets')
                and parts[3].casefold() in ('playerunits','buildings','nightmareunits')):
            selected.add('/'.join(parts[:4]))
        else:
            selected.add(actual)
    return sorted(selected,key=str.casefold)

def unpack_filtered(repak,pak,staging,filters,entries,log,stop):
    """Repak handles decompression in parallel; report progress and honor Cancel."""
    exe=Path(repak).resolve()
    cmd=[str(exe),'unpack','-o',str(staging)+os.sep]
    for pattern in filters:cmd.extend(['--include',pattern])
    cmd.append(str(pak))
    started=time.monotonic();next_log=started+3
    with tempfile.TemporaryFile() as output:
        proc=subprocess.Popen(cmd,cwd=exe.parent,stdout=output,stderr=subprocess.STDOUT,
                              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        try:
            while proc.poll() is None:
                if stop.is_set():raise RuntimeError('Cancelled')
                now=time.monotonic()
                if now-started>1800:raise RuntimeError('Extraction timed out after 30 minutes')
                if now>=next_log:
                    count=sum((staging/actual).is_file() for _,actual in entries)
                    log(f'Extracting {pak.name}: {count}/{len(entries)} required files appeared ({int(now-started)}s)')
                    next_log=now+3
                time.sleep(.25)
            if proc.returncode:
                output.seek(0,os.SEEK_END);size=output.tell()
                output.seek(max(0,size-6000))
                raise RuntimeError(f'Repak exited {proc.returncode}: '+output.read().decode('utf-8','replace'))
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:proc.wait(timeout=5)
                except subprocess.TimeoutExpired:proc.kill();proc.wait()

def extract_game(store,root,repak,log,stop):
    files=files_for(store); lookup={p.casefold():p for p in files}; found=defaultdict(list)
    folder=Path(root)/'Achilles/Content/Paks'
    candidates=sorted(p.name for p in folder.iterdir() if p.is_file() and p.suffix.lower() in ('.pak','.ucas','.utoc'))
    log('Game containers found: '+(', '.join(candidates) if candidates else '(none)'))
    archives=paks(root)
    if not archives:
        raise ValueError('No recognized original game PAKs found. Files in Paks: '+(', '.join(candidates) if candidates else '(none)')+'. Use a local FModel raw export ZIP or share the filenames for diagnosis.')
    log('Recognized game PAKs: '+', '.join(p.name for p in archives))
    for pak in archives:
        if stop.is_set():raise RuntimeError('Cancelled')
        log('Reading '+pak.name)
        listing=core.run([repak,'list',pak],timeout=240)
        for line in listing.splitlines():
            ln=line.strip().replace('\\','/').removeprefix('../../../')
            canonical=lookup.get(ln.casefold())
            if canonical:found[canonical].append((pak,ln))
    missing=[p for p in files if p not in found]; ambiguous=[p for p in files if len(found[p])>1]
    if missing or ambiguous:raise ValueError(f'Game PAKs differ from supported catalog: {len(missing)} missing, {len(ambiguous)} duplicate files. Use a verified local raw export ZIP. First: '+(missing+ambiguous)[0])
    groups=defaultdict(list)
    for p,entries in found.items():
        pak,actual=entries[0];groups[pak].append((p,actual))
    snapshot=signature(root)
    marker=store.cache/'ExtractProgress.json'
    stamp={'catalog':store.catalog['archive_sha256'],'signature':snapshot}
    completed=set()
    if marker.is_file():
        try:
            state=core.read(marker)
            if state.get('stamp')==stamp:completed=set(state.get('completed',[]))
        except (OSError,ValueError,TypeError):pass
    for pak,entries in groups.items():
        if stop.is_set():raise RuntimeError('Cancelled')
        # Resume only archives validated against this exact installation signature.
        if pak.name in completed:
            pending=[(p,a) for p,a in entries if not (store.cache/'Raw'/p).is_file() or core.sha(store.cache/'Raw'/p)!=files[p][1]]
            log(f'Reusing {len(entries)-len(pending)} verified files from {pak.name}')
            if not pending:continue
            entries=pending
            completed.discard(pak.name)
        info=core.run([repak,'info',pak],timeout=180)
        if 'oodle' in info.casefold():
            raise ValueError('This game PAK advertises Oodle compression. Offline extraction may require the proprietary Oodle library, which is not redistributed. Use a local raw export ZIP instead of triggering an extra download.')
        filters=fast_filters(entries)
        log(f'Fast extraction: {len(entries)} required files, {len(filters)} directory/file filters, one PAK pass.')
        with tempfile.TemporaryDirectory(prefix='aod_extract_',dir=store.cache) as tmp:
            stage=Path(tmp)
            unpack_filtered(repak,pak,stage,filters,entries,log,stop)
            # Compatibility fallback if this Repak release does not interpret
            # directory includes as expected. Only extract missing exact paths.
            missing_output=[(p,a) for p,a in entries if not (stage/a).is_file()]
            if missing_output:
                log(f'Directory filter left {len(missing_output)} files; using exact-path fallback.')
                for i in range(0,len(missing_output),100):
                    batch=missing_output[i:i+100]
                    unpack_filtered(repak,pak,stage,[a for _,a in batch],batch,log,stop)
            for i,(p,actual) in enumerate(entries,1):
                if stop.is_set():raise RuntimeError('Cancelled')
                src=stage/actual
                if not src.is_file() or core.sha(src)!=files[p][1]:
                    raise ValueError('Local game does not match verified version: '+p)
                dest=store.cache/'Raw'/p;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(src,dest)
                if i%500==0:log(f'Verified {i}/{len(entries)} files from {pak.name}')
        if signature(root)!=snapshot:raise ValueError('Game files changed during extraction. Retry after the update finishes.')
        completed.add(pak.name)
        core.write(marker,{'stamp':stamp,'completed':sorted(completed)})
        log(f'Extracted and verified {len(entries)} files from {pak.name}')
    log(f'Verified {len(files)} original game files.')

def mandatory(store):
    return [a['asset_path'] for a in store.manifest['assets'].values()]+[core.SP]

def ready(store,root):
    marker=store.cache/'Source.json'
    if not marker.is_file():return False
    m=core.read(marker)
    return m.get('catalog')==store.catalog['archive_sha256'] and m.get('signature')==signature(root) and set(mandatory(store))<=store.indexed()

def check_current(store,mods):
    if not mods:raise ValueError('Game mods folder is required for the release editor.')
    root=game_root(mods)
    if not root or not ready(store,root):
        raise ValueError('Game location or PAKs changed since setup. Restart the editor and verify original game data before building or installing.')
