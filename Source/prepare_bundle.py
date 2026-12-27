"""Developer/build-machine only. Prepare offline tool payload from official upstreams."""
import hashlib, io, json, os, re, shutil, struct, tempfile, threading, urllib.request, urllib.parse, zipfile
from pathlib import Path, PurePosixPath
import toolsetup
ROOT=Path(__file__).resolve().parent

def download(url,limit=180_000_000):
    print('Fetching',url,flush=True)
    req=urllib.request.Request(url,headers={'User-Agent':'AODBalanceEditor-build/6'})
    with urllib.request.urlopen(req,timeout=120) as r:
        data=r.read(limit+1)
    if len(data)>limit:raise ValueError('Download too large: '+url)
    return data

def extract_zip(data,dest):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        total=0
        for f in z.infolist():
            p=PurePosixPath(f.filename.replace('\\','/'))
            if p.is_absolute() or any(x in ('..','') or ':' in x for x in p.parts):raise ValueError('Unsafe ZIP entry')
            if f.is_dir():continue
            total+=f.file_size
            if total>400_000_000:raise ValueError('Expanded archive too large')
            out=dest.joinpath(*p.parts);out.parent.mkdir(parents=True,exist_ok=True)
            # Preserve any conflicting license/notice files under separately named copies.
            raw=z.read(f)
            if out.exists() and out.read_bytes()!=raw:
                if any(x in out.name.lower() for x in ('license','notice')):out=out.with_name('desktop-'+out.name)
                else:raise ValueError('Conflicting runtime file: '+str(p))
            out.write_bytes(raw)

def runtime_files(meta,arch):
    release=next((r for r in meta['releases'] if r.get('release-version')==meta['latest-release']),None)
    if not release:raise ValueError('No stable .NET 8 release')
    result=[]
    for component,prefix in [('runtime','dotnet-runtime'),('windowsdesktop','windowsdesktop-runtime')]:
        data=release[component];version=data['version']
        if not re.fullmatch(r'8\.0\.\d+',version):raise ValueError('Unexpected runtime version')
        f=[f for f in data['files'] if f['name']==f'{prefix}-win-{arch}.zip' and f['rid']==f'win-{arch}']
        if len(f)!=1:raise ValueError('Official runtime ZIP absent: '+component)
        url=f[0]['url'];parts=urllib.parse.urlsplit(url)
        if parts.scheme!='https' or parts.hostname not in ('builds.dotnet.microsoft.com','dotnetcli.blob.core.windows.net','download.visualstudio.microsoft.com') or not re.fullmatch(r'[a-fA-F0-9]{128}',f[0]['hash']):raise ValueError('Unverified runtime URL or digest')
        result.append((version,f[0]))
    return result

def pe_arch(path):
    b=path.read_bytes()
    if b[:2]!=b'MZ':raise ValueError('Not a PE executable')
    pos=struct.unpack_from('<I',b,0x3c)[0]
    if b[pos:pos+4]!=b'PE\0\0':raise ValueError('Invalid PE executable')
    machine=struct.unpack_from('<H',b,pos+4)[0]
    if machine not in (0x8664,0x14c):raise ValueError('Unsupported UAssetGUI architecture')
    return 'x64' if machine==0x8664 else 'x86'

def main():
    bundle=ROOT/'Bundle';bundle.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='aod_tools_') as tmp:
        root=Path(tmp)
        # The existing version-pinned downloader validates GitHub paths, sizes,
        # published digests (if available), and executable headers.
        toolsetup.install_tools(root,print,threading.Event())
        tools=root/'Tools';arch=pe_arch(tools/'UAssetGUI.exe')
        notices=tools/'Notices';notices.mkdir()
        for repo,tag,names in [('atenfyr/UAssetGUI','v1.1.0',('LICENSE','NOTICE.md')),('trumank/repak','v0.2.2',('LICENSE-MIT','LICENSE-APACHE'))]:
            for name in names:
                raw=download(f'https://raw.githubusercontent.com/{repo}/{tag}/{name}',1_000_000)
                if not raw.strip():raise ValueError('Missing license text')
                (notices/(repo.split('/')[-1]+'-'+name)).write_bytes(raw)
        meta=json.loads(download('https://builds.dotnet.microsoft.com/dotnet/release-metadata/8.0/releases.json',15_000_000))
        versions=[]
        for version,f in runtime_files(meta,arch):
            raw=download(f['url'])
            if hashlib.sha512(raw).hexdigest().lower()!=f['hash'].lower():raise ValueError('Runtime checksum mismatch')
            extract_zip(raw,tools/'dotnet');versions.append(version)
        if not (tools/'dotnet/dotnet.exe').is_file() or not list((tools/'dotnet/shared/Microsoft.WindowsDesktop.App').glob('*')):raise ValueError('Portable desktop runtime missing')
        # Keep actual upstream license files and third party notices with runtime.
        manifest={'uassetgui':'v1.1.0','repak':'v0.2.2','dotnet':versions,'arch':arch,'files':{}}
        for p in sorted(tools.rglob('*')):
            if p.is_file():manifest['files'][p.relative_to(tools).as_posix()]=hashlib.sha256(p.read_bytes()).hexdigest()
        out=bundle/'payload.part'
        with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
            for p in sorted(tools.rglob('*')):
                if p.is_file():z.write(p,p.relative_to(tools).as_posix())
            z.writestr('bundle_manifest.json',json.dumps(manifest,indent=2))
        os.replace(out,bundle/'payload.zip')
        print('Offline payload ready:',bundle/'payload.zip',flush=True)
        if os.name=='nt':
            import subprocess
            env={k:v for k,v in os.environ.items() if not k.upper().startswith('DOTNET_ROOT')}
            env['DOTNET_ROOT']=str(tools/'dotnet');env['DOTNET_MULTILEVEL_LOOKUP']='0'
            r=subprocess.run([str(tools/'dotnet/dotnet.exe'),'--list-runtimes'],env=env,check=True,capture_output=True,text=True,timeout=30)
            if 'Microsoft.WindowsDesktop.App 8.0.' not in r.stdout:raise ValueError('Bundled desktop runtime smoke test failed')
            subprocess.run([str(tools/'repak.exe'),'--version'],check=True,timeout=30)
            print(r.stdout)
if __name__=='__main__':main()
