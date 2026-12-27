"""Entity-oriented catalog, classified numeric controls, sharing & safe synchronization."""
from __future__ import annotations
import base64, binascii, copy, hashlib, json, math, re, zlib
from collections import defaultdict
from pathlib import PurePosixPath
import core

CATEGORIES=('PlayerUnits','NightmareUnits','Buildings')
PROJ='Achilles/Content/Code/ProjectileConstants_BP.uasset'
MP_PROJ='Achilles/Content/Code/MultiplayerConstants/MPProjectileConstants_BP.uasset'
def friendly_name(group):
    s=group.split('/')[-1]
    prefixes={'Epic_Nightmare_':'Elite ','Nightmare_':'','Human_':'','Hero_':'','Volatist_':'Volatist '}
    for a,b in prefixes.items():
        if s.startswith(a):s=b+s[len(a):];break
    overrides={'Sentinal':'Sentinel','LoyalGuard':'Loyal Guard (Aelis)','FoodT0-FoodGatherer':'Food Gatherer','FoodT1-Farm':'Farm','FoodT2-AdvFarm':'Advanced Farm','Light01-FirePit':'Fire Pit','Light02-FireSconce':'Fire Sconce','Light03-FireTower':'Fire Tower','Light04-Watchtower':'Watchtower','AoETower':'Area-of-effect Tower','EyeOfKingT0':'Eye of the King','AttackTowerT0':'Attack Tower (T0)','AttackTowerT1':'Attack Tower (T1)'}
    if s in overrides:return overrides[s]
    s=re.sub(r'(?<=[a-z0-9])(?=[A-Z])',' ',s.replace('_',' '));s=re.sub(r'\s*T(\d)\b',r' (T\1)',s)
    return s
# Published Survival recruit roster and six selectable heroes. Internal mode
# folders alone do not establish playability; campaign assets stay separate.
SURVIVAL_HEROES = frozenset({'Hero_Aelis','Hero_Aurelia','Hero_Edwin','Hero_Jasper','Hero_Merek','Hero_Vizargo'})
SURVIVAL_UNITS = frozenset({
    'Human_Arbalest','Human_Archer','Human_Ballista','Human_Catapult',
    'Human_Cultist','Human_Flamer','Human_Harbinger','Human_Hunter',
    'Human_Lightbearer','Human_OrderKnight','Human_Pikeman','Human_Rogue',
    'Human_Sentinal','Human_Soldier','Hero_Aelis/LoyalGuard',
}) | SURVIVAL_HEROES
DISPLAY_NAMES={'Human_Ballista':'Ballista (Impaler)','Human_Catapult':'Siege Catapult',
               'Human_Sentinal':'Sentinel','Hero_Jasper':'Cyrus','Hero_Aelis/LoyalGuard':'Loyal Guard (Aelis)'}
def entities(store):
    out={}
    for a,x in store.assets.items():
        cat=x['category'];mode=x['mode']
        if cat not in CATEGORIES or mode not in ('Survival','Multiplayer','Campaign'):continue
        p=PurePosixPath(a).parts;start=5 if cat=='Buildings' else 4
        folder='Multpliayer' if 'Multpliayer' in p else mode
        if folder not in p:continue
        group='/'.join(p[start:p.index(folder)])
        if not group:continue
        if mode=='Campaign':
            if cat!='PlayerUnits':continue
            tab='CampaignUnits'
        elif cat=='PlayerUnits' and group not in SURVIVAL_UNITS:
            continue # underlying assets remain in the Advanced global browser
        else:tab=cat
        key=tab+':'+group
        if key not in out:out[key]={'id':key,'category':tab,'group':group,
           'name':DISPLAY_NAMES.get(group,friendly_name(group)),'modes':set(),'assets':[]}
        out[key]['assets'].append(a);out[key]['modes'].add(mode)
    for cat,group,name in [('Buildings','+Ballista','Ballista Tower (projectile)'),('Buildings','+Grand Ballista','Grand Ballista (projectile)')]:
        key=cat+':'+group;out[key]={'id':key,'category':cat,'group':group,'name':name,'assets':[],'modes':{'Shared'}}
    for e in out.values():
        e['modes']=sorted(e['modes'])
        e['kind']='Hero / variant' if e['group'].startswith('Hero_') else 'Catalog entry'
    return out

def startup_assets(store):
    # Index the normal rosters only; campaign, visuals/audio, and internal
    # assets remain available via Load statistics / Index all.
    return sorted({a for e in entities(store).values() if e['category']!='CampaignUnits'
                   for a in e['assets'] if is_gameplay(a)},
                  key=lambda a:(not any(s in PurePosixPath(a).stem.casefold()
                           for s in ('baseconstants','attackconstants','playerconstants','agentconstants')),a.casefold()))
def is_gameplay(asset):
    n=PurePosixPath(asset).stem.casefold()
    return not any(t in n for t in ('audioconstants','visualconstants','visualdata','attachedblueprint','_bp')) and any(t in n for t in ('constants','attack','resource','cost','ability','abilities','herodata'))
def clean(s):
    s=re.sub(r'(?<=[a-z0-9])(?=[A-Z])',' ',s.replace('_',' '));return s.replace('armour','armor').replace('Armour','Armor').strip().capitalize()
COMBAT={'health','health_regen','armour','armour_regen','armour_layers','damage','armour_shred_damage','attack_rate','attack_count','aim_time','charge_time','cooldown','range','min_range','max_range','vision_range','vision_radius','move_speed','movement_speed','mental_state_damage','dot_dps','dot_duration','building_damage_multiplier','friendly_fire_damage_multiplier','spread','knock_back','attack_mass','start_engage_range_max','start_engage_range_min','pursue_range','radius','xp_given_when_killed','dark_whispers_given_when_killed'}
COST={'purchase_cost','maintenance_cost','build_time_in_seconds','cost','build_cost','recruitment_cost','upgrade_cost','resource_cost','provides_max_on_placement','provides_on_placement'}
BASIC_NAMES={
    'health':'HP','max_health':'HP','max_hp':'HP','hp':'HP',
    'health_regen':'HP regen','health_regeneration':'HP regen','hp_regen':'HP regen',
    'armour':'Armor','armor':'Armor','max_armour':'Armor','max_armor':'Armor',
    'armour_regen':'Armor regen','armor_regen':'Armor regen','armour_regeneration':'Armor regen','armor_regeneration':'Armor regen',
    'damage':'Attack damage','attack_damage':'Attack damage',
    'armour_shred_damage':'Armor shred','armor_shred_damage':'Armor shred','armour_shred':'Armor shred','armor_shred':'Armor shred',
    'move_speed':'Move speed','movement_speed':'Move speed','max_move_speed':'Move speed','max_movement_speed':'Move speed',
    'range':'Range','attack_range':'Range','max_range':'Range','min_range':'Minimum range',
    'start_engage_range_max':'Range','start_engage_range_min':'Minimum range',
}
def property_section(t):
    parts=t['label'].split(' / ')[1:]
    if not parts:return ('Advanced',t['label'])
    parent=parts[0].casefold();tail=parts[-1]
    plain=re.sub(r'\[\d+\]$','',tail).casefold()
    fn=PurePosixPath(t['asset']).stem.casefold()
    origin='Tower' if 'towerattack' in fn else 'Ranged' if ('rangedattack' in fn or 'rangeattack' in fn) else 'Melee' if 'meleeattack' in fn else ''
    # Only a plain primary property or its base struct value belongs in Basic.
    if parent in BASIC_NAMES and (len(parts)==1 or (len(parts)==2 and plain=='start_value')) and '[' not in parts[0]:
        label=BASIC_NAMES[parent]
        if origin:label+=' ('+origin+')'
        return 'Stats',label
    return 'Advanced',' / '.join(clean(p) for p in parts)
def master_for_entity(entity,rows):
    group=entity['group']
    if entity.get('category')=='CampaignUnits':return []
    names={'Human_Arbalest':'Arbalest','Human_Archer':'Archer','Human_Hunter':'Hunter','Human_Harbinger':'Harbinger','Human_Rogue':'Rogue','Human_Ballista':'Impaler','+Ballista':'Ballista','+Grand Ballista':'Grand Ballista'}
    label=names.get(group)
    return [r for r in rows if r['unit']==label]
PREFIX='AOD6-'
MAX_RAW=4_000_000
def share_code(store,profile,raw):
    rows={r['key']:r for r in store.master()}
    normalized_master={}
    for k,values in profile.items():
        if k not in rows:raise ValueError('Unknown master control: '+k)
        defaults=rows[k]['defaults']
        effective={g:float(values.get(g,v)) for g,v in defaults.items()}
        if effective!=defaults:normalized_master[k]=effective
    core.master_changes(list(rows.values()),normalized_master)
    normalized_raw={}
    for k,t in raw.items():
        if core.target_id(t)!=k:raise ValueError('Invalid indexed edit identity')
        if t['type'] in core.FLOATS:
            orig,value=float(t['original']),float(t['value'])
        else:orig,value=int(t['original']),int(t['value'])
        if orig!=value:
            normalized_raw[k]={key:t[key] for key in ('asset','path','label','type')}
            normalized_raw[k].update(original=orig,value=value)
    p={'schema':7,'source':store.catalog['archive_sha256'],'master':normalized_master,'indexed':normalized_raw}
    data=json.dumps(p,separators=(',',':'),sort_keys=True,allow_nan=False).encode()
    if len(data)>MAX_RAW:raise ValueError('Preset is too large')
    # Standard Base64 is plain-text friendly: no Markdown underscores.
    # The decoder accepts both standard and URL-safe forms, including old codes.
    body=base64.b64encode(zlib.compress(data,9)).decode('ascii').rstrip('=')
    return PREFIX+body
def decode_share(store,code):
    code=''.join(code.split())
    if not code.startswith((PREFIX,'AOD4-')) or len(code)>MAX_RAW*2:raise ValueError('Not a valid AOD settings code')
    b=code[5:]
    try:
        compressed=base64.b64decode(b+'='*(-len(b)%4),altchars=b'-_',validate=True)
        obj=zlib.decompressobj();raw=obj.decompress(compressed,MAX_RAW+1)
        if len(raw)>MAX_RAW or obj.unconsumed_tail or obj.unused_data or not obj.eof:raise ValueError('Invalid compressed preset')
        p=json.loads(raw)
    except (ValueError,binascii.Error,zlib.error,UnicodeError) as e:raise ValueError('Invalid settings code. Copy the complete code again, or share a saved preset file. ('+str(e)+')')
    if not isinstance(p,dict) or p.get('schema') not in (4,6,7) or p.get('source')!=store.catalog['archive_sha256']:raise ValueError('Settings code is for a different source version')
    if not isinstance(p.get('master'),dict) or not isinstance(p.get('indexed'),dict):raise ValueError('Invalid preset content')
    if len(p['indexed'])>25000:raise ValueError('Too many indexed changes')
    return p
def migrate_master(profile):
    profile=copy.deepcopy(profile)
    for stat in ('damage','shred'):
        keys=['rogue_'+stat,'rogue_mp_'+stat,'rogue_sp_'+stat]
        found=[profile.pop(k) for k in keys if k in profile]
        if not found:continue
        if any(v!=found[0] for v in found):raise ValueError('Legacy preset has conflicting Rogue SP and MP settings. Export one mode or set a single linked value in the editor.')
        profile[keys[0]]=found[0]
    return profile

def validate_share(store,p,cfg,log,stop):
    p=copy.deepcopy(p);p['master']=migrate_master(p['master'])
    need=set()
    for k,t in p['indexed'].items():
        if not isinstance(t,dict) or t.get('asset') not in store.assets:raise ValueError('Unknown indexed asset')
        if core.target_id(t)!=k:raise ValueError('Incorrect property identity')
        need.add(t['asset'])
    if any(k.startswith('rogue_sp_') for k in p['master']):need.add(core.SP)
    for a in sorted(need):
        if stop.is_set():raise RuntimeError('Import cancelled')
        store.convert(a,cfg,log)
    rows=store.master();master={r['key']:r for r in rows}
    for k,v in p['master'].items():
        if k not in master or not isinstance(v,dict) or set(v)-set(master[k]['defaults']):raise ValueError('Unknown master control: '+k)
    core.master_changes(rows,p['master'])
    claimed={core.target_id(t) for r in rows for ts in r['groups'].values() for t in ts}
    valid={}
    for k,t in p['indexed'].items():
        if k in claimed:raise ValueError('Indexed change overlaps a master control')
        doc=store.load(t['asset']);n=core.get(doc,t['path'])
        # Confirm path appears in actual index, not merely an arbitrary JSON value.
        match=[q for q in store.query(asset=t['asset'],limit=100000) if core.target_id(q)==k]
        if len(match)!=1 or match[0]['original']!=t['original'] or match[0]['type']!=t['type']:raise ValueError('Stale indexed property: '+str(k))
        v=core.convert_value(n,t['value']);v=0 if v=='+0' else v
        if v!=t['original']:valid[k]={**match[0],'value':v}
    valid=normalize_raw(store,valid,cfg,log,stop)
    if claimed.intersection(valid):raise ValueError('Linked change overlaps a master control')
    return copy.deepcopy(p['master']),valid

def linked_projectiles(store,assets):
    """Follow each mode's explicit enum references and construction-script relationships."""
    wanted=defaultdict(set)
    for asset in assets:
        if not store.json_path(asset).exists():continue
        if not any(s in PurePosixPath(asset).stem.casefold() for s in ('attack','projectile')):continue
        mode=store.assets[asset]['mode']
        if mode=='Campaign':continue
        dest=MP_PROJ if mode=='Multiplayer' else PROJ
        doc=store.load(asset)
        for e in doc['Exports']:
            for p in e.get('Data') or []:
                if isinstance(p,dict) and p.get('Name') in ('projectile','siege_projectile') and isinstance(p.get('Value'),str) and p['Value'].startswith('PROJECTILE_TYPE::'):
                    wanted[dest].add(p['Value'])
    result=[]
    for proj,enums in wanted.items():
        doc=store.load(proj);ex=doc['Exports']
        def props(e):return {p.get('Name'):p.get('Value') for p in e.get('Data') or [] if isinstance(p,dict)}
        linked={}
        for enum in enums:
            matches=[i for i,e in enumerate(ex) if props(e).get('type')==enum]
            if len(matches)!=1:continue
            root=matches[0];linked[root]='Direct projectile'
            nodes=[i for i,e in enumerate(ex) if e['ObjectName'].startswith('SCS_Node') and props(e).get('ComponentTemplate')==root+1]
            if len(nodes)!=1:continue
            for child in props(ex[nodes[0]]).get('ChildNodes',[]):
                n=child.get('Value',0)-1
                if not 0<=n<len(ex):continue
                component=props(ex[n]).get('ComponentTemplate',0)-1
                if not 0<=component<len(ex):continue
                name=ex[component]['ObjectName'].casefold()
                if 'splash' in name:linked[component]='Splash projectile'
                if 'damageovertime' in name or 'dot' in name:linked[component]='Damage over time'
        for t in store.query(asset=proj,limit=100000):
            if t['path'][1] not in linked:continue
            leaf=t['label'].split(' / ')[-1]
            if any(x in leaf.casefold() for x in ('damage','dps','duration','radius','shred')):
                result.append({**t,'friendly':linked[t['path'][1]]+' — '+clean(leaf)})
    return result

def normalize_raw(store,raw,cfg,log=lambda s:None,stop=None):
    from links import normalize
    return normalize(store,raw,cfg,log,stop)
