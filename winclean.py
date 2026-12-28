#!/usr/bin/env python3
# dx-seed-winclean-v2 — WinClean: temp/cache/Recycle Bin clean + RAM free (honest, Linux)
# User file/project/finished download delete kore NA. Shudhu safe junk.
import os, shutil, gc, time, sys

ROOT = os.path.dirname(os.path.abspath(__file__))
freed = 0
items = []

def size_of(p):
    try:
        if os.path.isfile(p) or os.path.islink(p): return os.path.getsize(p)
        return sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(p) for f in fs if os.path.exists(os.path.join(d, f)))
    except Exception: return 0

def rm(p, label):
    global freed
    if not os.path.lexists(p): return
    s = size_of(p)
    try:
        if os.path.isdir(p) and not os.path.islink(p): shutil.rmtree(p, ignore_errors=True)
        else: os.remove(p)
        if not os.path.lexists(p):
            freed += s; items.append((label, s))
    except Exception as e:
        print(f"  skip {label}: {e}")

def ram_mb():
    # container cgroup age, na hole host /proc
    for cur, mx in (('/sys/fs/cgroup/memory.current', '/sys/fs/cgroup/memory.max'),):
        try:
            used = int(open(cur).read()); lim = open(mx).read().strip()
            lim = int(lim) if lim.isdigit() else None
            return used/1048576, (lim/1048576 if lim else None), 'container'
        except Exception: pass
    try:
        info = dict(l.split(':', 1) for l in open('/proc/meminfo') if ':' in l)
        total = int(info['MemTotal'].split()[0])/1024
        avail = int(info['MemAvailable'].split()[0])/1024
        return total-avail, total, 'host'
    except Exception: return None, None, '?'

def fmt(mb): return f"{mb:.1f} MB" if mb is not None else "—"

print("=" * 52)
print("  WinClean — DeveloperX PC Cleaner")
print("=" * 52)
# Age idle Chromium/cache bondho signal, tarpor RAM measure — na hole
# browser RAM shoho boro number dekhay.
try:
    with open(os.path.join(ROOT, '.winclean_signal'), 'w') as fh: fh.write(str(time.time()))
    print("Idle Browser/Chromium bondho + cache clear signal pathano hoyeche, RAM free hote 3s wait...")
    time.sleep(3)
except Exception: pass
before, limit, src = ram_mb()
print(f"RAM before : {fmt(before)}" + (f" / {fmt(limit)}" if limit else "") + f"  ({src}, real)")
_ws_used = size_of(ROOT) / 1048576
_ws_quota = 1024
print(f"Workspace  : {_ws_used:.2f} MB / {_ws_quota} MB quota · free {max(0,_ws_quota-_ws_used):.2f} MB")
print("Host disk  : Render host-er disk, tomar quota na — WinClean host disk free korte pare na")
print("\nCleaning (user file/project delete hobe na)...")

# 1) Recycle Bin empty
bin_dir = os.path.join(ROOT, '.recycle_bin')
if os.path.isdir(bin_dir):
    for name in os.listdir(bin_dir): rm(os.path.join(bin_dir, name), f"Recycle Bin/{name}")

# 2) Python cache, temp, incomplete download, old preview — puro user folder scan
SKIP_DIRS = {'node_modules', '.venv', 'lib_env', '.git'}
for dirpath, dirnames, filenames in os.walk(ROOT):
    dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
    base = os.path.basename(dirpath)
    if base == '__pycache__':
        rm(dirpath, os.path.relpath(dirpath, ROOT)); dirnames[:] = []; continue
    for f in filenames:
        p = os.path.join(dirpath, f); rel = os.path.relpath(p, ROOT)
        low = f.lower()
        if low.endswith(('.pyc', '.pyo', '.tmp', '.part', '.crdownload', '.download')):
            rm(p, rel)
        elif base == 'automation_preview' and low.endswith(('.png', '.jpg', '.jpeg')):
            rm(p, 'preview/' + f)  # purono preview screenshot
        elif low.endswith('.log') and os.path.getsize(p) > 1024*1024:
            # boro log trim: sesh 200KB rakho
            try:
                old = os.path.getsize(p)
                with open(p, 'rb') as fh: fh.seek(-200*1024, 2); tail = fh.read()
                with open(p, 'wb') as fh: fh.write(tail)
                freed += old - len(tail); items.append((f"{rel} (trim)", old - len(tail)))
            except Exception: pass

# 3) pip / npm cache (safe, abar download hobe dorkar hole)
for cache in (os.path.expanduser('~/.cache/pip'), os.path.expanduser('~/.npm/_cacache')):
    if os.path.isdir(cache) and os.path.abspath(cache) != ROOT:
        rm(cache, cache.replace(os.path.expanduser('~'), '~'))

# 4) RAM free: panel-ke signal — idle Virtual PC Chromium bondho + gc/malloc_trim
try:
    with open(os.path.join(ROOT, '.winclean_signal'), 'w') as fh: fh.write(str(time.time()))
    print("  Panel RAM trim signal abar pathano hoyeche")
except Exception: pass
gc.collect()
try:
    import ctypes; ctypes.CDLL('libc.so.6').malloc_trim(0)
except Exception: pass
time.sleep(2)  # signal watcher Chromium bondho + trim korar somoy

after, limit2, _ = ram_mb()
print("\n--- Summary ---")
for label, s in sorted(items, key=lambda x: -x[1])[:20]:
    print(f"  {s/1048576:8.2f} MB  {label}")
if len(items) > 20: print(f"  ... aro {len(items)-20} item")
print(f"Mot clean  : {len(items)} item, {freed/1048576:.2f} MB freed (real measured)")
print(f"RAM after  : {fmt(after)}" + (f" / {fmt(limit2)}" if limit2 else ""))
_ws_after = size_of(ROOT) / 1048576
print(f"Workspace  : {_ws_after:.2f} MB / {_ws_quota} MB quota · free {max(0,_ws_quota-_ws_after):.2f} MB")
if before is not None and after is not None:
    print(f"RAM change : {after-before:+.1f} MB (Chromium bondho hole aro kombe koyek second-e)")
print("Note: Linux-e onno process-er RAM jor kore clear kora jay na —")
print("cache/temp delete + idle Chromium bondho + gc-i asol RAM free kore. Fake booster na.")
print("WINCLEAN_PASS")
