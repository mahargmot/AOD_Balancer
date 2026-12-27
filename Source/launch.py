"""First-run bootstrap and background indexing for the standalone Windows build."""
from __future__ import annotations
import sys, os, queue, threading, traceback, tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
import core, startup, toolsetup, editor, roster, friendly

class ReleaseApp(roster.RosterApp):
    def __init__(self):
        self.indexing=False
        super().__init__()
        self.after(300,self.auto_index)
    def guard(self):
        if self.indexing:
            messagebox.showinfo('Indexing','You can browse indexed values now. Wait for indexing or click Cancel task before making edits or building.')
            return False
        return super().guard()
    def close(self):
        if self.indexing:
            messagebox.showinfo('Indexing','Click Cancel task first. Already indexed files will be retained.');return
        super().close()
    def config(self,do_validate=False,need_repak=True):
        cfg=super().config(do_validate,need_repak)
        if do_validate:startup.check_current(self.store,cfg.get('mods'))
        return cfg
    def auto_index(self):
        ready=self.store.indexed()
        ordered=friendly.startup_assets(self.store)
        remaining=[a for a in ordered if a not in ready]
        if not remaining:
            self.topstatus.set(f'Primary index ready • {len(ready)} / {len(self.store.assets)} total')
            return
        # Auto-index only gameplay assets for the normal rosters. Full indexing is optional.
        self.log(f'Quick index: {len(ordered)} primary gameplay assets; use Index all / retry for all {len(self.store.assets)}.')
        cfg=self.config(True,False);self.indexing=True;self.stop.clear()
        self.buildbutton.configure(state='disabled');self.cancel.configure(state='normal')
        self.nb.tab(self.balance,state='disabled')
        q=queue.Queue()
        def work():
            try:q.put(('done',self.store.bulk(ordered,cfg,lambda s:q.put(('log',s)),self.stop)))
            except Exception as e:q.put(('done','Indexing stopped: '+str(e)))
        threading.Thread(target=work,daemon=True).start()
        def poll():
            try:
                while True:
                    k,v=q.get_nowait();self.log(v)
                    if k=='done':
                        self.indexing=False;self.cancel.configure(state='disabled');self.buildbutton.configure(state='normal');self.nb.tab(self.balance,state='normal')
                        self.after_convert(False,v)
                        done_ready=self.store.indexed()
                        self.topstatus.set(f'{len(done_ready.intersection(ordered))} / {len(ordered)} primary • {len(done_ready)} total')
                        return
            except queue.Empty:pass
            now_ready=self.store.indexed()
            self.topstatus.set(f'Quick index… {len(now_ready.intersection(ordered))} / {len(ordered)}')
            for cat,p in self.panels.items():
                if self.nb.select()==str(p['frame']):self.refresh_entity(cat)
            self.after(3000,poll)
        poll()

class Setup(tk.Tk):
    def __init__(self,store):
        super().__init__();self.store=store;self.result=None;self.working=False;self.stop=threading.Event();self.events=queue.Queue()
        self.title('AOD Balance Editor | First-time setup');self.geometry('790x520');self.minsize(700,460);self.configure(bg=editor.BG)
        style=ttk.Style(self);style.theme_use('clam');style.configure('.',background=editor.BG,foreground=editor.TEXT,font=('Segoe UI',10))
        style.configure('TButton',background=editor.PANEL,foreground=editor.TEXT,padding=8);style.configure('TEntry',fieldbackground=editor.FIELD,foreground=editor.TEXT)
        frame=ttk.Frame(self,padding=24);frame.pack(fill='both',expand=True)
        ttk.Label(frame,text='Set up AOD Balance Editor',font=('Segoe UI',21,'bold')).grid(row=0,column=0,columnspan=3,sticky='w',pady=(0,12))
        ttk.Label(frame,text='Find the installed game, verify its original gameplay files, and prepare your local index. No game files are modified.',wraplength=710).grid(row=1,column=0,columnspan=3,sticky='w',pady=(0,18))
        saved=core.read(store.home/'Session.json') if (store.home/'Session.json').is_file() else {}
        self.cfg=saved.get('settings',{})
        detected=startup.game_root(self.cfg.get('mods','')) if self.cfg.get('mods') else None
        detected=detected or startup.find_game()
        self.game=tk.StringVar(value=str(detected) if detected else '');self.source=tk.StringVar()
        self.uasset=tk.StringVar(value=toolsetup.BUNDLED.get('uassetgui') or self.cfg.get('uassetgui',toolsetup.locate(core.APP_HOME,'UAssetGUI.exe')))
        self.repak=tk.StringVar(value=toolsetup.BUNDLED.get('repak') or self.cfg.get('repak',toolsetup.locate(core.APP_HOME,'repak.exe')))
        for i,(name,var,kind) in enumerate([('Game folder',self.game,'dir'),('Raw export ZIP (optional)',self.source,'zip')],2):
            ttk.Label(frame,text=name).grid(row=i,column=0,sticky='w',pady=6)
            ttk.Entry(frame,textvariable=var).grid(row=i,column=1,sticky='ew',padx=8)
            def browse(v=var,k=kind):
                path=filedialog.askdirectory(parent=self) if k=='dir' else filedialog.askopenfilename(parent=self,filetypes=[('ZIP archive','*.zip')] if k=='zip' else [('Executable','*.exe')])
                if path:v.set(path)
            ttk.Button(frame,text='Browse',command=browse).grid(row=i,column=2)
        ttk.Label(frame,text='UAssetGUI, Repak and the portable .NET runtime are included. An optional local export replaces PAK extraction if the original files cannot be read.',wraplength=710).grid(row=6,column=0,columnspan=3,sticky='w',pady=(8,10))
        self.log=tk.Text(frame,height=8,bg=editor.PANEL,fg=editor.TEXT,relief='flat',wrap='word',state='disabled');self.log.grid(row=7,column=0,columnspan=3,sticky='nsew')
        self.go=ttk.Button(frame,text='Verify & open editor',command=self.begin);self.go.grid(row=8,column=1,sticky='e',pady=(10,0));ttk.Button(frame,text='Cancel',command=self.cancel).grid(row=8,column=2,pady=(10,0))
        frame.columnconfigure(1,weight=1);frame.rowconfigure(7,weight=1)
        self.protocol('WM_DELETE_WINDOW',self.cancel);self.after(80,self.poll)
        self.add('Found game: '+str(detected) if detected else 'Select the Age of Darkness installation folder.')
    def add(self,s):
        self.log.configure(state='normal');self.log.insert('end',s+'\n');self.log.see('end');self.log.configure(state='disabled')
    def cancel(self):
        if self.working:self.stop.set();self.add('Cancelling after active processes finish…')
        else:self.destroy()
    def begin(self):
        if self.working:return
        root=startup.game_root(self.game.get())
        if not root:messagebox.showerror('Game folder','Choose the installation containing Achilles/Content/Paks.',parent=self);return
        cfg={'uassetgui':self.uasset.get(),'repak':self.repak.get(),'engine':'VER_UE4_26','mapping':'','mods':str(root/'Achilles/Content/Paks/~mods')}
        source=self.source.get().strip();missing=[k for k in ('uassetgui','repak') if not Path(cfg[k]).is_file()]
        if missing:messagebox.showerror('Incomplete bundle','Rebuild with the offline tool payload. No downloads are performed by the editor.',parent=self);return
        if source and not Path(source).is_file():messagebox.showerror('Source ZIP','Select a valid local export ZIP.',parent=self);return
        if source and not messagebox.askyesno('Use local export','The ZIP will be checked against the supported asset hashes, but cannot independently establish that your live game has those exact files. Use this only if it was exported from your current installation. Continue?',parent=self):return
        self.working=True;self.stop.clear();self.go.configure(state='disabled')
        def log(s):self.events.put(('log',s))
        def work():
            try:
                if self.stop.is_set():raise RuntimeError('Cancelled')
                marker=self.store.cache/'Source.json'
                if not startup.ready(self.store,root):
                    # New source signature: never trust previous index until local originals are checked.
                    if marker.exists():marker.unlink()
                    sig=startup.signature(root)
                    if source:startup.import_zip(self.store,source,log,self.stop)
                    else:startup.extract_game(self.store,root,cfg['repak'],log,self.stop)
                    if startup.signature(root)!=sig:raise ValueError('The game PAKs changed during setup. Retry after Steam finishes updating.')
                    for a in startup.mandatory(self.store):
                        if self.stop.is_set():raise RuntimeError('Cancelled')
                        log('Preparing '+Path(a).stem);self.store.convert(a,cfg,log)
                    self.store.master()
                    core.write(marker,{'signature':sig,'catalog':self.store.catalog['archive_sha256'],'source':'local export' if source else 'local PAKs'})
                session=self.store.home/'Session.json';saved=core.read(session) if session.exists() else {}
                core.write(session,{**saved,'settings':cfg})
                self.events.put(('done',True))
            except Exception as e:self.events.put(('error',str(e)))
        threading.Thread(target=work,daemon=True).start()
    def poll(self):
        try:
            while True:
                k,v=self.events.get_nowait()
                if k=='log':self.add(v)
                elif k=='error':
                    self.working=False;self.go.configure(state='normal');self.add('ERROR: '+v)
                    messagebox.showerror('Setup paused',v+'\n\nIf PAK extraction is unavailable, select your own raw export ZIP and retry.',parent=self)
                else:self.result=True;self.destroy();return
        except queue.Empty:pass
        self.after(80,self.poll)

def main():
    core.APP_HOME.mkdir(parents=True,exist_ok=True)
    # Prevent two instances from writing the same local cache.
    lock=open(core.APP_HOME/'editor.lock','a+b')
    if os.name=='nt':
        import msvcrt
        lock.seek(0);lock.write(b'0');lock.flush();lock.seek(0)
        try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:
            lock.close();messagebox.showinfo('Already running','Close the other AOD Balance Editor instance first.');return
    try:
        tools=toolsetup.activate_bundle(core.ROOT,core.APP_HOME)
        if not tools and not getattr(sys,'frozen',False):
            print('Preparing verified offline tools for this source installation…',flush=True)
            import prepare_bundle
            prepare_bundle.main()
            tools=toolsetup.activate_bundle(core.ROOT,core.APP_HOME)
        if not tools:
            raise ValueError('Offline tool payload missing. Run the Windows build script or Prepare_Offline_Tools.bat first.')
        store=core.Store();session=store.home/'Session.json';saved=core.read(session) if session.exists() else {}
        saved.setdefault('settings',{}).update(tools);core.write(session,saved)
        cfg=saved.get('settings',{});root=startup.game_root(cfg['mods']) if cfg.get('mods') else None
        if not (root and startup.ready(store,root) and all(Path(cfg.get(k,'')).is_file() for k in ('uassetgui','repak'))):
            wizard=Setup(store);wizard.mainloop()
            if not wizard.result:return
        ReleaseApp().mainloop()
    finally:lock.close()

if __name__=='__main__':
    try:main()
    except Exception as e:
        traceback.print_exc()
        messagebox.showerror('AOD Balance Editor',str(e))
