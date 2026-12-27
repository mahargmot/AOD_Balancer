"""Link SP/MP numeric properties by reciprocal asset and unique semantic signature."""
from pathlib import PurePosixPath
import core

def counterpart(store,asset):
    mode=store.assets[asset]['mode'];p=PurePosixPath(asset)
    for stem in ('ProjectileConstants_BP','TimeOfDayConstants_BP'):
        sp='Achilles/Content/Code/'+stem+'.uasset'
        mp='Achilles/Content/Code/MultiplayerConstants/MP'+stem+'.uasset'
        if asset in (sp,mp):
            other=mp if asset==sp else sp
            return other if other in store.assets else None
    if mode not in ('Multiplayer','Survival'):return None
    if mode=='Multiplayer':
        name=p.name[2:] if p.name.startswith('MP') else p.name
        candidates=[str(p.parent.parent/'Survival'/name)]
    else:
        candidates=[str(p.parent.parent/folder/name) for folder in ('Multiplayer','Multpliayer') for name in ('MP'+p.name,p.name)]
    other=[a for a in candidates if a in store.assets and store.assets[a]['mode']!=mode]
    return other[0] if len(other)==1 else None

def signature(doc,t,asset):
    # Full named property chain incl array indices and exact property classes.
    # Never guess by ordinal, name similarity or same numeric value.
    p=t['path'];e=doc['Exports'][p[1]];ex=e.get('ObjectName','');stem=PurePosixPath(asset).stem
    if ex==stem:
        ex='object'
    elif ex=='Default__'+stem+'_C':
        ex='class_default'
    elif ex:ex='named:'+ex
    else:return None
    chain=[];obj=doc
    for k in p:
        obj=obj[k]
        if isinstance(obj,dict) and 'Name' in obj and '$type' in obj:
            chain.append((obj['Name'],obj.get('ArrayIndex',0),core.kind(obj)))
    return (ex,tuple(chain)) if chain else None

class LinkContext:
    def __init__(self,store):
        self.store=store;self.ready=store.indexed();self.cache={}
    def get(self,a):
        if a not in self.cache:
            doc=self.store.load(a);rows=self.store.query(asset=a,limit=100000);by={}
            for t in rows:
                sig=signature(doc,t,a)
                if sig is not None:by.setdefault(sig,[]).append(t)
            self.cache[a]=(doc,rows,by)
        return self.cache[a]
    def targets(self,t):
        a=t['asset'];mode=self.store.assets[a]['mode'];other=counterpart(self.store,a)
        if mode=='Shared':return [t],'Shared'
        if not other or counterpart(self.store,other)!=a:return [t],mode+' only'
        if other not in self.ready or a not in self.ready:return [t],'Waiting for counterpart'
        doc,_,by=self.get(a);sig=signature(doc,t,a)
        dest=self.get(other)[2]
        if sig is None or len(by.get(sig,[]))!=1 or len(dest.get(sig,[]))!=1:return [t],mode+' only (unmatched)'
        q=dest[sig][0]
        return sorted([t,q],key=lambda x:self.store.assets[x['asset']]['mode']!='Multiplayer'),'Both'
    def group_value(self,targets,edits):
        edited=[edits[core.target_id(t)]['value'] for t in targets if core.target_id(t) in edits]
        if not edited:return targets[0]['original'] if all(t['original']==targets[0]['original'] for t in targets) else 'Vanilla differs'
        if len(set(edited))>1:return 'Conflict'
        return edited[0]

def change(store,targets,value):
    # Validate all targets before committing either.
    result={}
    for t in targets:
        n=core.get(store.load(t['asset']),t['path'])
        if core.number(n)!=t['original'] or core.kind(n)!=t['type']:raise ValueError('Original property mismatch: '+t['label'])
        v=core.convert_value(n,value)
        result[core.target_id(t)]={**t,'value':0 if v=='+0' else v}
    return result

def apply(edits,updates):
    for k,t in updates.items():
        if t['value']==t['original']:edits.pop(k,None)
        else:edits[k]=t

def normalize(store,raw,cfg,log=lambda s:None,stop=None):
    # Also enforce link semantics for old settings codes, advanced edits and build.
    ready=store.indexed()
    for t in raw.values():
        if t.get('asset') not in store.assets:raise ValueError('Unknown source asset')
        if core.target_id(t) not in raw:raise ValueError('Invalid edit identity')
        a=counterpart(store,t['asset'])
        if a and a not in ready:
            if stop is not None and stop.is_set():raise RuntimeError('Cancelled')
            store.convert(a,cfg,log);ready.add(a)
    ctx=LinkContext(store);result={};seen={}
    for k,t in raw.items():
        if core.target_id(t)!=k:raise ValueError('Invalid edit identity')
        targets,status=ctx.targets(t)
        if status=='Waiting for counterpart':raise ValueError('Index both mode assets before applying this change.')
        updates=change(store,targets,t['value'])
        for dest,update in updates.items():
            if dest in seen and seen[dest]!=update['value']:
                raise ValueError('Conflicting SP/MP values in imported settings: '+t['label']+'. Set one linked value.')
            seen[dest]=update['value']
        apply(result,updates)
    return result

def variant_groups(store,targets,ctx):
    # Damage structs may include per-tier variations. Retain vanilla ratios
    # relative to the paired MP base (or the only available mode).
    seen=set()
    for base in targets:
        doc,rows,_=ctx.get(base['asset'])
        n=core.get(doc,base['path'])
        if n.get('Name')!='start_value' or not any(x in base['label'].casefold() for x in (' / damage / ',' / armour_shred_damage / ')):continue
        if not base['original']:continue
        for q in rows:
            if q['path'][:-1]!=base['path'][:-1] or core.get(doc,q['path']).get('Name')!='value_array':continue
            siblings,status=ctx.targets(q)
            if status=='Waiting for counterpart':raise ValueError('Index both mode assets before scaling variants.')
            key=core.target_id(siblings[0])
            if key in seen:continue
            seen.add(key)
            # Matched variant values use the primary base's ratio for both.
            origin=next((b['original'] for b in targets if b['asset']==siblings[0]['asset']),base['original'])
            if origin:yield siblings,siblings[0]['original']/origin

def change_with_variants(store,targets,value):
    ctx=LinkContext(store);updates=change(store,targets,value)
    for siblings,ratio in variant_groups(store,targets,ctx):
        updates.update(change(store,siblings,float(value)*ratio))
    return updates
