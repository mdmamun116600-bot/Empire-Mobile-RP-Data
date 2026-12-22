#!/usr/bin/env python3
import hashlib, json, os, re, shutil, sys, zipfile
from pathlib import Path
from urllib.parse import quote

ROOT = Path.cwd()
ZIP = ROOT / 'cache-v1.0.0.zip'
OUT = ROOT / 'prepared'
ASSETS = ROOT / 'release-assets'
TAG = 'files-v2'
BASE = f'https://github.com/mdmamun116600-bot/Empire-Mobile-RP-Data/releases/download/{TAG}/'
SKIP_EXACT = {
    'logcat.txt','samp_log.txt','svlog.txt','gta_sa.set','gtasatelem.set',
    'samp/settings.ini','samp/server.ini','samp/settings.json','samp/crashdump.log','samp/samp_log.txt',
    '.empire-download-state.json','.empire-files-manifest.json'
}
LOOSE_DFF = {'buffalo.dff','manana.dff','sentinel.dff','gibdd1.dff','gibdd2.dff','gibdd3.dff','gibdd4.dff'}

def sha256(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''): h.update(b)
    return h.hexdigest()

def clean_rel(name):
    rel=name.replace('\\','/').lstrip('/')
    # Some caches wrap everything in files/; launcher extracts at its files root.
    if rel.startswith('files/'):
        rel=rel[6:]
    return rel

def skip_reason(rel):
    low=rel.lower()
    parts=low.split('/')
    if 'new folder' in parts: return 'duplicate New Folder'
    if low in SKIP_EXACT: return 'player settings/log'
    if low.startswith('logs/') or '/logs/' in low: return 'log'
    if low.endswith(('.log','.part','.part-extract','.tmp')): return 'log/temp'
    if os.path.basename(low) in LOOSE_DFF and '/texdb/' in '/'+low: return 'loose DFF without TXD'
    if '__macosx' in parts or os.path.basename(low) == '.ds_store': return 'junk'
    return None

def asset_name(rel):
    # Release assets are flat. Encode separators/unsafe chars so distinct
    # paths (spaces vs underscores, case variants) cannot collide.
    out=[]
    for ch in rel:
        if ch == '/': out.append('__')
        elif ch.isalnum() or ch in '.-': out.append(ch)
        else: out.append('_%02X' % ord(ch))
    return ''.join(out)

for d in (OUT,ASSETS):
    if d.exists(): shutil.rmtree(d)
    d.mkdir(parents=True)

removed=[]; kept=[]; seen_paths=set(); seen_assets={}; asset_by_sha={}
with zipfile.ZipFile(ZIP) as z:
    infos=[i for i in z.infolist() if not i.is_dir()]
    # If a TXD exists beside a loose DFF, keep it; known loose list has none in v1 cache.
    all_low={clean_rel(i.filename).lower() for i in infos}
    for info in infos:
        rel=clean_rel(info.filename)
        reason=skip_reason(rel)
        if info.file_size == 0:
            # GitHub release assets cannot be zero bytes; empty files are not needed by the game.
            reason='zero-byte file'
        if reason == 'loose DFF without TXD':
            txd=rel.rsplit('.',1)[0]+'.txd'
            if txd.lower() in all_low: reason=None
        if reason:
            removed.append({'path':rel,'size':info.file_size,'reason':reason}); continue
        if rel.lower() in seen_paths:
            removed.append({'path':rel,'size':info.file_size,'reason':'duplicate path'}); continue
        seen_paths.add(rel.lower())
        target=OUT/rel
        target.parent.mkdir(parents=True,exist_ok=True)
        with z.open(info) as src, open(target,'wb') as dst:
            shutil.copyfileobj(src,dst,1024*1024)
        if target.stat().st_size != info.file_size:
            raise SystemExit(f'size mismatch {rel}')
        digest=sha256(target)
        asset=asset_by_sha.get(digest)
        if asset is None:
            asset=asset_name(rel)
            if asset.lower() in seen_assets:
                raise SystemExit(f'asset collision {asset}: {seen_assets[asset.lower()]} vs {rel}')
            seen_assets[asset.lower()]=rel
            asset_by_sha[digest]=asset
            # Hardlink when possible to avoid another copy.
            try: os.link(target,ASSETS/asset)
            except OSError: shutil.copy2(target,ASSETS/asset)
        kept.append({'path':rel,'url':quote(asset),'size':info.file_size,'sha256':digest})

# Skybox config delivered per-file; launcher also has it bundled as fallback.
sky_rel='SAMP/skybox.json'
sky_content=b'{\n  "enabled": true,\n  "strength": 0.85,\n  "note": "Empire Mobile RP time-based skybox: dawn/day/sunset/night colours follow server world time."\n}\n'
if sky_rel.lower() not in seen_paths:
    target=OUT/sky_rel; target.parent.mkdir(parents=True,exist_ok=True); target.write_bytes(sky_content)
    asset=asset_name(sky_rel); shutil.copy2(target,ASSETS/asset)
    kept.append({'path':sky_rel,'url':quote(asset),'size':len(sky_content),'sha256':hashlib.sha256(sky_content).hexdigest()})

kept.sort(key=lambda x:x['path'].lower())
manifest={'version':'files-v1','base_url':BASE,'files':kept}
(ROOT/'files_manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
report={
 'source_zip_bytes':ZIP.stat().st_size,
 'source_files':len(kept)+len(removed),
 'kept_files':len(kept),'kept_bytes':sum(x['size'] for x in kept),
 'removed_files':len(removed),'removed_bytes':sum(x['size'] for x in removed),
 'unique_assets':len(asset_by_sha),'unique_asset_bytes':sum(x['size'] for x in {f['sha256']:f for f in kept}.values()),
 'removed':removed,
}
(ROOT/'publish-report.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps({k:v for k,v in report.items() if k!='removed'},indent=2))
