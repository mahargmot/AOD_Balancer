"""Install optional utilities into this application's Tools directory only."""
import hashlib,json,os,shutil,urllib.request,zipfile
from pathlib import Path
RELEASES={
 'uassetgui':('atenfyr/UAssetGUI','v1.1.0','UAssetGUI.exe','UAssetGUI.exe'),
 'repak':('trumank/repak','v0.2.2','repak_cli-x86_64-pc-windows-msvc.zip','repak.exe')
}
def locate(root,name):
    for p in BUNDLED.values():
        if Path(p).name.casefold()==name.casefold():return p
    folder=Path(root)/'Tools'
    if folder.exists():
        matches=list(folder.rglob(name))
        if matches:return str(matches[0].resolve())
    return shutil.which(name) or str(folder/name)
def mods_path():
    from startup import find_game
    root=find_game()
    return str(root/'Achilles/Content/Paks/~mods') if root else ''
def install_tools(root,log,stop,only=None):
    # No shell installers, no PATH modification, no automatic execution.
    folder=Path(root)/'Tools';folder.mkdir(exist_ok=True);result={}
    for key,(repo,tag,asset,name) in RELEASES.items():
        if only is not None and key not in only:continue
        if stop.is_set():raise RuntimeError('Tool setup cancelled')
        target=folder/name
        if target.is_file():result[key]=str(target.resolve());continue
        req=urllib.request.Request('https://api.github.com/repos/'+repo+'/releases/tags/'+tag,headers={'User-Agent':'AOD-Balance-Editor/4','Accept':'application/vnd.github+json'})
        with urllib.request.urlopen(req,timeout=30) as f:meta=json.loads(f.read(5_000_000))
        matches=[a for a in meta.get('assets',[]) if a.get('name')==asset]
        if len(matches)!=1:raise ValueError('Expected release asset not found: '+asset+'; download manually using the official link.')
        a=matches[0];url=a['browser_download_url']
        if not url.startswith('https://github.com/'+repo+'/releases/download/'+tag+'/'):raise ValueError('Unexpected release URL')
        size=a.get('size',0)
        if not 0<size<=150_000_000:raise ValueError('Unexpected release size')
        log('Downloading official '+repo+' '+tag)
        with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'AOD-Balance-Editor/4'}),timeout=60) as f:
            data=f.read(size+1)
        if len(data)!=size:raise ValueError('Tool download size mismatch')
        digest=hashlib.sha256(data).hexdigest()
        if a.get('digest') and a['digest']!='sha256:'+digest:raise ValueError('Tool download digest mismatch')
        log('SHA256: '+digest+(' (release digest matched)' if a.get('digest') else ' (official HTTPS download; no published API digest)'))
        if asset.endswith('.zip'):
            import io
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                files=[f for f in z.infolist() if Path(f.filename).name.casefold()==name.casefold() and not f.is_dir()]
                if len(files)!=1 or files[0].file_size>150_000_000:raise ValueError('Unexpected archive contents')
                data=z.read(files[0])
        if data[:2]!=b'MZ':raise ValueError('Expected a Windows PE executable')
        tmp=target.with_suffix('.download');tmp.write_bytes(data);os.replace(tmp,target)
        result[key]=str(target.resolve())
    return result

BUNDLED={}
def activate_bundle(resource_root,local_home):
    import tempfile
    from pathlib import PurePosixPath
    archive=Path(resource_root)/'Bundle/payload.zip'
    if not archive.is_file():return activate_cached_bundle(local_home)
    digest=hashlib.sha256(archive.read_bytes()).hexdigest()
    parent=Path(local_home)/'BundledTools';parent.mkdir(parents=True,exist_ok=True)
    target=parent/digest[:24]
    with zipfile.ZipFile(archive) as z:
        manifest=json.loads(z.read('bundle_manifest.json'))
        expected=manifest['files']
        if set(z.namelist())!=set(expected)|{'bundle_manifest.json'}:raise ValueError('Offline tool payload manifest mismatch')
        for name in expected:
            p=PurePosixPath(name)
            if p.is_absolute() or '\\' in name or any(x=='..' or ':' in x for x in p.parts):raise ValueError('Unsafe tool archive entry')
        required=('UAssetGUI.exe','repak.exe','dotnet/dotnet.exe')
        if not all(k in expected for k in required):raise ValueError('Incomplete offline tool payload')
        good=target.is_dir() and all((target/k).is_file() and hashlib.sha256((target/k).read_bytes()).hexdigest()==expected[k] for k in required)
        # Validate all files on first extraction; later check runtime file presence and utility hashes.
        good=good and all((target/k).is_file() for k in expected)
        if not good:
            with tempfile.TemporaryDirectory(prefix='bundle_',dir=parent) as tmp:
                staging=Path(tmp)/'tools';staging.mkdir()
                for name,h in expected.items():
                    p=PurePosixPath(name)
                    if p.is_absolute() or '\\' in name or any(x=='..' or ':' in x for x in p.parts):raise ValueError('Unsafe tool archive entry')
                    raw=z.read(name)
                    if hashlib.sha256(raw).hexdigest()!=h:raise ValueError('Bundled tool checksum mismatch: '+name)
                    dest=staging.joinpath(*p.parts);dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(raw)
                (staging/'bundle_manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
                # Do not replace an unexpected existing directory; use a separate repaired payload.
                if target.exists():target=parent/(digest[:24]+'-'+os.urandom(4).hex())
                os.replace(staging,target)
    BUNDLED.clear();BUNDLED.update(uassetgui=str(target/'UAssetGUI.exe'),repak=str(target/'repak.exe'))
    return dict(BUNDLED)

def activate_cached_bundle(local_home):
    """Reuse the previous V6 extracted packaged tools only after validation."""
    from pathlib import PurePosixPath
    BUNDLED.clear()
    parent=Path(local_home)/'BundledTools'
    if not parent.is_dir():return {}
    required={'UAssetGUI.exe','repak.exe','dotnet/dotnet.exe'}
    for root in sorted(parent.iterdir(),key=lambda p:p.name):
        if not root.is_dir() or root.is_symlink():continue
        try:
            manifest=json.loads((root/'bundle_manifest.json').read_text(encoding='utf-8'))
            if manifest.get('uassetgui')!=RELEASES['uassetgui'][1] or manifest.get('repak')!=RELEASES['repak'][1]:continue
            files=manifest['files']
            if not required<=set(files):continue
            for n,h in files.items():
                rel=PurePosixPath(n)
                if rel.is_absolute() or not rel.parts or '\\' in n or any(x in ('..','.') or ':' in x for x in rel.parts):raise ValueError('Unsafe path')
                p=root.joinpath(*rel.parts)
                if not p.is_file() or not p.resolve().is_relative_to(root.resolve()) or hashlib.sha256(p.read_bytes()).hexdigest()!=h:raise ValueError('Cached tool fingerprint mismatch')
            BUNDLED.clear();BUNDLED.update(uassetgui=str(root/'UAssetGUI.exe'),repak=str(root/'repak.exe'))
            return dict(BUNDLED)
        except (OSError,ValueError,KeyError,TypeError):continue
    return {}
