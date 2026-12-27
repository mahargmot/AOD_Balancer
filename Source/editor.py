"""Windows desktop front end. Python 3.10+ with Tkinter; no pip packages."""
from __future__ import annotations
import copy, json, os, queue, threading, traceback, tkinter as tk
from tkinter import ttk, messagebox, filedialog
from pathlib import Path
import core,toolsetup

BG='#17232e'; PANEL='#223240'; TEXT='#e6edf3'; MUTED='#a5b7c6'; ACCENT='#53d0be'; FIELD='#314554'
def fmt(v):
    if isinstance(v,float):return repr(v)
    return str(v)
def profile_key(t):return core.target_id(t)
class App(tk.Tk):
    def __init__(self):
        super().__init__();self.title('Age of Darkness | Balance Editor V6.4');self.geometry('1320x850');self.minsize(990,690);self.configure(bg=BG)
        self.store=core.Store()
        self.session=self.store.home/'Session.json'
        user=Path.home()
        defaults={'uassetgui':toolsetup.locate(core.APP_HOME,'UAssetGUI.exe'),'repak':toolsetup.locate(core.APP_HOME,'repak.exe'),'mods':toolsetup.mods_path(),'engine':'VER_UE4_26','mapping':''}
        saved=core.read(self.session) if self.session.exists() else {}
        self.settings={**defaults,**saved.get('settings',{}),**toolsetup.BUNDLED}
        self.profile=saved.get('master',{});self.edits=saved.get('indexed',{})
        self._inline=None;self.last_pak=None;self.busy=False;self.stop=threading.Event();self.events=queue.Queue();self.vars={};self.rowdata=[]
        self.style=ttk.Style(self);self.style.theme_use('clam')
        self.style.configure('.',background=BG,foreground=TEXT,font=('Segoe UI',10))
        self.style.configure('TFrame',background=BG);self.style.configure('TLabel',background=BG,foreground=TEXT)
        self.style.configure('Muted.TLabel',foreground=MUTED);self.style.configure('Title.TLabel',font=('Segoe UI',21,'bold'),foreground=TEXT)
        self.style.configure('TButton',background=PANEL,foreground=TEXT,borderwidth=0,padding=(10,7))
        self.style.map('TButton',background=[('active',FIELD),('disabled',BG)],foreground=[('disabled',MUTED)])
        self.style.configure('Accent.TButton',background=ACCENT,foreground='#102b30',font=('Segoe UI',10,'bold'))
        self.style.map('Accent.TButton',background=[('active','#82e1d5')],foreground=[('disabled',MUTED)])
        self.style.configure('TEntry',fieldbackground=FIELD,foreground=TEXT,insertcolor=TEXT)
        self.style.configure('TCombobox',fieldbackground=FIELD,foreground=TEXT,arrowcolor=TEXT)
        self.style.map('TCombobox',fieldbackground=[('readonly',FIELD)],foreground=[('readonly',TEXT)])
        self.style.configure('TNotebook',background=BG,borderwidth=0);self.style.configure('TNotebook.Tab',background=PANEL,foreground=MUTED,padding=(18,10));self.style.map('TNotebook.Tab',background=[('selected',FIELD)],foreground=[('selected',TEXT)])
        self.style.configure('Treeview',background=PANEL,fieldbackground=PANEL,foreground=TEXT,rowheight=25,borderwidth=0)
        self.style.configure('Treeview.Heading',background=FIELD,foreground=TEXT,font=('Segoe UI',10,'bold'));self.style.map('Treeview',background=[('selected','#35666b')])
        bar=ttk.Frame(self,padding=(20,14));bar.pack(fill='x')
        ttk.Label(bar,text='AOD Balance Editor',style='Title.TLabel').pack(side='left')
        self.topstatus=tk.StringVar(value='Ready');ttk.Label(bar,textvariable=self.topstatus,style='Muted.TLabel').pack(side='right')
        self.nb=ttk.Notebook(self);self.nb.pack(fill='both',expand=True,padx=20,pady=(0,12))
        self.balance=ttk.Frame(self.nb,padding=14);self.browser=ttk.Frame(self.nb,padding=14);self.setup=ttk.Frame(self.nb,padding=14)
        self.nb.add(self.balance,text='Time');self.nb.add(self.browser,text='Advanced assets');self.nb.add(self.setup,text='Tools & build')
        self.create_setup();self.create_browser();self.render_master()
        foot=ttk.Frame(self,padding=(20,0,20,12));foot.pack(fill='x')
        ttk.Button(foot,text='Save preset',command=self.save_preset).pack(side='left')
        ttk.Button(foot,text='Load preset',command=self.load_preset).pack(side='left',padx=5)
        ttk.Button(foot,text='Reset all edits',command=self.reset_all).pack(side='left',padx=5)
        self.cancel=ttk.Button(foot,text='Cancel task',command=self.stop.set,state='disabled');self.cancel.pack(side='right',padx=6)
        self.buildbutton=ttk.Button(foot,text='Build PAK',style='Accent.TButton',command=self.start_build);self.buildbutton.pack(side='right')
        self.after(80,self.poll);self.protocol('WM_DELETE_WINDOW',self.close)
        self.log('Ready. Local original game data is read-only; cached originals are separate from builds.')
        self.refresh_assets()
        self.topstatus.set(f'{len(self.store.indexed())} / {len(self.store.assets)} assets indexed')
    def guard(self):
        if self.busy:messagebox.showinfo('Working','Wait for the active task to finish.');return False
        return True
    def error(self,e):messagebox.showerror('AOD Balance Editor',str(e));self.log('ERROR: '+str(e))
    def log(self,s):
        self.logtext.configure(state='normal');self.logtext.insert('end',str(s)+'\n');self.logtext.see('end');self.logtext.configure(state='disabled')
    def create_setup(self):
        ttk.Label(self.setup,text='Tool paths',font=('Segoe UI',14,'bold')).grid(row=0,column=0,columnspan=3,sticky='w',pady=(0,10))
        self.cfgvars={}
        for i,(key,label) in enumerate([('uassetgui','UAssetGUI.exe'),('repak','repak.exe'),('mods','Game ~mods folder'),('engine','JSON export engine'),('mapping','Optional mapping name/path')],1):
            ttk.Label(self.setup,text=label).grid(row=i,column=0,sticky='w',padx=(0,12),pady=5)
            v=tk.StringVar(value=self.settings[key]);self.cfgvars[key]=v
            ttk.Entry(self.setup,textvariable=v,state='readonly' if key in ('uassetgui','repak') and toolsetup.BUNDLED else 'normal').grid(row=i,column=1,sticky='ew',pady=5)
            if key=='mods':ttk.Button(self.setup,text='Browse',command=lambda k=key:self.browse_tool(k)).grid(row=i,column=2,padx=7)
        ttk.Button(self.setup,text='Save paths & check',command=self.check_paths).grid(row=6,column=1,sticky='w',pady=10)
        ttk.Label(self.setup,text='Build log',font=('Segoe UI',14,'bold')).grid(row=7,column=0,sticky='w',pady=(10,5))
        self.logtext=tk.Text(self.setup,background=PANEL,foreground=TEXT,insertbackground=TEXT,font=('Consolas',10),wrap='word',height=10,state='disabled',relief='flat')
        self.logtext.grid(row=8,column=0,columnspan=3,sticky='nsew')
        tools=ttk.Frame(self.setup);tools.grid(row=9,column=0,columnspan=3,sticky='ew',pady=10)
        ttk.Button(tools,text='Open Builds folder',command=lambda:self.open_folder(self.store.home/'Builds')).pack(side='left')
        ttk.Button(tools,text='Install last verified PAK…',command=self.install_last).pack(side='left',padx=6)
        ttk.Button(tools,text='Remove installed balance PAK…',command=self.remove_pak).pack(side='left',padx=6)
        self.setup.columnconfigure(1,weight=1);self.setup.rowconfigure(8,weight=1)
    def open_folder(self,p):
        p.mkdir(parents=True,exist_ok=True)
        if hasattr(os,'startfile'):os.startfile(p)
        else:messagebox.showinfo('Folder',str(p))
    def browse_tool(self,key):
        p=filedialog.askdirectory() if key=='mods' else filedialog.askopenfilename(filetypes=[('Windows executable','*.exe'),('All files','*.*')])
        if p:self.cfgvars[key].set(p)
    def config(self,do_validate=False,need_repak=True):
        cfg={k:v.get().strip().strip('"') for k,v in self.cfgvars.items()}
        self.settings=cfg
        if do_validate:
            for k in (['uassetgui','repak'] if need_repak else ['uassetgui']):
                if not Path(cfg[k]).is_file():raise ValueError('Set the correct '+k+' executable in Tools & build.')
        return cfg
    def check_paths(self):
        try:
            self.config(True);self.persist()
            self.log('Executables found. Mods folder: '+('found' if Path(self.settings['mods']).is_dir() else 'not found (build-only is allowed).'))
            messagebox.showinfo('Tools','Both executable paths exist. Actual conversion/packing is checked during a build.')
        except Exception as e:self.error(e)
    def persist(self):
        self.config();core.write(self.session,{'settings':self.settings,'master':self.profile,'indexed':self.edits})
    def collect(self):
        for r in self.rowdata:
            k=r['key'];vals={g:self.vars[k,g].get().strip() for g in r['defaults']}
            vals={g:(float(v) if v else r['defaults'][g]) for g,v in vals.items()}
            if vals==r['defaults']:self.profile.pop(k,None)
            else:self.profile[k]=vals
        core.master_changes(self.rowdata,self.profile)
    def render_master(self):
        for w in self.balance.winfo_children():w.destroy()
        # Keep all mapped control variables alive for the roster and builds,
        # but render only the two time settings here.
        self.rowdata=self.store.master();self.vars={};self.previews={}
        for r in self.rowdata:
            vals={**r['defaults'],**self.profile.get(r['key'],{})}
            for g in r['defaults']:self.vars[r['key'],g]=tk.StringVar(value=fmt(vals[g]))
        ttk.Label(self.balance,text='Time',font=('Segoe UI',17,'bold')).pack(anchor='w')
        table=ttk.Frame(self.balance,padding=(0,18));table.pack(anchor='nw',fill='x')
        for c,h in enumerate(('Setting','Vanilla','New value','')):
            ttk.Label(table,text=h,font=('Segoe UI',10,'bold')).grid(row=0,column=c,sticky='w',padx=12,pady=6)
        for i,r in enumerate((r for r in self.rowdata if r['key'] in ('day','night')),1):
            ttk.Label(table,text=r['stat']).grid(row=i,column=0,sticky='w',padx=12,pady=6)
            ttk.Label(table,text=fmt(r.get('vanilla_display',r['original']))).grid(row=i,column=1,sticky='w',padx=12)
            ttk.Entry(table,textvariable=self.vars[r['key'],'base'],width=16).grid(row=i,column=2,padx=12)
            ttk.Button(table,text='Reset',command=lambda rr=r:self.reset_row(rr)).grid(row=i,column=3,padx=12)
    def preview(self,k):
        if k not in self.previews:return
        r=next(r for r in self.rowdata if r['key']==k)
        try:
            b=float(self.vars[k,'base'].get())
            vs=[]
            for g,l in [('tower','T'),('emboldened','E'),('horrified','H'),('variants','V')]:
                if (k,g) in self.vars:vs.append(l+': '+fmt(round(b*float(self.vars[k,g].get()),4)))
            self.previews[k].set('  '.join(vs) or '—')
        except ValueError:self.previews[k].set('Invalid number')
    def reset_row(self,r):
        if not self.guard():return
        for g,v in r['defaults'].items():self.vars[r['key'],g].set(fmt(v))
    def reset_master(self):
        if self.guard() and messagebox.askyesno('Reset','Reset day and night lengths to vanilla?'):
            for r in self.rowdata:
                if r['key'] in ('day','night'):self.reset_row(r)
            self.collect();self.persist()
    def reset_all(self):
        if self.guard() and messagebox.askyesno('Reset all','Clear all master and indexed edits? This does not change the installed PAK.'):
            self.profile={};self.edits={};self.render_master();self.refresh_properties();self.persist()
    def create_browser(self):
        ttk.Label(self.browser,text='Search original assets and numeric properties',font=('Segoe UI',15,'bold')).pack(anchor='w')
        filters=ttk.Frame(self.browser);filters.pack(fill='x',pady=7)
        self.search=tk.StringVar();self.mode=tk.StringVar(value='All');self.cat=tk.StringVar(value='All')
        ttk.Entry(filters,textvariable=self.search,width=40).pack(side='left',fill='x',expand=True)
        ttk.Combobox(filters,textvariable=self.mode,values=['All','Shared','Survival','Multiplayer','Campaign'],state='readonly',width=14).pack(side='left',padx=5)
        ttk.Combobox(filters,textvariable=self.cat,values=['All']+sorted({a['category'] for a in self.store.assets.values()}),state='readonly',width=18).pack(side='left',padx=5)
        ttk.Button(filters,text='Find assets',command=self.refresh_assets).pack(side='left')
        ttk.Button(filters,text='Search all indexed properties',command=self.search_all).pack(side='left',padx=5)
        buttons=ttk.Frame(self.browser);buttons.pack(fill='x',pady=(0,6))
        ttk.Button(buttons,text='Convert selected',command=self.convert_selected).pack(side='left')
        ttk.Button(buttons,text='Convert filtered assets',command=lambda:self.convert_many(self.filtered)).pack(side='left',padx=5)
        ttk.Button(buttons,text='Convert everything',command=lambda:self.convert_many(list(self.store.assets))).pack(side='left')
        ttk.Button(buttons,text='Find SP / MP counterpart',command=self.find_counterpart).pack(side='left',padx=5)
        self.browserstatus=tk.StringVar();ttk.Label(buttons,textvariable=self.browserstatus,style='Muted.TLabel').pack(side='right')
        pane=ttk.Panedwindow(self.browser,orient='horizontal');pane.pack(fill='both',expand=True)
        left=ttk.Frame(pane);right=ttk.Frame(pane);pane.add(left,weight=2);pane.add(right,weight=3)
        self.atree=ttk.Treeview(left,columns=('mode','ready'),show='tree headings',selectmode='extended')
        self.atree.heading('#0',text='Asset');self.atree.column('#0',width=340);self.atree.heading('mode',text='Mode');self.atree.column('mode',width=95);self.atree.heading('ready',text='JSON');self.atree.column('ready',width=45)
        self.treepack(left,self.atree);self.atree.bind('<<TreeviewSelect>>',lambda _:self.refresh_properties())
        self.ptree=ttk.Treeview(right,columns=('original','new','mode'),show='tree headings',selectmode='browse')
        self.ptree.heading('#0',text='Property (click to edit)');self.ptree.column('#0',width=400)
        for col,title,width in [('original','Vanilla',90),('new','New',90),('mode','Mode',90)]:
            self.ptree.heading(col,text=title);self.ptree.column(col,width=width)
        self.treepack(right,self.ptree)
        self.ptree.bind('<ButtonRelease-1>',self.click_property)
        self.ptree.bind('<Return>',lambda _:self.edit_property())
        tools=ttk.Frame(self.browser);tools.pack(fill='x',pady=7)
        ttk.Button(tools,text='Reset selected property',command=self.reset_property).pack(side='left',padx=5)
        self.detail=tk.StringVar(value='Click a property or its New value to edit. Enter saves; Tab saves and moves to the next; Escape cancels.')
        ttk.Label(self.browser,textvariable=self.detail,style='Muted.TLabel',wraplength=1200).pack(anchor='w')
        self.ptree.bind('<<TreeviewSelect>>',lambda _:self.show_detail())
        self.filtered=[];self.all_props=False
    def treepack(self,parent,tree):
        parent.rowconfigure(0,weight=1);parent.columnconfigure(0,weight=1);tree.grid(row=0,column=0,sticky='nsew')
        v=ttk.Scrollbar(parent,orient='vertical',command=lambda *args:self.scroll_inline(tree,'y',*args));v.grid(row=0,column=1,sticky='ns')
        h=ttk.Scrollbar(parent,orient='horizontal',command=lambda *args:self.scroll_inline(tree,'x',*args));h.grid(row=1,column=0,sticky='ew');tree.configure(yscrollcommand=v.set,xscrollcommand=h.set)
        for event in ('<MouseWheel>','<Button-4>','<Button-5>','<Configure>'):
            tree.bind(event,lambda _,t=tree:self.cancel_inline(t),add='+')
    def scroll_inline(self,tree,axis,*args):
        self.cancel_inline(tree)
        (tree.yview if axis=='y' else tree.xview)(*args)
    def cancel_inline(self,tree=None):
        active=getattr(self,'_inline',None)
        if active is None or (tree is not None and active['tree'] is not tree):return
        self._inline=None
        active['entry'].destroy()
    def inline_click_row(self,tree,event,editable_columns):
        # Ignore headings, dividers and whitespace; identify by column ID,
        # not a hardcoded position (building tables omit Mode).
        if tree.identify_region(event.x,event.y) not in ('cell','tree'):return None
        iid=tree.identify_row(event.y);col=tree.identify_column(event.x)
        if iid and col and (col if col=='#0' else tree.column(col,'id')) in editable_columns:return iid
        return None
    def begin_inline(self,tree,iid,initial,apply,refresh,advance,report):
        active=getattr(self,'_inline',None)
        if active and active['tree'] is tree and active['iid']==iid:return True
        self.cancel_inline()
        if not tree.exists(iid):return False
        tree.see(iid);tree.update_idletasks()
        box=tree.bbox(iid,'new')
        if not box:return False
        x,y,w,h=box
        # The New column can be off-screen after clicking a property name.
        if x<0 or x+w>tree.winfo_width():
            first,last=tree.xview()
            width=tree.winfo_width()
            if last>first:
                full=width/(last-first)
                offset=x if x<0 else x+w-width+4
                tree.xview_moveto(max(0,min(1,first+offset/full)))
                tree.update_idletasks()
                box=tree.bbox(iid,'new')
                if not box:return False
                x,y,w,h=box
        if w<=0 or h<=0:return False
        tree.selection_set(iid);tree.focus(iid)
        entry=ttk.Entry(tree)
        entry.insert(0,fmt(initial))
        entry.place(x=x,y=y,width=w,height=h)
        state={'tree':tree,'iid':iid,'entry':entry}
        self._inline=state
        def cancel(_=None):
            if self._inline is state:self.cancel_inline()
            return 'break'
        def finish(direction=0):
            if self._inline is not state:return 'break'
            value=entry.get().strip()
            try:
                if not value:raise ValueError('Enter a number.')
                apply(value)
            except Exception as ex:
                report('Invalid value: '+str(ex))
                entry.focus_set()
                return 'break'
            self.cancel_inline()
            refresh()
            if tree.exists(iid):
                tree.selection_set(iid);tree.focus(iid);tree.see(iid)
            tree.focus_set()
            if direction:advance(iid,direction)
            return 'break'
        entry.bind('<Return>',lambda _:finish())
        entry.bind('<KP_Enter>',lambda _:finish())
        entry.bind('<Tab>',lambda _:finish(1))
        entry.bind('<Shift-Tab>',lambda _:finish(-1))
        entry.bind('<ISO_Left_Tab>',lambda _:finish(-1))
        entry.bind('<Escape>',cancel)
        entry.bind('<FocusOut>',cancel)
        entry.focus_set();entry.selection_range(0,'end')
        report('Enter saves • Tab saves and moves next • Shift+Tab moves back • Escape cancels')
        return True
    def advance_inline(self,tree,iid,direction,begin):
        rows=list(tree.get_children())
        if iid not in rows:return
        index=rows.index(iid)+direction
        while 0<=index<len(rows):
            if begin(rows[index],quiet=True):return
            index+=direction
    def save_numeric_updates(self,updates):
        import links
        claimed={profile_key(q) for r in self.rowdata for ts in r['groups'].values() for q in ts}
        if claimed.intersection(updates):raise ValueError('Use the mapped roster control.')
        old=copy.deepcopy(self.edits);old_profile=copy.deepcopy(self.profile)
        try:
            links.apply(self.edits,updates)
            self.collect()
            self.persist()
        except Exception:
            self.edits=old;self.profile=old_profile
            raise
    def refresh_assets(self):
        if self.busy:return
        indexed=self.store.indexed()
        terms=self.search.get().casefold().split()
        self.filtered=[a for a,x in self.store.assets.items() if (self.mode.get()=='All' or x['mode']==self.mode.get()) and (self.cat.get()=='All' or x['category']==self.cat.get()) and all(t in a.casefold() for t in terms)]
        self.atree.delete(*self.atree.get_children())
        for a in self.filtered:self.atree.insert('','end',iid=a,text=Path(a).stem,values=(self.store.assets[a]['mode'],'✓' if a in indexed else '—'))
        self.browserstatus.set(f'{len(self.filtered)} matching assets | {len(indexed)} indexed')
        self.topstatus.set(f'{len(indexed)} / {len(self.store.assets)} assets indexed')
        self.refresh_properties()
    def refresh_properties(self):
        if self.busy:return
        self.all_props=False;sel=self.atree.selection()
        rows=self.store.query(asset=sel[0]) if sel and sel[0] in self.store.indexed() else []
        self.display_props(rows,False)
    def search_all(self):
        if self.busy:return
        self.all_props=True
        self.display_props(self.store.query(self.search.get(),self.mode.get(),self.cat.get()),True)
    def display_props(self,rows,allprops):
        self.cancel_inline(self.ptree)
        self.ptree.delete(*self.ptree.get_children());self.propmap={}
        claimed={profile_key(t) for r in self.rowdata for ts in r['groups'].values() for t in ts}
        for i,t in enumerate(rows):
            key=profile_key(t);self.propmap[str(i)]=t
            new=self.edits.get(key,{}).get('value','—')
            if key in claimed:new='Master'
            label=(Path(t['asset']).stem+' | ' if allprops else '')+t['label']
            self.ptree.insert('','end',iid=str(i),text=label,values=(fmt(t['original']),fmt(new),self.store.assets[t['asset']]['mode']))
        self.detail.set(f'{len(rows)} numeric properties shown (maximum 2,500). Master-controlled fields are edited in their unit or Time tab.')
    def selected_prop(self):
        s=self.ptree.selection();return self.propmap.get(s[0]) if s else None
    def show_detail(self):
        t=self.selected_prop()
        if t:self.detail.set(t['asset']+'  |  '+t['label']+'  |  '+t['type'])
    def click_property(self,event):
        iid=self.inline_click_row(self.ptree,event,('#0','new'))
        if iid is not None:self.begin_property(iid)
    def edit_property(self):
        selected=self.ptree.selection()
        if selected:self.begin_property(selected[0])
        return 'break'
    def begin_property(self,iid,quiet=False):
        if not self.guard():return False
        t=self.propmap.get(iid)
        if not t:return False
        if profile_key(t) in {profile_key(q) for r in self.rowdata for ts in r['groups'].values() for q in ts}:
            if not quiet:self.detail.set('This value is controlled in the unit roster or Time tab.')
            return False
        import links
        try:
            targets,status=links.LinkContext(self.store).targets(t)
            if status=='Waiting for counterpart':raise ValueError('Index the corresponding mode asset before editing.')
            initial=links.LinkContext(self.store).group_value(targets,self.edits)
            if isinstance(initial,str):initial=targets[0]['original']
        except Exception as ex:
            if not quiet:self.detail.set(str(ex))
            return False
        def apply(value):
            self.save_numeric_updates(links.change_with_variants(self.store,targets,value))
        return self.begin_inline(self.ptree,iid,initial,apply,
            lambda:self.search_all() if self.all_props else self.refresh_properties(),
            lambda row,direction:self.advance_inline(self.ptree,row,direction,self.begin_property),
            self.detail.set)
    def reset_property(self):
        if not self.guard():return
        t=self.selected_prop()
        if t:
            import links
            try:
                targets,status=links.LinkContext(self.store).targets(t)
                if status=='Waiting for counterpart':raise ValueError('Index counterpart before resetting.')
                reset=list(targets)
                for group,_ in links.variant_groups(self.store,targets,links.LinkContext(self.store)):reset.extend(group)
                for q in reset:self.edits.pop(profile_key(q),None)
                self.persist();self.search_all() if self.all_props else self.refresh_properties()
            except Exception as e:self.error(e)
    def find_counterpart(self):
        if not self.guard():return
        sel=self.atree.selection()
        t=self.selected_prop()
        a=t['asset'] if t and self.all_props else sel[0] if sel else None
        if not a:return
        p=Path(a);mode=self.store.assets[a]['mode']
        if mode=='Survival':other=str(p.parent.parent/'Multiplayer'/('MP'+p.name)).replace('\\','/')
        elif mode=='Multiplayer' and p.name.startswith('MP'):other=str(p.parent.parent/'Survival'/p.name[2:]).replace('\\','/')
        else:messagebox.showinfo('Counterpart','This asset is shared, campaign-specific, or does not follow the MP filename convention.');return
        if other not in self.store.assets:messagebox.showinfo('Counterpart','No exact counterpart found in the archive.');return
        self.mode.set('All');self.cat.set('All');self.search.set(Path(other).stem);self.refresh_assets()
        self.atree.selection_set(other);self.atree.see(other);self.refresh_properties()
        self.detail.set('Exact filename counterpart: '+other+' — convert if needed. No property edits were copied.')
    def convert_selected(self):self.convert_many(list(self.atree.selection()))
    def convert_many(self,assets):
        if not self.guard() or not assets:return
        try:self.collect();cfg=self.config(True,False)
        except Exception as e:self.error(e);return
        if len(assets)>20 and not messagebox.askyesno('Bulk conversion',f'Convert {len(assets)} assets? This may take a while; cancel between files. Existing cached JSONs will be reused.'):return
        self.task(lambda log,stop:self.store.bulk(assets,cfg,log,stop),lambda result:self.after_convert(False,result))
    def after_convert(self,sp=False,result=None):
        self.render_master();self.refresh_assets();self.persist()
        if result:self.log(result)
        if sp and self.store.sp_warning:messagebox.showwarning('Survival mapping',self.store.sp_warning+'\nUse the advanced index to inspect the actual schema.')
    def save_preset(self):
        if not self.guard():return
        try:self.collect();p=filedialog.asksaveasfilename(defaultextension='.json',filetypes=[('AOD preset','*.json')])
        except Exception as e:self.error(e);return
        if p:core.write(p,{'schema':3,'master':self.profile,'indexed':self.edits});self.persist()
    def load_preset(self):
        if not self.guard():return
        p=filedialog.askopenfilename(filetypes=[('AOD preset','*.json')])
        if not p:return
        try:
            d=core.read(p)
            if d.get('schema')!=3:raise ValueError('Not a supported AOD preset')
            import friendly
            if not messagebox.askyesno('Load preset','Replace current unsaved edits with this preset and link matched SP/MP fields?'):return
            cfg=self.config(True,False)
            def done(result):
                self.profile,self.edits=result;self.render_master();self.refresh_assets();self.persist()
                if hasattr(self,'refresh_all_rosters'):self.refresh_all_rosters()
            self.task(lambda log,stop:friendly.validate_share(self.store,d,cfg,log,stop),done)
        except Exception as e:self.error(e)
    def task(self,fn,done):
        self.cancel_inline()
        self.busy=True;self.stop.clear();self.buildbutton.configure(state='disabled');self.cancel.configure(state='normal');self.topstatus.set('Working…')
        self.nb.select(self.setup);self.nb.tab(self.balance,state='disabled');self.nb.tab(self.browser,state='disabled')
        def work():
            try:self.events.put(('done',(done,fn(lambda s:self.events.put(('log',s)),self.stop))))
            except Exception as e:self.events.put(('error',str(e)))
        threading.Thread(target=work,daemon=True).start()
    def poll(self):
        try:
            while True:
                kind,value=self.events.get_nowait()
                if kind=='log':self.log(value);continue
                self.busy=False;self.buildbutton.configure(state='normal');self.cancel.configure(state='disabled');self.topstatus.set('Ready');self.nb.tab(self.balance,state='normal');self.nb.tab(self.browser,state='normal')
                if kind=='error':self.error(value)
                else:
                    callback,result=value
                    try:callback(result)
                    except Exception as e:self.error(e)
        except queue.Empty:pass
        self.after(80,self.poll)
    def start_build(self):
        if not self.guard():return
        # Build automatically installs; remind users before starting.
        self.log('Build will automatically install/replace the balance PAK. Close the game for best results.')
        try:
            self.collect();self.persist();cfg=self.config(True)
            profile=json.loads(json.dumps(self.profile));edits=json.loads(json.dumps(self.edits))
        except Exception as e:self.error(e);return
        self.last_pak=None
        self.task(lambda log,stop:core.build(self.store,cfg,profile,edits,log,stop),self.built)
    def built(self,pak):
        self.last_pak=pak;self.log('Verified PAK: '+str(pak));self.log('SHA256: '+core.sha(pak))
        try:
            cfg=self.config(True)
            # Install only our verified output; core.install checks conflicts,
            # backs up the previous mod, and atomically replaces it.
            if not cfg.get('mods'):raise ValueError('Select the game ~mods folder.')
            dest,backup=core.install(self.store,cfg,pak)
            self.log('Automatically installed: '+str(dest))
            if backup:self.log('Previous PAK backup: '+str(backup))
            messagebox.showinfo('Build and install successful','Installed to:\n'+str(dest)+
                ('\nPrevious version backed up.' if backup else '')+'\nRestart the game if it was open.')
        except Exception as e:
            self.log('Automatic installation blocked: '+str(e))
            messagebox.showwarning('Built, not installed','Verified PAK saved at:\n'+str(pak)+'\n\n'+str(e)+
                '\nUse Install last verified PAK after resolving the issue.')
    def install_last(self):
        if not self.guard():return
        if self.last_pak is None:messagebox.showinfo('No verified build','Build a PAK first in this session.');return
        try:cfg=self.config(True);overlap=core.conflicts(cfg,self.last_pak)
        except Exception as e:self.error(e);return
        if overlap:messagebox.showerror('Conflicts — not installed','Overlapping assets:\n'+'\n'.join(overlap[:25]));return
        if not messagebox.askyesno('Install balance mod',f'No overlapping asset paths found.\n\nClose Age of Darkness before continuing.\nInstall {core.PAK} in:\n{cfg["mods"]}\n\nThe old balance PAK will be backed up. Arcade Endless is not changed. Proceed?'):return
        try:
            dest,backup=core.install(self.store,cfg,self.last_pak);self.log('Installed: '+str(dest))
            if backup:self.log('Previous PAK backup: '+str(backup))
            messagebox.showinfo('Installed','Balance mod installed.\nMatch SHA256 with your friend:\n'+core.sha(dest))
        except Exception as e:self.error(e)
    def remove_pak(self):
        if not self.guard():return
        try:
            cfg=self.config()
            if not cfg['mods']:raise ValueError('Set the game mods folder first')
            dest=Path(cfg['mods'])/core.PAK
            if not dest.is_file():raise ValueError('No installed balance PAK found')
            if not messagebox.askyesno('Remove balance mod','Close the game. Move only our balance PAK into Backups and leave Arcade Endless untouched?'):return
            backup=self.store.home/'Backups'/core.utcstamp()/core.PAK;backup.parent.mkdir(parents=True);__import__('shutil').copy2(dest,backup)
            if core.sha(backup)!=core.sha(dest):raise ValueError('Backup checksum failed')
            dest.unlink();self.log('Removed balance PAK; backup: '+str(backup))
        except Exception as e:self.error(e)
    def close(self):
        if self.busy:messagebox.showinfo('Working','Cancel or wait for the current task before closing.');return
        try:self.collect();self.persist()
        except Exception as e:
            if not messagebox.askyesno('Unsaved edits',str(e)+'\nClose without saving these edits?'):return
        self.destroy()
if __name__=='__main__':
    try:App().mainloop()
    except Exception as e:
        traceback.print_exc()
        try:messagebox.showerror('Startup error',str(e))
        except Exception:pass
        raise
