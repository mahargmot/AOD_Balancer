"""Entity roster and inline balance editor."""
from __future__ import annotations
import copy,json,math,threading,tkinter as tk,webbrowser
from tkinter import ttk,messagebox
from pathlib import Path,PurePosixPath
import core,editor,friendly,toolsetup,links

class RosterApp(editor.App):
    def __init__(self):
        super().__init__()
        self.title('Age of Darkness | Balance Editor V6.4');self.geometry('1350x880')
        self.entities=friendly.entities(self.store);self.panels={}
        for cat,title in [('CampaignUnits','Campaign Units'),('Buildings','Buildings'),('PlayerUnits','Player Units'),('NightmareUnits','Nightmares (Enemies)')]:
            self.create_roster(cat,title)
        self.share=ttk.Frame(self.nb,padding=22);self.nb.add(self.share,text='Share with friends');self.create_share()
        setup_buttons=ttk.Frame(self.setup);setup_buttons.grid(row=10,column=0,columnspan=3,sticky='ew',pady=5)
        ttk.Label(setup_buttons,text='Repak and UAssetGUI are built into the standalone EXE.').pack(side='left')
        if toolsetup.BUNDLED:ttk.Button(setup_buttons,text='Open bundled tool notices',command=lambda:self.open_folder(Path(toolsetup.BUNDLED['repak']).parent/'Notices')).pack(side='left',padx=5)
        self.nb.bind('<<NotebookTabChanged>>',self.tab_changed)
        self.nb.select(self.panels['PlayerUnits']['frame'])
        self.refresh_all_rosters()
    def tab_changed(self,_=None):
        self.cancel_inline()
        if self.busy:return
        for cat,p in self.panels.items():
            if self.nb.select()==str(p['frame']):self.refresh_entity(cat)
    def create_roster(self,cat,title):
        f=ttk.Frame(self.nb,padding=15);self.nb.insert(0,f,text=title)
        header=ttk.Frame(f);header.pack(fill='x')
        ttk.Label(header,text=title,font=('Segoe UI',17,'bold')).pack(side='left')
        ttk.Button(header,text='Index all / retry…',command=self.index_gameplay).pack(side='right',padx=6)
        ttk.Label(f,text=('Campaign-specific asset variants. Availability varies by mission.' if cat=='CampaignUnits' else 'Linked values update Survival and Multiplayer when a matching counterpart exists.'),style='Muted.TLabel').pack(anchor='w',pady=(4,12))
        pane=ttk.Panedwindow(f,orient='horizontal');pane.pack(fill='both',expand=True)
        left=ttk.Frame(pane);right=ttk.Frame(pane);pane.add(left,weight=1);pane.add(right,weight=3)
        search=tk.StringVar();entry=ttk.Entry(left,textvariable=search);entry.pack(fill='x',pady=(0,8))
        ttk.Label(left,text='Search name',style='Muted.TLabel').pack(anchor='w')
        treeframe=ttk.Frame(left);treeframe.pack(fill='both',expand=True)
        tree=ttk.Treeview(treeframe,show='tree headings',columns=() if cat=='Buildings' else ('mode',),selectmode='browse')
        tree.heading('#0',text='Name');tree.column('#0',width=245)
        if cat!='Buildings':tree.heading('mode',text='Data');tree.column('mode',width=90)
        if cat=='PlayerUnits':tree.tag_configure('roster_section',font=('Segoe UI',10,'bold'),foreground=editor.ACCENT)
        self.treepack(treeframe,tree)
        name=tk.StringVar(value='Choose an entry');status=tk.StringVar(value='')
        ttk.Label(right,textvariable=name,font=('Segoe UI',17,'bold')).pack(anchor='w')
        ttk.Label(right,textvariable=status,style='Muted.TLabel',wraplength=850).pack(anchor='w',pady=(4,7))
        toolbar=ttk.Frame(right);toolbar.pack(fill='x',pady=(0,8))
        mode=tk.StringVar(value='Both')
        ttk.Button(toolbar,text='Load statistics',command=lambda:self.load_entity(cat)).pack(side='left',padx=5)
        ttk.Button(toolbar,text='Reset selected',command=lambda:self.reset_entity_stat(cat)).pack(side='left',padx=5)
        sub=ttk.Notebook(right);sub.pack(fill='both',expand=True)
        views={}
        sub.bind('<<NotebookTabChanged>>',lambda _:self.cancel_inline())
        for section in ('Stats','Advanced'):
            tab=ttk.Frame(sub,padding=5);sub.add(tab,text=section)
            t=ttk.Treeview(tab,show='headings',columns=('stat','original','new','detail') if cat=='Buildings' else ('stat','mode','original','new','detail'),selectmode='browse')
            for col,label,width in [('stat','Statistic',220),('mode','Mode',88),('original','Vanilla',80),('new','New value',95),('detail','Details',210)]:
                if cat=='Buildings' and col=='mode':continue
                t.heading(col,text=label);t.column(col,width=width,stretch=col in ('stat','detail'))
            self.treepack(tab,t)
            t.bind('<ButtonRelease-1>',lambda ev,c=cat,tr=t:self.click_entity_stat(c,tr,ev))
            t.bind('<Return>',lambda _,c=cat:self.edit_entity_stat(c))
            t.bind('<<TreeviewSelect>>',lambda ev,c=cat:self.detail_stat(c))
            views[section]=(tab,t)
        detail=tk.StringVar(value='Click a stat or New value to edit. Enter saves; Tab moves next; Escape cancels.')
        ttk.Label(right,textvariable=detail,style='Muted.TLabel',wraplength=850).pack(anchor='w',pady=(8,0))
        self.panels[cat]={'frame':f,'search':search,'tree':tree,'name':name,'status':status,'mode':mode,'sub':sub,'views':views,'detail':detail,'items':{},'hide_mode':cat=='Buildings'}
        search.trace_add('write',lambda *_:self.refresh_roster(cat))
        tree.bind('<<TreeviewSelect>>',lambda _:self.refresh_entity(cat))
    def refresh_roster(self,cat):
        if self.busy:return
        p=self.panels[cat];tree=p['tree'];old=tree.selection();query=p['search'].get().casefold().split()
        section_ids=('section:regular','section:heroes')
        expanded={iid:bool(tree.item(iid,'open')) for iid in section_ids if tree.exists(iid)}
        tree.delete(*tree.get_children())
        matches=[(key,e) for key,e in sorted(self.entities.items(),key=lambda kv:kv[1]['name'].casefold())
                 if e['category']==cat and all(s in (e['name']+' '+e['group']).casefold() for s in query)]
        selectable=[]
        def add(parent,key,e):
            modes='SP + MP' if len(e['modes'])==2 else {'Survival':'SP','Multiplayer':'MP','Shared':'Shared','Campaign':'Campaign'}[e['modes'][0]]
            tree.insert(parent,'end',iid=key,text=e['name'],values=() if cat=='Buildings' else (modes,))
            selectable.append(key)
        if cat=='PlayerUnits':
            for section,title,heroes in zip(section_ids,('Regular Units','Heroes'),(False,True)):
                members=[(key,e) for key,e in matches if (e['group'] in friendly.SURVIVAL_HEROES)==heroes]
                if not members:continue
                tree.insert('','end',iid=section,text=title,open=bool(query) or expanded.get(section,True),tags=('roster_section',))
                for key,e in members:add(section,key,e)
        else:
            for key,e in matches:add('',key,e)
        if old and old[0] in selectable:
            tree.selection_set(old[0])
        elif selectable:
            tree.selection_set(selectable[0])
            tree.see(selectable[0])
        self.refresh_entity(cat)
    def refresh_all_rosters(self):
        if hasattr(self,'panels'):
            for cat in self.panels:self.refresh_roster(cat)
    def current(self,cat):
        p=self.panels[cat];s=p['tree'].selection()
        return self.entities.get(s[0]) if s else None
    def in_mode(self,asset,mode):
        return mode=='Both' or self.store.assets[asset]['mode']==mode
    def refresh_entity(self,cat):
        if self.busy or not hasattr(self,'panels') or cat not in self.panels:return
        p=self.panels[cat];e=self.current(cat);p['items']={}
        for _,t in p['views'].values():
            if getattr(self,'_inline',None):self.cancel_inline(t)
            t.delete(*t.get_children())
        if not e:
            p['name'].set('Select an entry' if p['tree'].get_children() else 'No matching entries')
            p['status'].set('');p['detail'].set('')
            return
        p['name'].set(e['name']);mode=p['mode'].get()
        assets=[a for a in e['assets'] if self.in_mode(a,mode) and friendly.is_gameplay(a)]
        indexed=self.store.indexed();ready=[a for a in assets if a in indexed]
        state=f'{len(ready)}/{len(assets)} gameplay files loaded. '
        if len(ready)<len(assets):state+='Click Load statistics to reveal additional values. '
        if not assets and e['modes']!=['Shared']:state+='No files for selected mode in archive. '
        if cat!='Buildings':state+='Available data: '+', '.join(e['modes'])+'. '
        p['status'].set(state);p['detail'].set('Click a stat or New value to edit. Enter saves; Tab moves next; Escape cancels.')
        masters=friendly.master_for_entity(e,self.rowdata)
        claimed={core.target_id(t):r for r in self.rowdata for ts in r['groups'].values() for t in ts}
        raw=[]
        for a in ready:raw+=self.store.query(asset=a,limit=100000)
        try:projectile_rows=friendly.linked_projectiles(self.store,ready) if cat!='CampaignUnits' else []
        except Exception as ex:self.log('Projectile reference inspection: '+str(ex));projectile_rows=[]
        for t in projectile_rows:
            r=claimed.get(core.target_id(t))
            if r and r not in masters:masters.append(r)
            elif not r:raw.append(t)
        for r in masters:
            if mode not in ('Both',r['mode']) and r['mode']!='Shared':continue
            k=r['key']
            try:
                v=float(self.vars[k,'base'].get());parts=[]
                for g,l in [('tower','Tower'),('emboldened','Embold.'),('horrified','Horr.'),('variants','Variant')]:
                    if (k,g) in self.vars:parts.append(l+' '+editor.fmt(round(v*float(self.vars[k,g].get()),4)))
                info='  /  '.join(parts) or 'Mapped base control'
            except Exception:v='Invalid';info='Check base values'
            label=('Attack damage' if r['stat']=='Damage' else r['stat'])+(' ('+r['unit']+')' if r['unit'] not in (e['name'],'Impaler' if e['group']=='Human_Ballista' else e['name']) else '')
            self.add_stat(p,'Stats',{'master':r},label,r['mode'],r.get('vanilla_display',r['original']),v,info)
            for g,default in r['defaults'].items():
                if g!='base':self.add_stat(p,'Advanced',{'master':r,'group':g},label+' — '+g+' multiplier',r['mode'],default,self.vars[k,g].get(),'Multiplier relative to base')
        seen=set();ctx=links.LinkContext(self.store)
        for t in raw:
            k=core.target_id(t)
            if k in claimed or k in seen:continue
            try:targets,status=ctx.targets(t)
            except Exception as ex:targets,status=[t],'Mapping error';self.log(str(ex))
            # A raw edit must never touch a known master-controlled field.
            if any(core.target_id(q) in claimed for q in targets):continue
            for q in targets:seen.add(core.target_id(q))
            t=targets[0];section,label=friendly.property_section(t)
            if t.get('friendly'):
                label=t['friendly']
                section='Stats' if any(x in label.casefold() for x in ('damage','shred')) and not any(x in label.casefold() for x in ('duration','dps','over time')) else 'Advanced'
            orig=targets[0]['original'] if all(q['original']==targets[0]['original'] for q in targets) else ' / '.join(('MP ' if self.store.assets[q['asset']]['mode']=='Multiplayer' else 'SP ')+editor.fmt(q['original']) for q in targets)
            new=ctx.group_value(targets,self.edits)
            detail='Linked • same value in both modes' if status=='Both' else 'Shared game asset' if status=='Shared' else status
            if cat=='Buildings' and status not in ('Both','Shared','Mapping error','Waiting for counterpart'):detail='Original building asset'
            self.add_stat(p,section,{'raw':t,'targets':targets,'status':status},label,status,orig,new,detail)
        # If no stats for a section, keep clear empty table rather than fictional values.
    def add_stat(self,p,section,item,label,mode,vanilla,new,details):
        t=p['views'][section][1];key=section+':'+str(len(p['items']))
        p['items'][key]=item
        values=(label,editor.fmt(vanilla),editor.fmt(new),details) if p.get('hide_mode') else (label,mode,editor.fmt(vanilla),editor.fmt(new),details)
        t.insert('','end',iid=key,values=values)
    def selected_item(self,cat):
        p=self.panels[cat]
        section=next((s for s,(tab,t) in p['views'].items() if str(tab)==p['sub'].select()),None)
        if section is None:return None
        t=p['views'][section][1];sel=t.selection()
        return p['items'].get(sel[0]) if sel else None
    def detail_stat(self,cat):
        if self.busy:return
        p=self.panels[cat];item=self.selected_item(cat)
        if not item:return
        if 'raw' in item:
            t=item['raw'];p['detail'].set(item.get('status','')+' | '+ ' / '.join(q['asset'] for q in item.get('targets',[t]))+' | '+t['label'])
        else:
            r=item['master'];p['detail'].set('Mapped '+r['unit']+' '+r['stat']+'; click to edit; variants scale automatically.')
    def load_entity(self,cat):
        if not self.guard():return
        e=self.current(cat)
        if not e:return
        mode=self.panels[cat]['mode'].get()
        assets=[a for a in e['assets'] if self.in_mode(a,mode) and friendly.is_gameplay(a)]
        # Shared projectile virtual entries already loaded from seed.
        if not assets:self.refresh_entity(cat);return
        self.load_batch(assets,cat)
    def index_gameplay(self):
        if not self.guard():return
        assets=list(self.store.assets)
        assets.sort(key=lambda a:(not friendly.is_gameplay(a),a.casefold()))
        if not messagebox.askyesno('Index gameplay data',f'Convert {len(assets)} gameplay files (already cached files are skipped). This can take a while. Continue?'):return
        self.load_batch(assets,None)
    def load_batch(self,assets,cat):
        try:self.collect();cfg=self.config(True,False)
        except Exception as ex:self.error(ex);return
        def done(result):
            self.after_convert(False,result)
            if cat:self.nb.select(self.panels[cat]['frame'])
        self.task(lambda log,stop:self.store.bulk(assets,cfg,log,stop),done)
    def click_entity_stat(self,cat,tree,event):
        iid=self.inline_click_row(tree,event,('stat','new'))
        if iid is not None:self.begin_entity_stat(cat,tree,iid)
    def edit_entity_stat(self,cat):
        p=self.panels[cat]
        tree=next((t for tab,t in p['views'].values() if str(tab)==p['sub'].select()),None)
        if tree is not None and tree.selection():self.begin_entity_stat(cat,tree,tree.selection()[0])
        return 'break'
    def save_master_inline(self,r,group,value):
        current=self.vars[r['key'],group].get()
        old_profile=copy.deepcopy(self.profile)
        try:
            values={g:float(self.vars[r['key'],g].get()) for g in r['defaults']}
            values[group]=float(value)
            core.master_changes([r],{r['key']:values})
            self.vars[r['key'],group].set(editor.fmt(values[group]))
            self.collect();self.persist()
        except Exception:
            self.vars[r['key'],group].set(current)
            self.profile=old_profile
            raise
    def begin_entity_stat(self,cat,tree,iid,quiet=False):
        if not self.guard():return False
        p=self.panels[cat];item=p['items'].get(iid)
        if not item:return False
        if 'master' in item:
            r=item['master'];group=item.get('group','base')
            initial=self.vars[r['key'],group].get()
            apply=lambda value:self.save_master_inline(r,group,value)
        else:
            targets=item['targets'];status=item['status']
            if status in ('Waiting for counterpart','Mapping error'):
                if not quiet:p['detail'].set('Load statistics for both mode assets before editing this field.')
                return False
            try:initial=links.LinkContext(self.store).group_value(targets,self.edits)
            except Exception as ex:
                if not quiet:p['detail'].set(str(ex))
                return False
            if isinstance(initial,str):initial=targets[0]['original']
            apply=lambda value:self.save_numeric_updates(links.change_with_variants(self.store,targets,value))
        return self.begin_inline(tree,iid,initial,apply,
            lambda:self.refresh_entity(cat),
            lambda row,direction:self.advance_inline(tree,row,direction,
                lambda nextrow,quiet=False:self.begin_entity_stat(cat,tree,nextrow,quiet)),
            p['detail'].set)
    def reset_entity_stat(self,cat):
        if not self.guard():return
        item=self.selected_item(cat)
        if not item:return
        if 'master' in item:
            r=item['master'];g=item.get('group','base');self.vars[r['key'],g].set(editor.fmt(r['defaults'][g]))
        else:
            if item['status'] in ('Waiting for counterpart','Mapping error'):messagebox.showinfo('Index required','Load both modes before resetting.');return
            try:
                targets=item['targets'];ctx=links.LinkContext(self.store)
                reset=list(targets)
                for group,_ in links.variant_groups(self.store,targets,ctx):reset.extend(group)
                for q in reset:self.edits.pop(core.target_id(q),None)
            except Exception as ex:self.error(ex);return
        try:self.collect();self.persist();self.refresh_entity(cat)
        except Exception as ex:self.error(ex)
    def create_share(self):
        ttk.Label(self.share,text='Share a balance configuration',font=('Segoe UI',18,'bold')).pack(anchor='w')
        ttk.Label(self.share,text='Generate a compact code containing your master values and indexed edits. No tool paths, personal data, or game files are included in the code.',wraplength=900,style='Muted.TLabel').pack(anchor='w',pady=(5,14))
        self.codetext=tk.Text(self.share,background=editor.PANEL,foreground=editor.TEXT,insertbackground=editor.TEXT,relief='flat',font=('Consolas',11),height=10,wrap='char')
        self.codetext.pack(fill='x')
        btn=ttk.Frame(self.share);btn.pack(fill='x',pady=10)
        ttk.Button(btn,text='Generate & copy code',style='Accent.TButton',command=self.generate_share).pack(side='left')
        ttk.Button(btn,text='Paste code',command=self.paste_share).pack(side='left',padx=5)
        ttk.Button(btn,text='Load code…',command=self.load_share).pack(side='left')
        ttk.Button(btn,text='Copy verified PAK checksum',command=self.copy_checksum).pack(side='left',padx=5)
        ttk.Label(self.share,text='For multiplayer, send your friend the exact same built PAK and compare SHA256. Matching settings codes reproduce the settings, but separate builds may have different binary hashes.',wraplength=950,style='Muted.TLabel').pack(anchor='w',pady=10)
    def generate_share(self):
        if not self.guard():return
        try:
            self.collect();self.persist();code=friendly.share_code(self.store,self.profile,self.edits)
            self.codetext.delete('1.0','end');self.codetext.insert('1.0',code)
            self.clipboard_clear();self.clipboard_append(code);self.update_idletasks()
            messagebox.showinfo('Copied','Settings code copied to clipboard.')
        except Exception as ex:self.error(ex)
    def paste_share(self):
        try:self.codetext.delete('1.0','end');self.codetext.insert('1.0',self.clipboard_get())
        except tk.TclError:messagebox.showinfo('Clipboard','No text to paste.')
    def load_share(self):
        if not self.guard():return
        try:p=friendly.decode_share(self.store,self.codetext.get('1.0','end'));cfg=self.config()
        except Exception as ex:self.error(ex);return
        if not messagebox.askyesno('Load settings code',f'Validate {len(p["master"])} master settings and {len(p["indexed"])} indexed edits, converting needed assets. Replace current edits if validation succeeds?'):return
        def done(result):
            self.profile,self.edits=result;self.render_master();self.persist();self.refresh_all_rosters();self.nb.select(self.share);messagebox.showinfo('Loaded','Settings loaded. Build the PAK when ready.')
        self.task(lambda log,stop:friendly.validate_share(self.store,p,cfg,log,stop),done)
    def copy_checksum(self):
        if not self.last_pak or not self.last_pak.is_file():messagebox.showinfo('No verified build','Build a verified PAK in this session first.');return
        self.clipboard_clear();self.clipboard_append(core.sha(self.last_pak));messagebox.showinfo('Copied','Verified PAK SHA256 copied.')
    # Keep the roster panels current after core operations.
    def after_convert(self,sp=False,result=None):
        super().after_convert(sp,result);self.refresh_all_rosters()
    def reset_all(self):
        super().reset_all();self.refresh_all_rosters()
    def reset_master(self):
        super().reset_master();self.refresh_all_rosters()
    def load_preset(self):
        super().load_preset();self.refresh_all_rosters()
if __name__=='__main__':
    try:RosterApp().mainloop()
    except Exception as ex:
        import traceback;traceback.print_exc()
        try:messagebox.showerror('Startup error',str(ex))
        except Exception:pass
        raise
