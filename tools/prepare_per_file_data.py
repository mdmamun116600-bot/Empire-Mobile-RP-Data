#!/usr/bin/env python3
import hashlib, json, os, shutil, subprocess, urllib.request, zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote, unquote

ROOT = Path.cwd()
ZIP = ROOT / 'cache-v1.0.0.zip'
OUT = ROOT / 'prepared'
ASSETS = ROOT / 'release-assets'
TAG = 'files-v2'
SOURCE_TAG = 'files-v1'
SOURCE_ASSETS = ROOT / 'source-assets'
BASE = f'https://github.com/mdmamun116600-bot/Empire-Mobile-RP-Data/releases/download/{TAG}/'
SKIP_EXACT = {'logcat.txt','samp_log.txt','svlog.txt','gta_sa.set','gtasatelem.set','samp/settings.ini','samp/server.ini','samp/settings.json','samp/crashdump.log','samp/samp_log.txt','.empire-download-state.json','.empire-files-manifest.json'}
LOOSE_DFF = {'buffalo.dff','manana.dff','sentinel.dff','gibdd1.dff','gibdd2.dff','gibdd3.dff','gibdd4.dff','gibdd5.dff','gibdd6.dff','gibdd7.dff'}

def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1024*1024), b''): h.update(b)
    return h.hexdigest()

def clean_rel(name):
    rel = name.replace(chr(92), '/').lstrip('/')
    return rel[6:] if rel.startswith('files/') else rel

def skip_reason(rel):
    low = rel.lower(); parts = low.split('/')
    if 'new folder' in parts: return 'duplicate New Folder'
    if low in SKIP_EXACT: return 'player settings/log'
    if parts[-1] in LOOSE_DFF and len(parts) == 1: return 'loose duplicate DFF at root'
    if low.startswith('samp/mods/'): return 'user mod (not in base cache)'
    if low.startswith('models/txd/') and low.endswith('.txt'): return 'stray text in txd folder'
    return None


ADDITIONS_URL = 'https://muse.ai/files/1545712895285725/1042271422265164/q70mkl2phm3n4pehqfvsgjv4/empire-data-additions-v2.zip'
def merge_additions(kept, seen):
    # Skybox/radar/music/death files moved out of the APK (build_1.0.15 shrink).
    paths = {x['path'] for x in kept}
    if 'SAMP/sky_dawn.jpg' in paths: return
    zpath = ROOT / 'empire-data-additions-v2.zip'
    urllib.request.urlretrieve(ADDITIONS_URL, zpath)
    with zipfile.ZipFile(zpath) as z:
        additions = json.loads(z.read('manifest-additions.json'))['files']
        for info in z.infolist():
            if info.is_dir() or not info.filename.startswith('release-assets/'): continue
            name = Path(info.filename).name
            with z.open(info) as src, open(ASSETS / name, 'wb') as out: shutil.copyfileobj(src, out, 1024*1024)
    for e in additions:
        if e['path'] in paths: continue
        entry = {'path': e['path'], 'size': e['size'], 'sha256': e['sha256'], 'url': BASE + quote(e['url'])}
        for k in ('compression','download_size'):
            if k in e: entry[k] = e[k]
        kept.append(entry); seen[e['sha256']] = e['url']


def compress_asset(src, asset):
    """zstd -19 compress unique asset into ASSETS; keep raw if not smaller.
    Returns (asset_name, compression, download_size)."""
    raw_size = src.stat().st_size
    if raw_size > 0:
        zname = asset + '.zst'; zdest = ASSETS / zname
        subprocess.run(['zstd','-19','-q','-f','-o',str(zdest),str(src)], check=True)
        zsize = zdest.stat().st_size
        if zsize < raw_size:
            return zname, 'zstd', zsize
        zdest.unlink()
    shutil.copy2(src, ASSETS / asset)
    return asset, '', raw_size

def write_outputs(kept, seen, report):
    kept.sort(key=lambda x: x['path'].lower())
    total = sum(x['size'] for x in kept)
    uniq_dl = sum({x['url']: x.get('download_size', x['size']) for x in kept}.values())
    manifest = {'version': TAG, 'base_url': BASE, 'total_files': len(kept), 'total_bytes': total, 'total_download_bytes': uniq_dl, 'files': kept}
    (ROOT / 'files_manifest.json').write_text(json.dumps(manifest, indent=2))
    (ROOT / 'version.json').write_text(json.dumps({'version': TAG, 'total_files': len(kept), 'total_bytes': total, 'manifest': 'files_manifest.json'}, indent=2))
    report.update({'release_tag': TAG, 'kept_files': len(kept), 'unique_assets': len(seen), 'total_bytes': total, 'unique_asset_bytes': sum((ASSETS / a).stat().st_size for a in seen.values()), 'largest_files': sorted(kept, key=lambda x: x['size'], reverse=True)[:15], 'release_url': f'https://github.com/mdmamun116600-bot/Empire-Mobile-RP-Data/releases/tag/{TAG}'})
    (ROOT / 'publish-report.json').write_text(json.dumps(report, indent=2))
    print(json.dumps({k: report[k] for k in ('kept_files','unique_assets','total_bytes','unique_asset_bytes')}, indent=2))

def prepare_from_previous_release():
    source = json.loads((ROOT / 'files_manifest.json').read_text())
    if ASSETS.exists(): shutil.rmtree(ASSETS)
    ASSETS.mkdir(parents=True)
    kept = []; seen = {}
    # Pre-compress unique raw assets in parallel (zstd -19 is slow serially).
    uniq = {}
    for entry in source['files']:
        if entry.get('compression'): continue
        a = unquote(entry['url'].rsplit('/', 1)[-1])
        if (SOURCE_ASSETS / a).exists(): uniq.setdefault(entry['sha256'], (SOURCE_ASSETS / a, a))
    with ThreadPoolExecutor(max_workers=os.cpu_count() or 4) as ex:
        for digest, res in zip(uniq.keys(), ex.map(lambda v: compress_asset(v[0], v[1]), uniq.values())):
            seen[digest] = res
    for entry in source['files']:
        asset = unquote(entry['url'].rsplit('/', 1)[-1]); src = SOURCE_ASSETS / asset
        digest = entry['sha256']
        if digest in seen:
            name, comp, dl = seen[digest]
        else:
            if not src.exists():
                # Addition asset (skybox/radar/music) only in files-v2 release:
                # fetch it from its live public URL.
                urllib.request.urlretrieve(entry['url'], src)
            if entry.get('compression'):
                shutil.copy2(src, ASSETS / asset)
                name, comp, dl = asset, entry['compression'], entry.get('download_size', src.stat().st_size)
            else:
                if sha256(src) != digest: raise ValueError(f"SHA-256 mismatch for {asset}")
                name, comp, dl = compress_asset(src, asset)
            seen[digest] = (name, comp, dl)
        e2 = {'path': entry['path'], 'size': entry['size'], 'sha256': digest, 'url': BASE + quote(name), 'download_size': dl}
        if comp: e2['compression'] = comp
        kept.append(e2)
    write_outputs(kept, {k: v[0] for k, v in seen.items()}, {'source_release': SOURCE_TAG, 'source_files': len(kept), 'removed_files': 0, 'removed': []})

def main():
    if not ZIP.exists():
        prepare_from_previous_release(); return
    if OUT.exists(): shutil.rmtree(OUT)
    if ASSETS.exists(): shutil.rmtree(ASSETS)
    OUT.mkdir(parents=True); ASSETS.mkdir(parents=True)
    removed = []; kept = []; seen = {}; source_files = 0
    with zipfile.ZipFile(ZIP) as z:
        for info in z.infolist():
            if info.is_dir(): continue
            source_files += 1; rel = clean_rel(info.filename)
            if not rel: continue
            reason = skip_reason(rel)
            if reason: removed.append({'path': rel, 'size': info.file_size, 'reason': reason}); continue
            dest = OUT / rel; dest.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as src, open(dest, 'wb') as out: shutil.copyfileobj(src, out, 1024*1024)
            digest = sha256(dest); asset = Path(rel).name
            if digest in seen:
                asset = seen[digest]
            else:
                candidate = asset; n = 2
                while (ASSETS / candidate).exists():
                    candidate = f"{Path(asset).stem}__{n}{Path(asset).suffix}"; n += 1
                asset = candidate; shutil.copy2(dest, ASSETS / asset); seen[digest] = asset
            kept.append({'path': rel, 'size': dest.stat().st_size, 'sha256': digest, 'url': BASE + quote(asset)})
    merge_additions(kept, seen)
    write_outputs(kept, seen, {'source_zip_bytes': ZIP.stat().st_size, 'source_files': source_files, 'removed_files': len(removed), 'removed': sorted(removed, key=lambda x: x['path'].lower())})

if __name__ == '__main__':
    main()
