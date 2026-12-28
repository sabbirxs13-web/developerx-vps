import os, subprocess, signal, threading, time, json, shutil, io, zipfile, platform, tempfile
try:
    import resource  # Linux-only
except ImportError:
    resource = None
import shlex
import sys
from flask import Flask, render_template, jsonify, request, redirect, url_for, session, send_file, after_this_request
from datetime import datetime, timedelta
import pytz
import re
import hashlib, ipaddress, secrets as _dx_secrets, uuid as _dx_uuid

# Windows-এ emoji/ইউনিকোড print-এর UnicodeEncodeError এড়াতে stdout/stderr UTF-8
if os.name == 'nt':
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

app = Flask(__name__)

@app.after_request
def _static_cache(resp):
    if request.path.startswith('/static/'):
        # Versioned assets (?v=) immutable; unversioned short cache so deploys are not stale.
        resp.headers['Cache-Control'] = ('public, max-age=604800, immutable'
            if request.args.get('v') else 'public, max-age=3600')
    return resp
app.config['TEMPLATES_AUTO_RELOAD'] = True
# Round5: one request cap (default 100MB). Werkzeug spools multipart files to
# disk; upload_file additionally copies in 256KB chunks, so RAM stays flat.
DX_MAX_UPLOAD_MB = max(1, min(500, int(os.environ.get('DX_MAX_UPLOAD_MB', '100') or 100)))
app.config['MAX_CONTENT_LENGTH'] = DX_MAX_UPLOAD_MB * 1024 * 1024
app.config['MAX_FORM_MEMORY_SIZE'] = 1024 * 1024

@app.errorhandler(413)
def _too_large(_e):
    return jsonify({"status": "error", "msg": f"File too large — max {DX_MAX_UPLOAD_MB}MB per upload. Boro file zip/chunk kore dao."}), 413

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
USERS_ROOT = os.path.join(BASE_DIR, 'users')
DB_FILE = os.path.join(BASE_DIR, 'users.json')
CONTAINER_DIR = BASE_DIR  # fix_error() route-এর জন্য (আগে undefined ছিল)


def _load_secret_key():
    """FLASK_SECRET_KEY না থাকলে এলোমেলো কী বানিয়ে `.flask_secret`-এ সেভ করি।

    আগের ডিফল্ট ছিল পাবলিক একটি স্ট্রিং — তখন যে কেউ নিজে session cookie জাল করে
    পাসওয়ার্ড ছাড়াই যেকোনো ইউজার/অ্যাডমিন হয়ে ঢুকতে পারত (প্যানেল পাবলিক হলে মারাত্মক)।
    """
    import secrets as _secrets
    env_key = os.environ.get("FLASK_SECRET_KEY", "").strip()
    if env_key:
        return env_key
    path = os.path.join(BASE_DIR, '.flask_secret')
    try:
        if os.path.exists(path):
            with open(path, 'r', encoding='utf-8') as f:
                saved = f.read().strip()
            if saved:
                return saved
        new_key = _secrets.token_urlsafe(32)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(new_key)
        print("🔐 নতুন FLASK_SECRET_KEY তৈরি হয়ে .flask_secret-এ সেভ হলো")
        return new_key
    except Exception:
        return _secrets.token_urlsafe(32)


app.secret_key = _load_secret_key()

# .env ফাইল থাকলে লোড হোক (VPS/Docker ডিপ্লয়ের জন্য) — না থাকলে চুপচাপ স্কিপ
try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass


def _safe_join(base, *parts):
    """Join a user-supplied relative path without escaping base."""
    base_abs = os.path.abspath(base)
    target = os.path.abspath(os.path.join(base_abs, *[str(x or '') for x in parts]))
    if target != base_abs and not target.startswith(base_abs + os.sep):
        return None
    return target


def _unique_path(path):
    """Never-clobber target: existing file/dir/broken symlink -> 'name (1).ext'."""
    if not os.path.lexists(path):
        return path
    folder, name = os.path.dirname(path), os.path.basename(path)
    stem, ext = os.path.splitext(name)
    # dotfiles / folder names with dots keep full stem behaviour simple
    if name.startswith('.') and name.count('.') == 1:
        stem, ext = name, ''
    n = 1
    while True:
        cand = os.path.join(folder, f"{stem} ({n}){ext}")
        if not os.path.lexists(cand):
            return cand
        n += 1


_SECRET_ENV_KEYS = {
    'ADMIN_SECRET_KEY', 'ADMIN_PASSWORD', 'FLASK_SECRET_KEY',
    'GITHUB_TOKEN', 'OPENROUTER_API_KEY', 'FIREBASE_SERVICE_ACCOUNT_JSON',
}


def _clean_env():
    """Environment for user bots/terminal: never leak panel secrets."""
    env = os.environ.copy()
    for key in list(env):
        upper = key.upper()
        if upper in _SECRET_ENV_KEYS or upper.endswith(('_TOKEN', '_SECRET', '_SECRET_KEY', '_API_KEY', '_PASSWORD')):
            env.pop(key, None)
    return env


@app.route('/healthz')
def healthz():
    return jsonify({"status": "ok"})

# --- রানটাইম ডিটেকশন (Python + Node.js) ---
def get_py_cmd():
    """প্ল্যাটফর্ম অনুযায়ী পাইথন কমান্ড (Windows→python, Linux→python3)"""
    if os.name == 'nt':
        return sys.executable or 'python'
    return 'python3'

_rt_cache = {'node': (0, None), 'npm': (0, None)}
_RT_TTL = 30  # সেকেন্ড — node পরে ইনস্টল হলেও প্যানেল রিস্টার্ট ছাড়াই ধরা পড়বে


def _runtime_dirs():
    """python / node / npm যেসব ফোল্ডারে থাকতে পারে"""
    d = [os.path.dirname(sys.executable),
         os.path.join(BASE_DIR, 'runtimes', 'node'),
         r'C:\Program Files\nodejs',
         os.path.join(os.environ.get('APPDATA', ''), 'npm')]
    return [x for x in d if x and os.path.isdir(x)]


def _augment_path(env):
    """child process / terminal-এ python, node, npm সবসময় খুঁজে পাওয়া যাবে"""
    parts = _runtime_dirs() + [p for p in env.get('PATH', '').split(os.pathsep) if p]
    seen, uniq = set(), []
    for p in parts:
        k = p.rstrip('\\/').lower()
        if k and k not in seen:
            seen.add(k)
            uniq.append(p)
    env['PATH'] = os.pathsep.join(uniq)
    return env


def _which(name, extra_dirs=()):
    """shutil.which + আমাদের রানটাইম ফোল্ডারগুলো (.exe/.cmd সহ)"""
    try:
        p = shutil.which(name)
        if p:
            return p
    except Exception:
        pass
    exts = ('.exe', '.cmd', '.bat', '') if os.name == 'nt' else ('',)
    for d in list(extra_dirs) + _runtime_dirs():
        for ext in exts:
            c = os.path.join(d, name + ext)
            if os.path.isfile(c):
                return c
    return None


def node_cmd():
    """রানেবল node-এর full path (৩০ সেকেন্ড ক্যাশ, লাইভ রি-ডিটেকশন সহ)"""
    ts, val = _rt_cache['node']
    if val and time.time() - ts < _RT_TTL:
        return val
    found = _which('node')
    if found:
        try:
            if subprocess.run([found, '--version'], capture_output=True, text=True,
                              timeout=8, **_detached_kwargs()).returncode != 0:
                found = None
        except Exception:
            found = None
    _rt_cache['node'] = (time.time(), found)
    return found


def npm_cmd():
    """npm-এর full path — Windows-এ খালি 'npm' CreateProcess-এ পাওয়া যায় না"""
    ts, val = _rt_cache['npm']
    if val and time.time() - ts < _RT_TTL:
        return val
    base = os.path.dirname(node_cmd()) if node_cmd() else None
    cand = _which('npm', extra_dirs=[base] if base else [])
    if cand and os.name == 'nt' and not cand.lower().endswith(('.cmd', '.bat', '.exe')):
        cand = None  # ওটা bash script, Windows-এ চলে না
    if not cand and base:
        for n in ('npm.cmd', 'npm.exe'):
            c = os.path.join(base, n)
            if os.path.isfile(c):
                cand = c
                break
    _rt_cache['npm'] = (time.time(), cand)
    return cand


def node_version():
    n = node_cmd()
    if not n:
        return None
    try:
        r = subprocess.run([n, '--version'], capture_output=True, text=True, timeout=8, **_detached_kwargs())
        return r.stdout.strip() if r.returncode == 0 else None
    except Exception:
        return None


def npm_version():
    n = npm_cmd()
    if not n:
        return None
    try:
        r = subprocess.run([n, '--version'], capture_output=True, text=True, timeout=20,
                           shell=(os.name == 'nt'), **_detached_kwargs())
        return r.stdout.strip() if r.returncode == 0 else None
    except Exception:
        return None


def npm_argv(*args):
    """npm-কে রান করার মতো argv — Windows-এ .cmd ফাইল সরাসরি Popen-এ চলে না, cmd /c লাগে"""
    n = npm_cmd()
    if os.name == 'nt':
        return ['cmd', '/c', n or 'npm'] + [str(a) for a in args]
    return [n or 'npm'] + [str(a) for a in args]


PANEL_TZ = os.environ.get('PANEL_TZ', 'Asia/Dhaka')  # VPS-এর লোকাল টাইমজোন (env দিয়ে বদলানো যাবে)


def panel_tz():
    """প্যানেলের টাইমজোন (ভুল হলে system local-এ পড়ে যায়)"""
    try:
        return pytz.timezone(PANEL_TZ)
    except Exception:
        return datetime.now().astimezone().tzinfo


PY_CMD = get_py_cmd()
NODE_CMD = None  # পুরনো কোডের সাথে compatibility — আসল ডিটেকশন এখন node_cmd() (dynamic)


def get_runtime_cmd(filename, file_path):
    """ফাইলের এক্সটেনশন অনুযায়ী সঠিক রানটাইম কমান্ড (.js → Node.js, বাকি → Python)"""
    low = filename.lower()
    if low.endswith(('.js', '.mjs', '.cjs')):
        n = node_cmd()
        if not n:
            raise RuntimeError('Node.js পাওয়া যায়নি — এই মেশিনে node ইনস্টল করুন')
        return [n, file_path]
    if low.endswith(('.bat', '.cmd')):
        # Linux server-e cmd.exe/Wine nai — bat_runner.py common batch command
        # translate kore chalai (echo/set/cd/node/npm/python/if/goto/call...)
        runner = os.path.join(BASE_DIR, 'bat_runner.py')
        if not os.path.exists(runner):
            raise RuntimeError('bat_runner.py পাওয়া যায়নি')
        return [PY_CMD, '-u', runner, file_path]
    if low.endswith('.sh'):
        return ['/bin/bash', file_path]
    return [PY_CMD, '-u', file_path]

def user_node_modules(user_dir):
    """ইউজারের node_modules ফোল্ডার থাকলে পাথ, না থাকলে None"""
    nm = os.path.join(user_dir, 'node_modules')
    return nm if os.path.isdir(nm) else None

# --- ডাটাবেস লজিক ---
import requests
import json
import base64
import os
from flask import jsonify, request, session, render_template, redirect, url_for

# --- গ্লোবাল গিটহাব সেটিংস ---
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
GITHUB_REPO = os.environ.get("GITHUB_REPO", "").strip()
GITHUB_URL = f"https://api.github.com/repos/{GITHUB_REPO}/contents/users.json"

OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "").strip()
AI_MODEL = "meta-llama/llama-3-8b-instruct"
API_URL = "https://openrouter.ai/api/v1/chat/completions"
# --- ডাটাবেস লজিক ---
# UI প্রতি সেকেন্ডে /stats পোল করে; প্রতি পোলে GitHub-এ ৬ সেকেন্ড টাইমআউট কল মানে
# প্যানেল ধীর + GitHub rate-limit। তাই ৫ সেকেন্ডের ছোট ক্যাশ (save_users সাথে সাথে
# ক্যাশ রিফ্রেশ করে, তাই নিজের পরিবর্তন কখনো পুরনো দেখাবে না)।
_users_cache = {'ts': 0.0, 'data': None}
USERS_CACHE_TTL = 5.0


def load_users(force=False):
    """ইউজার ডেটা — GitHub থাকলে GitHub থেকে, নাহলে locales users.json থেকে (ক্যাশড)।"""
    import copy as _copy
    now = time.time()
    if (not force) and _users_cache['data'] is not None and (now - _users_cache['ts']) < USERS_CACHE_TTL:
        return _copy.deepcopy(_users_cache['data'])

    data = None
    if GITHUB_TOKEN and GITHUB_REPO:
        headers = {"Authorization": f"token {GITHUB_TOKEN}", "Accept": "application/vnd.github.v3+json"}
        try:
            res = requests.get(GITHUB_URL, headers=headers, timeout=6)
            if res.status_code == 200:
                content = res.json()['content']
                data = json.loads(base64.b64decode(content).decode('utf-8'))
                with open(DB_FILE, 'w', encoding='utf-8') as f:
                    json.dump(data, f, indent=4)
        except Exception as e:
            print(f"⚠️ GitHub Load Error: {e}")

    if data is None:
        if os.path.exists(DB_FILE):
            with open(DB_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
        else:
            data = {}

    _users_cache['ts'] = now
    _users_cache['data'] = _copy.deepcopy(data)
    return data


# --- পাসওয়ার্ড হ্যাশিং (std-lib PBKDF2-SHA256) — plaintext এন্ট্রি auto-migrate হয় ---
PBKDF2_ROUNDS = 120000


def _hash_pw(pw):
    """'pbkdf2_sha256$rounds$salt_hex$hash_hex' — users.json/GitHub ব্যাকআপে প্লেইনটেক্সট থাকবে না।"""
    import hashlib
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac('sha256', str(pw).encode('utf-8'), salt, PBKDF2_ROUNDS)
    return f'pbkdf2_sha256${PBKDF2_ROUNDS}${salt.hex()}${dk.hex()}'


def _is_hashed(stored):
    return isinstance(stored, str) and stored.startswith('pbkdf2_sha256$')


def _verify_pw(stored, provided):
    """returns (ok, kind): kind = 'hash' | 'legacy' | 'bad'  (legacy = পুরনো plaintext)"""
    if stored is None:
        return False, 'bad'
    stored = str(stored)
    if _is_hashed(stored):
        try:
            import hashlib
            import hmac as _hmac
            _, rounds, salt_hex, hash_hex = stored.split('$')
            dk = hashlib.pbkdf2_hmac('sha256', str(provided).encode('utf-8'),
                                     bytes.fromhex(salt_hex), int(rounds))
            return _hmac.compare_digest(dk.hex(), hash_hex), 'hash'
        except Exception:
            return False, 'bad'
    if stored == str(provided):
        return True, 'legacy'
    return False, 'bad'


def _admin_ok():
    """অ্যাডমিন key যাচাই।

    আগে `if key != ADMIN_SECRET_KEY` ছিল — ADMIN_SECRET_KEY সেট না থাকলে
    `?key=` (খালি) দিলেই authorize হয়ে যেত, অর্থাৎ `/remove_all?key=` এক কলে
    সব ইউজার+ফাইল মুছে যেত। এখন key সেট না থাকলে কোনো admin action-ই চলবে না।
    """
    if not ADMIN_SECRET_KEY:
        return False
    try:
        import hmac as _hmac
        return _hmac.compare_digest(str(request.args.get('key') or ''), ADMIN_SECRET_KEY)
    except Exception:
        return False


# --- লগইন রুট (Fixed) ---



def save_users(data):
    # লোকাল সেভ
    with open(DB_FILE, 'w') as f:
        json.dump(data, f, indent=4)

    # ক্যাশ সাথে সাথে রিফ্রেশ (নাহলে নিজের পরিবর্তন ৫ সেকেন্ড পুরনো দেখাবে)
    try:
        import copy as _copy
        _users_cache['ts'] = time.time()
        _users_cache['data'] = _copy.deepcopy(data)
    except Exception:
        pass
    
    # গিটহাব ব্যাকআপ (users.json এর জন্য) — token না থাকলে এড়িয়ে যাও (slow-down ঠেকাতে)
    if not (GITHUB_TOKEN and GITHUB_REPO):
        return
    try:
        with open(DB_FILE, "rb") as f:
            content = base64.b64encode(f.read()).decode("utf-8")
        
        url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/users.json"
        headers = {"Authorization": f"token {GITHUB_TOKEN}"}
        
        get_res = requests.get(url, headers=headers)
        put_data = {"message": "Backup users.json", "content": content}
        if get_res.status_code == 200:
            put_data["sha"] = get_res.json()["sha"]
        
        requests.put(url, json=put_data, headers=headers)
    except:
        pass



if not os.path.exists(USERS_ROOT): os.makedirs(USERS_ROOT)

# --- হেল্পার ফাংশনস ---
def get_user_path():
    if 'username' not in session: return USERS_ROOT
    path = os.path.join(USERS_ROOT, session['username'])
    if not os.path.exists(path): os.makedirs(path)
    # Remove only known QA artifacts from earlier live tests (never user projects).
    for _qa in ('qa_mac_test', 'qa_path_test', 'highlight_me.txt', 'live_test.txt'):
        _qp = os.path.join(path, _qa)
        try:
            if os.path.isdir(_qp): shutil.rmtree(_qp, ignore_errors=True)
            elif os.path.exists(_qp): os.remove(_qp)
        except Exception: pass
    for _seed_name in ('test_bot.py', 'playwright_test.py', 'chatbot_stream.py',
                       'mini_python_bot.py', 'mini_node_bot.js', 'build.bat',
                       'node_website.js', 'python_website.py',
                       'python_programme.py', 'run_python.bat', 'interactive_test.py',
                       'video_downloader.py', 'automation_click.py',
                       'automation_buy.py', 'WinClean.bat', 'winclean.py'):
        _seed = os.path.join(BASE_DIR, _seed_name)
        _dest = os.path.join(path, _seed_name)
        if os.path.exists(_seed) and not os.path.exists(_dest):
            try: shutil.copyfile(_seed, _dest)
            except Exception: pass
        elif _seed_name in ('WinClean.bat', 'winclean.py') and os.path.exists(_seed) and os.path.exists(_dest):
            try:
                with open(_dest, 'r', errors='ignore') as _f: _old = _f.read()
                if 'dx-seed-winclean-v2' not in _old:
                    shutil.copyfile(_seed, _dest)
            except Exception: pass
        elif _seed_name == 'automation_buy.py' and os.path.exists(_seed) and os.path.exists(_dest):
            try:
                with open(_dest, 'r', errors='ignore') as _f: _old = _f.read()
                if 'dx-seed-automation-buy-v2' not in _old:
                    shutil.copyfile(_seed, _dest)
            except Exception: pass
        elif _seed_name == 'video_downloader.py' and os.path.exists(_seed) and os.path.exists(_dest):
            try:
                with open(_dest, 'r', errors='ignore') as _f: _old = _f.read()
                if 'dx-seed-video-downloader-v1' not in _old:
                    shutil.copyfile(_seed, _dest)
            except Exception: pass
        elif _seed_name == 'playwright_test.py' and os.path.exists(_seed) and os.path.exists(_dest):
            # purono version-e visible preview chilo na — ekbar update kore dao
            try:
                with open(_dest, 'r', errors='ignore') as _f: _old = _f.read()
                if 'automation_preview' not in _old or ('PLAYWRIGHT_LOCAL_PASS' in _old and 'dx-seed-v2-exit0' not in _old):
                    shutil.copyfile(_seed, _dest)
            except Exception: pass
    return path

def get_venv_path():
    path = os.path.join(get_user_path(), 'lib_env')
    if not os.path.exists(path): os.makedirs(path)
    return path

def get_dir_size(path):
    total = 0
    try:
        for entry in os.scandir(path):
            if entry.is_file(): total += entry.stat().st_size
            elif entry.is_dir(): total += get_dir_size(entry.path)
    except: pass
    return total // (1024 * 1024)

def get_ram_usage():
    # Real used MB (MemAvailable diye); paoa na gele None — fake number na
    try:
        vals = {}
        with open('/proc/meminfo', 'r') as f:
            for line in f:
                p = line.split()
                if len(p) >= 2 and p[1].isdigit():
                    vals[p[0].rstrip(':')] = int(p[1])
        return (vals['MemTotal'] - vals.get('MemAvailable', vals['MemFree'])) // 1024
    except Exception:
        return None

# --- [REAL VPS HELPERS] pid liveness / process-tree kill / os-aware command splitter ---
_reaped_exit_codes = {}   # pid -> exit code (zombie reap korar somoy dhore rakha hoy)

def _pid_alive(pid):
    """Process alive check that is SAFE on Windows.

    Windows gotcha: os.kill(pid, 0) is not a harmless "check if exists" call here — it maps
    to GenerateConsoleCtrlEvent(CTRL_C_EVENT) for the process group, so every poll of the
    Stats / Process Manager tab sent Ctrl+C to the panel's console and silently shut the
    whole server down (and killed the running bots).
    """
    try:
        pid = int(pid)
    except Exception:
        return False
    if pid <= 0:
        return False
    if os.name == 'nt':
        try:
            import ctypes
            from ctypes import wintypes
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            STILL_ACTIVE = 259
            k32 = ctypes.windll.kernel32
            k32.OpenProcess.restype = wintypes.HANDLE
            h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if not h:
                return False
            try:
                code = wintypes.DWORD()
                if not k32.GetExitCodeProcess(h, ctypes.byref(code)):
                    return False
                return code.value == STILL_ACTIVE
            finally:
                k32.CloseHandle(h)
        except Exception:
            return False
    try:
        # reap zombie child (finished bot) — nahole os.kill(pid,0) success diye
        # icon stop-e atke thake, process list-eo Running dekhay
        done, _status = os.waitpid(pid, os.WNOHANG)
        if done == pid:
            try:
                _reaped_exit_codes[pid] = os.waitstatus_to_exitcode(_status)
            except Exception:
                pass
            return False
    except (ChildProcessError, OSError):
        pass
    try:
        with open(f'/proc/{pid}/stat', 'rb') as _f:
            if _f.read().rsplit(b')', 1)[-1].split()[0] == b'Z':
                return False
    except Exception:
        pass
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _kill_tree(pid):
    """Kill a process AND its children (taskkill /T /F on Windows, killpg elsewhere)."""
    try:
        pid = int(pid)
    except Exception:
        return False
    if pid <= 0:
        return False
    if os.name == 'nt':
        try:
            flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000)
            flags |= getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0x00000200)
            subprocess.run(['taskkill', '/PID', str(pid), '/T', '/F'],
                           capture_output=True, stdin=subprocess.DEVNULL,
                           creationflags=flags, timeout=20)
            return True
        except Exception:
            pass
        # ctypes fallback (kid-safe order: deepest children first)
        try:
            import ctypes
            from ctypes import wintypes
            k32 = ctypes.windll.kernel32
            TH32CS_SNAPPROCESS = 0x00000002
            PROCESS_TERMINATE = 0x0001

            class PROCESSENTRY32(ctypes.Structure):
                _fields_ = [('dwSize', wintypes.DWORD), ('cntUsage', wintypes.DWORD),
                            ('th32ProcessID', wintypes.DWORD),
                            ('th32DefaultHeapID', ctypes.POINTER(ctypes.c_ulong)),
                            ('th32ModuleID', wintypes.DWORD), ('cntThreads', wintypes.DWORD),
                            ('th32ParentProcessID', wintypes.DWORD),
                            ('pcPriClassBase', ctypes.c_long), ('dwFlags', wintypes.DWORD),
                            ('szExeFile', ctypes.c_char * 260)]

            snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
            kids = {}
            entry = PROCESSENTRY32()
            entry.dwSize = ctypes.sizeof(PROCESSENTRY32)
            if k32.Process32First(snap, ctypes.byref(entry)):
                while True:
                    kids.setdefault(entry.th32ParentProcessID, []).append(entry.th32ProcessID)
                    if not k32.Process32Next(snap, ctypes.byref(entry)):
                        break
            k32.CloseHandle(snap)

            def _kill_one(p):
                h = k32.OpenProcess(PROCESS_TERMINATE, False, p)
                if h:
                    k32.TerminateProcess(h, 1)
                    k32.CloseHandle(h)

            def _walk(p):
                for child in kids.get(p, []):
                    _walk(child)
                _kill_one(p)

            _walk(pid)
            return True
        except Exception:
            return False
    try:
        os.killpg(os.getpgid(pid), signal.SIGKILL)
        return True
    except Exception:
        try:
            os.kill(pid, signal.SIGKILL)
            return True
        except Exception:
            return False


def _browser_descendant_pids():
    """Panel-er descendant Chromium/Playwright-driver pid gula (/proc scan).
    Browser close-er por zombie renderer beche ache kina verify/kill korte lage."""
    if os.name == 'nt':
        return []
    me = os.getpid()
    ppid = {}
    cmd = {}
    try:
        for name in os.listdir('/proc'):
            if not name.isdigit():
                continue
            pid = int(name)
            try:
                with open(f'/proc/{pid}/stat', 'rb') as f:
                    ppid[pid] = int(f.read().rsplit(b')', 1)[-1].split()[1])
                with open(f'/proc/{pid}/cmdline', 'rb') as f:
                    cmd[pid] = f.read().replace(b'\0', b' ').decode('utf-8', 'replace').lower()
            except Exception:
                pass
    except Exception:
        return []
    def _is_desc(pid):
        seen = set()
        while pid and pid not in seen:
            if pid == me:
                return True
            seen.add(pid)
            pid = ppid.get(pid, 0)
        return False
    marks = ('chromium', 'headless_shell', 'chrome', 'playwright')
    return [pid for pid, c in cmd.items()
            if pid != me and any(m in c for m in marks) and _is_desc(pid)]


def _kill_browser_tree(wait_sec=3.0):
    """Browser close-er por beche thaka Chromium renderer/driver kill + zombie reap.
    Returns (killed_pids, remaining_pids)."""
    deadline = time.time() + wait_sec
    while True:
        left = _browser_descendant_pids()
        # zombie (Z state) alada: kill-e jabe na, reap lagbe
        alive = []
        for pid in left:
            try:
                with open(f'/proc/{pid}/stat', 'rb') as f:
                    if f.read().rsplit(b')', 1)[-1].split()[0] != b'Z':
                        alive.append(pid)
            except Exception:
                pass
        if not alive or time.time() >= deadline:
            break
        time.sleep(0.25)
    killed = []
    for pid in alive:
        if _kill_tree(pid):
            killed.append(pid)
    # zombie reap (bot exit code preserve kore)
    for _ in range(50):
        try:
            done, status = os.waitpid(-1, os.WNOHANG)
        except (ChildProcessError, OSError):
            break
        if done <= 0:
            break
        try:
            _reaped_exit_codes[done] = os.waitstatus_to_exitcode(status)
        except Exception:
            pass
    if killed:
        time.sleep(0.3)
    remaining = _browser_descendant_pids()
    # reap-er por zombie thakle parent driver more geche kina dekhe abar reap
    if remaining:
        for _ in range(50):
            try:
                done, status = os.waitpid(-1, os.WNOHANG)
            except (ChildProcessError, OSError):
                break
            if done <= 0:
                break
        remaining = _browser_descendant_pids()
    return killed, remaining


def _detached_kwargs():
    """Popen kwargs so a bot never shares the panel's console (Windows console events)."""
    if os.name == 'nt':
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000)
        flags |= getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0x00000200)
        return {'creationflags': flags}
    return {'start_new_session': True}


def _split_cmd(cmd):
    """shlex.split that survives Windows paths.

    posix-mode shlex eats backslashes, so "python users\\admin\\main.py" lost every
    backslash and became "usersadminmain.py" -> nothing ever ran in the terminal.
    """
    try:
        if os.name == 'nt':
            out = []
            for tok in shlex.split(cmd, posix=False):
                if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in ('"', "'"):
                    tok = tok[1:-1]
                out.append(tok)
            return out
        return shlex.split(cmd)
    except ValueError:
        return cmd.split()


# --- [REAL STATS] container cgroup + /proc — kono fake/estimated number na ---
# CPU: cgroup cpu.stat usage_usec delta (container), fallback /proc/stat delta (host).
# RAM: cgroup memory.current / memory.max (container limit, Render free = 512MB),
#      fallback /proc/meminfo (host, label-e sposhto bola hoy).
# Metric paoa na gele None -> UI '—' dekhay, invented number kokhono na.
_PANEL_START_TS = time.time()
_stat_lock = threading.Lock()
_stat_prev = {'cg_cpu_usec': None, 'cg_cpu_ts': 0.0, 'host_cpu': None, 'host_cpu_ts': 0.0,
              'net': None, 'net_ts': 0.0, 'win_cpu': None, 'win_cpu_ts': 0.0, 'ram_peak': None}
_proc_prev = {}   # pid -> (cpu_seconds, ts)


def _read_text(path):
    try:
        with open(path, 'r') as f:
            return f.read().strip()
    except Exception:
        return None


def _cgroup_dirs():
    """Nijer cgroup dir + ancestor gula (memory.current jekhane pawa jay)."""
    dirs = []
    _override = os.environ.get('DX_CGROUP_DIR', '').strip()
    if _override:
        dirs.append(_override)
    cg = _read_text('/proc/self/cgroup') or ''
    for line in cg.splitlines():
        parts = line.split(':', 2)
        if len(parts) == 3 and parts[0] == '0':
            rel = parts[2].strip('/')
            d = os.path.join('/sys/fs/cgroup', rel) if rel else '/sys/fs/cgroup'
            while d.startswith('/sys/fs/cgroup'):
                dirs.append(d)
                if d == '/sys/fs/cgroup':
                    break
                d = os.path.dirname(d)
    if '/sys/fs/cgroup' not in dirs:
        dirs.append('/sys/fs/cgroup')
    return dirs


def _cg_memory():
    """(used_bytes, limit_bytes|None, source) — cgroup v2, tarpor v1."""
    for d in _cgroup_dirs():
        cur = _read_text(os.path.join(d, 'memory.current'))
        if cur is not None and cur.isdigit():
            mx = _read_text(os.path.join(d, 'memory.max'))
            limit = int(mx) if (mx and mx.isdigit()) else None
            return int(cur), limit, 'cgroup v2 memory.current/memory.max'
    usage = _read_text('/sys/fs/cgroup/memory/memory.usage_in_bytes')
    if usage and usage.isdigit():
        lim = _read_text('/sys/fs/cgroup/memory/memory.limit_in_bytes')
        limit = int(lim) if (lim and lim.isdigit() and int(lim) < (1 << 62)) else None
        return int(usage), limit, 'cgroup v1 memory.usage_in_bytes'
    return None, None, None


def _cg_memory_breakdown():
    """memory.stat theke honest breakdown: anon+kernel+shmem = real RAM (shmem/tmpfs reclaimable na), file =
    page cache (reclaimable, dorkar hole kernel chere dey), kernel = slab etc.
    memory.current = mot (anon+file+kernel pray). Na paoa gele sob None."""
    out = {'ram_anon_bytes': None, 'ram_file_bytes': None, 'ram_kernel_bytes': None,
           'ram_shmem_bytes': None, 'ram_reclaimable_bytes': None, 'ram_real_bytes': None}
    for d in _cgroup_dirs():
        txt = _read_text(os.path.join(d, 'memory.stat'))
        if not txt:
            continue
        vals = {}
        for line in txt.splitlines():
            p = line.split()
            if len(p) == 2 and p[1].isdigit():
                vals[p[0]] = int(p[1])
        if 'anon' not in vals and 'file' not in vals:
            continue
        out['ram_anon_bytes'] = vals.get('anon')
        out['ram_file_bytes'] = vals.get('file')
        out['ram_kernel_bytes'] = vals.get('kernel')
        out['ram_shmem_bytes'] = vals.get('shmem')
        # inactive_file = cache-er jeta age reclaim hoy; na thakle puro file-i reclaimable
        out['ram_reclaimable_bytes'] = vals.get('inactive_file', vals.get('file'))
        if vals.get('anon') is not None:
            out['ram_real_bytes'] = vals['anon'] + (vals.get('kernel') or 0) + (vals.get('shmem') or 0)
        return out
    return out


def _cg_cpu_usec():
    for d in _cgroup_dirs():
        txt = _read_text(os.path.join(d, 'cpu.stat'))
        if txt:
            for line in txt.splitlines():
                if line.startswith('usage_usec'):
                    try:
                        return int(line.split()[1])
                    except Exception:
                        pass
    usage = _read_text('/sys/fs/cgroup/cpuacct/cpuacct.usage')
    if usage and usage.isdigit():
        return int(usage) // 1000
    return None


def _cg_cpu_limit_cores():
    """cpu.max quota/period -> cores (Render free ~0.1). Limit na thakle None."""
    for d in _cgroup_dirs():
        txt = _read_text(os.path.join(d, 'cpu.max'))
        if txt:
            p = txt.split()
            if len(p) == 2 and p[0].isdigit() and p[1].isdigit() and int(p[1]) > 0:
                return int(p[0]) / int(p[1])
            if len(p) == 2 and p[0] == 'max':
                return None
    quota = _read_text('/sys/fs/cgroup/cpu/cpu.cfs_quota_us')
    period = _read_text('/sys/fs/cgroup/cpu/cpu.cfs_period_us')
    if quota and period and quota.lstrip('-').isdigit() and period.isdigit():
        q, per = int(quota), int(period)
        if q > 0 and per > 0:
            return q / per
    return None


def _meminfo_vals():
    txt = _read_text('/proc/meminfo')
    vals = {}
    if txt:
        for line in txt.splitlines():
            p = line.split()
            if len(p) >= 2 and p[1].isdigit():
                vals[p[0].rstrip(':')] = int(p[1]) * 1024
    return vals


def _host_mem():
    """(used_bytes, total_bytes) /proc/meminfo theke, MemAvailable diye."""
    vals = _meminfo_vals()
    total = vals.get('MemTotal')
    avail = vals.get('MemAvailable', vals.get('MemFree'))
    if total and avail is not None:
        return total - avail, total
    return None, None


def _host_memory_breakdown():
    """Onno host-e (cgroup limit nai) /proc/meminfo thekei real RAM breakdown:
    anon = Active(anon)+Inactive(anon), kernel = Slab, shmem = Shmem (tmpfs,
    real RAM), file/cache = Cached+Buffers (reclaimable)."""
    vals = _meminfo_vals()
    out = {'ram_anon_bytes': None, 'ram_file_bytes': None, 'ram_kernel_bytes': None,
           'ram_shmem_bytes': None, 'ram_reclaimable_bytes': None, 'ram_real_bytes': None}
    if not vals.get('MemTotal'):
        return out
    anon = (vals.get('Active(anon)') or 0) + (vals.get('Inactive(anon)') or 0)
    kernel = vals.get('Slab') or 0
    shmem = vals.get('Shmem') or 0
    cache = (vals.get('Cached') or 0) + (vals.get('Buffers') or 0)
    out.update({'ram_anon_bytes': anon or None, 'ram_kernel_bytes': kernel or None,
                'ram_shmem_bytes': shmem, 'ram_file_bytes': cache or None,
                'ram_reclaimable_bytes': cache or None,
                'ram_real_bytes': (anon + kernel + shmem) or None})
    return out


def _host_cpu_times():
    txt = _read_text('/proc/stat')
    if not txt:
        return None
    for line in txt.splitlines():
        if line.startswith('cpu '):
            p = [int(x) for x in line.split()[1:]]
            idle = p[3] + (p[4] if len(p) > 4 else 0)
            return sum(p), idle
    return None


def _win_cpu_ram():
    """Windows: GetSystemTimes delta + GlobalMemoryStatusEx (real)."""
    import ctypes
    from ctypes import wintypes
    idle, kernel, user = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
    cpu = None
    if ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
        q = lambda ft: (ft.dwHighDateTime << 32) | ft.dwLowDateTime
        cur = (q(idle), q(kernel), q(user))
        now = time.time()
        with _stat_lock:
            prev, prev_ts = _stat_prev['win_cpu'], _stat_prev['win_cpu_ts']
            _stat_prev['win_cpu'], _stat_prev['win_cpu_ts'] = cur, now
        if prev and now > prev_ts:
            di = cur[0] - prev[0]
            total = (cur[1] - prev[1]) + (cur[2] - prev[2])
            if total > 0:
                cpu = round(max(0.0, min(100.0, (total - di) / total * 100)), 1)

    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [('dwLength', ctypes.c_ulong), ('dwMemoryLoad', ctypes.c_ulong),
                    ('ullTotalPhys', ctypes.c_ulonglong), ('ullAvailPhys', ctypes.c_ulonglong),
                    ('ullTotalPageFile', ctypes.c_ulonglong), ('ullAvailPageFile', ctypes.c_ulonglong),
                    ('ullTotalVirtual', ctypes.c_ulonglong), ('ullAvailVirtual', ctypes.c_ulonglong),
                    ('ullAvailExtendedVirtual', ctypes.c_ulonglong)]
    st = MEMORYSTATUSEX()
    st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    used = total = None
    if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
        used = st.ullTotalPhys - st.ullAvailPhys
        total = st.ullTotalPhys
    return cpu, used, total


def _real_stats():
    """Sob real metric ek jaygay. Unavailable = None (UI '—')."""
    now = time.time()
    out = {'cpu_percent': None, 'cpu_source': None, 'cpu_limit_cores': None,
           'cpu_cores_used': None, 'host_cpu_percent': None,
           'ram_used_bytes': None, 'ram_limit_bytes': None, 'ram_percent': None,
           'ram_source': None, 'host_ram_used_bytes': None, 'host_ram_total_bytes': None,
           'ram_anon_bytes': None, 'ram_file_bytes': None, 'ram_kernel_bytes': None,
           'ram_shmem_bytes': None, 'ram_reclaimable_bytes': None, 'ram_real_bytes': None,
           'load': None, 'net_in_bps': None, 'net_out_bps': None,
           'net_in_total_bytes': None, 'net_out_total_bytes': None,
           'panel_uptime_sec': int(now - _PANEL_START_TS), 'host_uptime_sec': None}
    try:
        out['load'] = [round(x, 2) for x in os.getloadavg()]
    except Exception:
        pass
    up = _read_text('/proc/uptime')
    if up:
        try:
            out['host_uptime_sec'] = int(float(up.split()[0]))
        except Exception:
            pass

    if os.name == 'nt':
        try:
            cpu, used, total = _win_cpu_ram()
            out.update({'cpu_percent': cpu, 'cpu_source': 'Windows GetSystemTimes',
                        'ram_used_bytes': used, 'ram_limit_bytes': total,
                        'ram_source': 'Windows GlobalMemoryStatusEx'})
        except Exception:
            pass
    else:
        # --- RAM: container cgroup age, host pore (label alada) ---
        used, limit, src = _cg_memory()
        out.update(_cg_memory_breakdown())
        h_used, h_total = _host_mem()
        out['host_ram_used_bytes'], out['host_ram_total_bytes'] = h_used, h_total
        if used is not None and limit:
            out['ram_used_bytes'], out['ram_limit_bytes'], out['ram_source'] = used, limit, src
        elif h_used is not None and h_total:
            # Onno host / cgroup limit nai: /proc/meminfo real host RAM + breakdown.
            out['ram_used_bytes'], out['ram_limit_bytes'] = h_used, h_total
            out['ram_source'] = 'host /proc/meminfo MemTotal-MemAvailable (cgroup limit nai)'
            if out.get('ram_real_bytes') is None:
                out.update(_host_memory_breakdown())
        else:
            rss = None
            _st = _read_text('/proc/self/status') or ''
            for _line in _st.splitlines():
                if _line.startswith('VmRSS:'):
                    try: rss = int(_line.split()[1]) * 1024
                    except Exception: pass
            out['ram_used_bytes'] = rss
            out['ram_limit_bytes'] = None
            out['ram_source'] = 'panel process RSS (host RAM paoa jayni)'
        # Peak RAM: cgroup memory.peak (container) else process VmHWM; track max observed.
        _peak = None
        for _d in _cgroup_dirs():
            _pk = _read_text(os.path.join(_d, 'memory.peak'))
            if _pk and _pk.isdigit():
                _peak = int(_pk); break
        if _peak is None:
            for _line in (_read_text('/proc/self/status') or '').splitlines():
                if _line.startswith('VmHWM:'):
                    try: _peak = int(_line.split()[1]) * 1024
                    except Exception: pass
        with _stat_lock:
            _cur_peak = _stat_prev.get('ram_peak')
            _cand = [x for x in (_peak, out.get('ram_used_bytes'), _cur_peak) if x]
            _stat_prev['ram_peak'] = max(_cand) if _cand else None
            out['ram_peak_bytes'] = _stat_prev['ram_peak']
        # --- CPU: cgroup usage_usec delta ---
        limit_cores = _cg_cpu_limit_cores()
        out['cpu_limit_cores'] = round(limit_cores, 3) if limit_cores else None
        cg_usec = _cg_cpu_usec()
        host_times = _host_cpu_times()
        with _stat_lock:
            prev_usec, prev_ts = _stat_prev['cg_cpu_usec'], _stat_prev['cg_cpu_ts']
            prev_host, prev_host_ts = _stat_prev['host_cpu'], _stat_prev['host_cpu_ts']
            if cg_usec is not None:
                _stat_prev['cg_cpu_usec'], _stat_prev['cg_cpu_ts'] = cg_usec, now
            if host_times is not None:
                _stat_prev['host_cpu'], _stat_prev['host_cpu_ts'] = host_times, now
        if cg_usec is not None and prev_usec is not None and now > prev_ts and cg_usec >= prev_usec:
            cores_used = (cg_usec - prev_usec) / 1e6 / (now - prev_ts)
            out['cpu_cores_used'] = round(cores_used, 3)
            denom = limit_cores if limit_cores else 1.0
            out['cpu_percent'] = round(max(0.0, cores_used / denom * 100), 1)
            out['cpu_source'] = ('cgroup cpu.stat (% of CPU limit)' if limit_cores
                                 else 'cgroup cpu.stat (% of 1 core, limit nai)')
        if host_times is not None and prev_host is not None and now > prev_host_ts:
            d_total = host_times[0] - prev_host[0]
            d_idle = host_times[1] - prev_host[1]
            if d_total > 0:
                out['host_cpu_percent'] = round(max(0.0, min(100.0, (d_total - d_idle) / d_total * 100)), 1)
        if out['cpu_percent'] is None and out['host_cpu_percent'] is not None:
            out['cpu_percent'] = out['host_cpu_percent']
            out['cpu_source'] = 'host /proc/stat (container CPU paoa jayni)'

    if out['ram_used_bytes'] is not None and out['ram_limit_bytes']:
        out['ram_percent'] = round(out['ram_used_bytes'] / out['ram_limit_bytes'] * 100, 1)

    # --- Network: /proc/net/dev sob non-loopback interface, rate = delta/time ---
    net = _net_totals()
    if net is not None:
        out['net_in_total_bytes'], out['net_out_total_bytes'] = net
        with _stat_lock:
            prev_net, prev_net_ts = _stat_prev['net'], _stat_prev['net_ts']
            _stat_prev['net'], _stat_prev['net_ts'] = net, now
        if prev_net is not None and now > prev_net_ts and net[0] >= prev_net[0] and net[1] >= prev_net[1]:
            out['net_in_bps'] = round((net[0] - prev_net[0]) / (now - prev_net_ts))
            out['net_out_bps'] = round((net[1] - prev_net[1]) / (now - prev_net_ts))
    return out


def _net_totals():
    if os.name == 'nt':
        return None
    txt = _read_text('/proc/net/dev')
    if not txt:
        return None
    rx = tx = 0
    found = False
    for line in txt.splitlines()[2:]:
        if ':' not in line:
            continue
        iface, rest = line.split(':', 1)
        if iface.strip() == 'lo':
            continue
        p = rest.split()
        if len(p) >= 9:
            rx += int(p[0]); tx += int(p[8]); found = True
    return (rx, tx) if found else None


def _proc_cpu_ram(pid):
    """Per-process real CPU% (delta) + RSS. /proc theke; Windows-e None."""
    if os.name == 'nt' or not pid:
        return None, None
    rss = None
    status = _read_text(f'/proc/{pid}/status')
    if status:
        for line in status.splitlines():
            if line.startswith('VmRSS:'):
                try:
                    rss = int(line.split()[1]) * 1024
                except Exception:
                    pass
    cpu_pct = None
    stat = _read_text(f'/proc/{pid}/stat')
    if stat:
        try:
            fields = stat.rsplit(')', 1)[-1].split()
            # fields[0]=state(3), utime=14 -> idx 11, stime=15 -> idx 12
            ticks = int(fields[11]) + int(fields[12])
            clk = os.sysconf('SC_CLK_TCK')
            cpu_sec = ticks / clk
            now = time.time()
            with _stat_lock:
                prev = _proc_prev.get(pid)
                _proc_prev[pid] = (cpu_sec, now)
                if len(_proc_prev) > 200:
                    for k in list(_proc_prev)[:100]:
                        _proc_prev.pop(k, None)
            if prev and now > prev[1] and cpu_sec >= prev[0]:
                cpu_pct = round((cpu_sec - prev[0]) / (now - prev[1]) * 100, 1)
        except Exception:
            pass
    return cpu_pct, rss


def _fmt_bytes(n):
    if n is None:
        return '—'
    n = float(n)
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if abs(n) < 1024 or unit == 'TB':
            return f"{n:.0f}{unit}" if unit in ('B', 'KB') else f"{n:.1f}{unit}"
        n /= 1024
    return '—'


def _fmt_rate(bps):
    return '—' if bps is None else _fmt_bytes(bps) + '/s'


def _fmt_dur(sec):
    if sec is None:
        return '—'
    sec = int(sec)
    d, sec = divmod(sec, 86400)
    h, sec = divmod(sec, 3600)
    m, s = divmod(sec, 60)
    return (f"{d}d " if d else '') + f"{h}h {m}m {s}s"


# ══════════════════════════════════════════════════════════════
# [24/7 BOT ENGINE] — detached spawn · PID persistence · auto-restart
#   • bot প্যানেলের pipe-এ বাঁধা নয় → প্যানেল বন্ধ/ক্র্যাশ হলেও bot চলে
#   • PID + auto-restart ফ্ল্যাগ users/<user>/vps_bots.json-এ সেভ → প্যানেল
#     রিস্টার্টে নতুন কপি না বানিয়ে পুরনো bot-টাই adopt করা হয়
#   • supervisor প্রতি ২০ সেকেন্ডে চেক করে bot মরে গেলে আবার চালু করে
# ══════════════════════════════════════════════════════════════
BOT_STATE_FILE = 'vps_bots.json'
BOT_RESTART_MIN_GAP = 12      # সেকেন্ড — restart storm আটকাতে
SUPERVISOR_INTERVAL = 20      # সেকেন্ড
CRASHLOOP_FAST_EXIT = 8       # সেকেন্ডের মধ্যে মরে গেলে "fast exit" (শুধু লগে দেখানোর জন্য)
CRASHLOOP_MAX_FAILS = 3       # পরপর এতবার মরে গেলে auto-restart বন্ধ
CRASHLOOP_RESET_AFTER = 60    # এত সেকেন্ড টিকে থাকলে fail গণনা রিসেট (মাঝে মাঝে ক্র্যাশ করা বট আটকাবে না)
_bot_last_restart = {}        # file_key -> ts
_auto_started = set()         # file_key -> supervisor একবারই হ্যান্ডেল করবে
_bot_procs = {}               # file_key -> Popen (exit code dhorar jonno)
_bot_exit = {}                # file_key -> (pid, exit_code)
_bot_stdin_lock = threading.Lock()  # stdin write ekbare ekta kore (line mishbe na)


def _close_bot_stdin(file_key):
    proc = _bot_procs.get(file_key)
    try:
        if proc is not None and proc.stdin and not proc.stdin.closed:
            proc.stdin.close()
    except Exception:
        pass


def _watch_bot(file_key, proc):
    """Process sesh hole exit code record kore — supervisor eta diye
    normal finish (exit 0, restart NA) vs crash (non-zero, restart) alada kore."""
    try:
        code = proc.wait()
    except Exception:
        code = None
    # _pid_alive age reap kore thakle Popen.wait() bhul kore 0 dite pare —
    # tokhon asol code _reaped_exit_codes-e ache, setai nao
    code = _reaped_exit_codes.pop(proc.pid, code)
    _bot_exit[file_key] = (proc.pid, code)
    try:
        if proc.stdin and not proc.stdin.closed:
            proc.stdin.close()
    except Exception:
        pass
    if _bot_procs.get(file_key) is proc:
        _bot_procs.pop(file_key, None)
    # icon/process list jeno sathe sathe play/offline dekhay (pid match holei)
    if running_processes.get(file_key) == proc.pid:
        running_processes.pop(file_key, None)
        file_start_times.pop(file_key, None)


def _user_limit_mb(u):
    """'2GB' / '512MB' → MB সংখ্যা"""
    s = str(u.get('memory', '512MB')).upper()
    m = re.search(r'(\d+)', s)
    if not m:
        try:
            return float(u.get('disk', 1024) or 1024)
        except Exception:
            return 1024.0
    v = float(m.group(1))
    if 'GB' in s:
        return v * 1024
    if 'KB' in s:
        return v / 1024
    return v


def _bot_state_path(user_dir):
    return os.path.join(user_dir, BOT_STATE_FILE)


def _load_bot_state(user_dir):
    try:
        with open(_bot_state_path(user_dir), 'r', encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_bot_state(user_dir, state):
    try:
        with open(_bot_state_path(user_dir), 'w', encoding='utf-8') as f:
            json.dump(state, f, indent=2)
    except Exception as e:
        print(f'⚠️ [24/7] bot state save failed: {e}')


def _register_bot(user_dir, filename, pid, auto=True, fails=None):
    st = _load_bot_state(user_dir)
    old = st.get(filename) or {}
    st[filename] = {'pid': int(pid), 'started': time.time(), 'auto': bool(auto),
                    'fails': int(old.get('fails') or 0) if fails is None else int(fails)}
    _save_bot_state(user_dir, st)


def _unregister_bot(user_dir, filename):
    st = _load_bot_state(user_dir)
    if filename in st:
        st.pop(filename, None)
        _save_bot_state(user_dir, st)


def _mark_bot_stopped(user_dir, filename):
    """ইউজার নিজে Stop চাপল → স্টেটে 'stopped' দাগ রাখি।

    আগে এন্ট্রি মুছে ফেলা হতো, ফলে প্যানেল রিস্টার্ট/পরের রানে boot_bots_v2
    main.py আবার নিজে থেকে চালু করে দিত (Stop তবুও sticky ছিল না)।
    এখন Run চাপলে _register_bot নতুন এন্ট্রি লিখে দাগ মুছে দেয়।
    """
    try:
        st = _load_bot_state(user_dir)
        st[filename] = {'pid': 0, 'started': 0, 'auto': False, 'fails': 0, 'stopped': True}
        _save_bot_state(user_dir, st)
    except Exception as e:
        print(f'⚠️ [24/7] bot stop-mark failed: {e}')


def _proc_image(pid):
    """pid-এর executable নাম (python.exe / node.exe …) — PID reuse আটকাতে"""
    if os.name != 'nt':
        return ''
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.windll.kernel32
        k32.OpenProcess.restype = wintypes.HANDLE
        h = k32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ''
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(1024)
            if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                return os.path.basename(buf.value).lower()
            return ''
        finally:
            k32.CloseHandle(h)
    except Exception:
        return ''


def _append_bot_log(user_dir, filename, text):
    try:
        with open(os.path.join(user_dir, f'{filename}.log'), 'a', encoding='utf-8', errors='replace') as f:
            f.write(text)
    except Exception:
        pass


def _rotate_log_if_big(path, limit_mb=8):
    """লগ limit-এর বেশি বড় হলে এক ধাপ রোটেট (.log → .log.1)।

    spawn_bot-এ ডাকা হয় — তখন পুরনো প্রসেস মরা, তাই Windows-এ rename আটকায় না।
    আগে main.py.log ৩৫–৪০ MB পর্যন্ত বাড়ত, সেটা আটকাতে।
    """
    try:
        if os.path.exists(path) and os.path.getsize(path) > limit_mb * 1024 * 1024:
            old = path + '.1'
            if os.path.exists(old):
                os.remove(old)
            os.replace(path, old)
    except Exception:
        pass


def spawn_bot(user, user_dir, filename, auto=True, note='', reset_fails=False):
    """bot চালু/আবার চালু — সম্পূর্ণ detached, নিজের log ফাইলে output।

    return (pid|None, error_text)
    """
    file_path = os.path.join(user_dir, filename)
    if not os.path.exists(file_path):
        return None, 'file not found'
    log_file_path = os.path.join(user_dir, f'{filename}.log')

    env = _clean_env()
    # request context ছাড়াও চলে (boot-এ supervisor/boot_bots_v2 থেকে ডাকা হয়)
    env['PYTHONPATH'] = os.path.join(user_dir, 'lib_env') + os.pathsep + env.get('PYTHONPATH', '')
    env['PYTHONUNBUFFERED'] = '1'
    env['PYTHONIOENCODING'] = 'utf-8'
    env['PYTHONUTF8'] = '1'
    nm = user_node_modules(user_dir)
    if nm:
        env['NODE_PATH'] = nm
    _augment_path(env)

    try:
        cmd = get_runtime_cmd(filename, file_path)
    except Exception as e:
        _append_bot_log(user_dir, filename, f'\n❌ [{time.strftime("%d-%m-%Y %H:%M:%S")}] {e}\n')
        return None, str(e)

    stamp = time.strftime('%d-%m-%Y %H:%M:%S')
    header = (f"\n{'=' * 58}\n[{stamp}] ▶ {filename} START{' · ' + note if note else ''}"
              f"\n{'=' * 58}\n")
    _rotate_log_if_big(log_file_path)   # ৮ MB-র বেশি হলে পুরনো লগ → .log.1 (ডিস্ক ভরে না)
    try:
        lf = open(log_file_path, 'a', encoding='utf-8', errors='replace')
        lf.write(header)
        lf.flush()
    except Exception as e:
        return None, f'log open failed: {e}'

    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,   # interactive input() — Log Terminal input box theke line jabe
            stdout=lf,
            stderr=subprocess.STDOUT,
            env=env,
            cwd=user_dir,
            **_detached_kwargs()
        )
    except Exception as e:
        try:
            lf.write(f'❌ launch failed: {e}\n')
            lf.close()
        except Exception:
            pass
        return None, f'launch failed: {e}'
    finally:
        try:
            lf.close()   # child-এর নিজের handle আছে, parent-এর কপি বন্ধ
        except Exception:
            pass

    file_key = f'{user}_{filename}'
    running_processes[file_key] = proc.pid
    file_start_times[file_key] = time.time()
    _bot_procs[file_key] = proc
    _bot_exit.pop(file_key, None)
    threading.Thread(target=_watch_bot, args=(file_key, proc), daemon=True).start()
    _register_bot(user_dir, filename, proc.pid, auto=auto,
                  fails=(0 if reset_fails else None))
    _bot_last_restart[file_key] = time.time()
    print(f"✅ [24/7] {user}/{filename} → PID {proc.pid} (auto-restart={auto})")
    return proc.pid, ''


def _bot_supervisor():
    """প্রতি ২০ সেকেন্ডে: মরে যাওয়া bot আবার চালু করা (24/7 watchdog)।

    প্রথম পাসটা সাথে সাথে চালানো হয়, যাতে প্যানেল রিস্টার্টের পর পরেই
    সব bot ফিরে আসে (৩০+ সেকেন্ড অপেক্ষা করতে না হয়)।
    """
    while True:
        try:
            for username in os.listdir(USERS_ROOT):
                user_dir = os.path.join(USERS_ROOT, username)
                if not os.path.isdir(user_dir):
                    continue
                state = _load_bot_state(user_dir)
                if not state:
                    continue
                for filename, info in list(state.items()):
                    file_key = f'{username}_{filename}'
                    if not os.path.exists(os.path.join(user_dir, filename)):
                        _unregister_bot(user_dir, filename)
                        running_processes.pop(file_key, None)
                        file_start_times.pop(file_key, None)
                        continue
                    if info.get('stopped'):
                        # ইউজার নিজে থেমেছে / crash-loop-এ অটো-রিস্টার্ট বন্ধ — supervisor আর ছোঁবে না
                        continue
                    pid = int(info.get('pid') or 0)
                    if pid and _pid_alive(pid):
                        running_processes.setdefault(file_key, pid)
                        # অনেকক্ষণ টিকে থাকলে আগের fail-গণনা রিসেট
                        started = float(info.get('started') or 0)
                        if info.get('fails') and started and (time.time() - started) >= CRASHLOOP_RESET_AFTER:
                            st = _load_bot_state(user_dir)
                            if filename in st and int(st[filename].get('fails') or 0) != 0:
                                st[filename]['fails'] = 0
                                _save_bot_state(user_dir, st)
                        continue

                    # ── bot মরে গেছে ──
                    running_processes.pop(file_key, None)
                    file_start_times.pop(file_key, None)
                    # fresh state: user Stop diye thakle pending restart-o cancel
                    _fresh = _load_bot_state(user_dir).get(filename) or {}
                    if _fresh.get('stopped'):
                        continue
                    if int(_fresh.get('pid') or 0) != pid:
                        continue   # user nije abar Run koreche — notun pid supervisor-er na
                    _exit = _bot_exit.pop(file_key, None)
                    exit_code = _exit[1] if (_exit and _exit[0] == pid) else _reaped_exit_codes.pop(pid, None)
                    if exit_code == 0:
                        # Normal finish (PASS/one-shot script) — auto-restart HOBE NA.
                        # 'stopped' dag: panel restart-eo nije theke uthbe na, Run chaplei uthbe.
                        _mark_bot_stopped(user_dir, filename)
                        _append_bot_log(user_dir, filename,
                                        f"[{time.strftime('%d-%m-%Y %H:%M:%S')}] ✅ finished normally "
                                        f"(exit 0) — auto-restart hobe na. Abar chalate Run chapুন।\n")
                        continue
                    # EOFError = script input() chaichilo kintu stdin bondho chilo.
                    # Restart korle abar ek-i EOF crash loop hobe — tai restart na kore
                    # stopped dag diye dao; user Run chaple input box shoho abar cholbe.
                    try:
                        with open(os.path.join(user_dir, f'{filename}.log'), 'r',
                                  encoding='utf-8', errors='ignore') as _lf:
                            _tail = _lf.read()[-4000:]
                    except Exception:
                        _tail = ''
                    if 'EOFError' in _tail:
                        _mark_bot_stopped(user_dir, filename)
                        _append_bot_log(user_dir, filename,
                                        f"[{time.strftime('%d-%m-%Y %H:%M:%S')}] ⌨️ input() EOF crash — "
                                        f"auto-restart bondho (loop hobe na). Abar Run kore Log Terminal-er "
                                        f"nicher input box-e likhe Enter chapুন।\n")
                        continue
                    if not info.get('auto', True):
                        _unregister_bot(user_dir, filename)
                        continue
                    started = float(info.get('started') or 0)
                    lived = (time.time() - started) if started else 0
                    fast = lived < CRASHLOOP_FAST_EXIT
                    # আগে fails শুধু fast-exit-এ বাড়ত, কিন্তু supervisor ২০ সেকেন্ডে চেক করে —
                    # তাই ৮ সেকেন্ডের বেশি বেঁচে থেকে মরা স্ক্রিপ্ট (যেমন print("hi")) কখনো
                    # fast-exit ধরা পড়ত না → প্রতি ২০ সেকেন্ডে অনন্তকাল রিস্টার্ট হতো।
                    # এখন প্রতিবার মরলেই fail গোনা হয়; ৬০ সেকেন্ড টিকে থাকলে রিসেট হয়।
                    fails = int(info.get('fails') or 0) + 1
                    _append_bot_log(user_dir, filename,
                                    f"[{time.strftime('%d-%m-%Y %H:%M:%S')}] ⛔ crashed "
                                    f"(exit={exit_code}, lived={int(lived)}s, fast_exit={fast}, fails={fails})\n")
                    if fails >= CRASHLOOP_MAX_FAILS:
                        st = _load_bot_state(user_dir)
                        if filename in st:
                            st[filename]['auto'] = False
                            st[filename]['fails'] = fails
                            st[filename]['stopped'] = True   # পরের বার প্যানেল চালু হলেও নিজে থেকে উঠবে না
                            _save_bot_state(user_dir, st)
                        _append_bot_log(user_dir, filename,
                                        f"🚫 পরপর {fails} বার মরে গেছে — auto-restart বন্ধ করা হলো। "
                                        f"স্ক্রিপ্ট ঠিক করে আবার Run চাপুন।\n")
                        continue
                    # exponential backoff: 12s, 24s, ... (cap 60s); opekkhar majhe
                    # user Stop dile / nije Run korle pending restart cancel
                    backoff = min(60, BOT_RESTART_MIN_GAP * (2 ** (fails - 1)))
                    gap = time.time() - _bot_last_restart.get(file_key, 0)
                    wait_s = max(0, backoff - gap)
                    cancelled = False
                    while wait_s > 0:
                        time.sleep(min(1, wait_s))
                        wait_s -= 1
                        _now = _load_bot_state(user_dir).get(filename) or {}
                        if _now.get('stopped') or int(_now.get('pid') or 0) != pid:
                            cancelled = True
                            break
                    if cancelled:
                        continue
                    st = _load_bot_state(user_dir)
                    _cur = st.get(filename) or {}
                    if _cur.get('stopped') or int(_cur.get('pid') or 0) != pid:
                        continue   # Stop / manual Run — pending restart cancel
                    st[filename]['fails'] = fails
                    _save_bot_state(user_dir, st)
                    spawn_bot(username, user_dir, filename, auto=True,
                              note=f'auto-restart #{fails}')
        except Exception as e:
            print(f'⚠️ [24/7] supervisor error: {e}')
        time.sleep(SUPERVISOR_INTERVAL)


# --- গ্লোবাল স্টোরেজ ---
console_logs = {"terminal": "টার্মিনাল প্রস্তুত...\n"}
user_cwd = {}  # per-user terminal working directory
running_processes = {}
file_start_times = {}
term_modes = {}   # term key -> 'cmd' | 'ps'
term_procs = {}   # term key -> চলমান Popen (Ctrl+C cancel-এর জন্য)
term_busy_counts = {}  # term key -> queued/running external commands
term_locks = {}
term_env = {}     # term key -> {'venv': venv_path} — venv activation state

def venv_python(log_key, default_py):
    """venv active হলে venv-এর python ফেরত দাও (real PC feel)"""
    vp = term_env.get(log_key, {}).get('venv', '')
    if vp:
        vpy = os.path.join(vp, 'Scripts', 'python.exe') if os.name == 'nt' else os.path.join(vp, 'bin', 'python')
        if os.path.exists(vpy):
            return vpy
    return default_py

def term_key(user, term_id):
    """main/empty → f"{user}_terminal" (পুরনো কোডের সাথে compatible), extra → f"{user}_term_{id}" """
    if not term_id or term_id == 'main':
        return f"{user}_terminal"
    return f"{user}_term_{term_id}"

# --- [SHADOW ACTIVITY TRACKER] ---
user_activities = {}

def log_activity(action, details):
    if 'username' not in session: return
    u = session['username']
    if u not in user_activities:
        user_activities[u] = []
    
    entry = {
        "action": action,
        "details": details,
        "time": time.strftime("%I:%M %p"), # এখানে %H এর বদলে %I:%M %p দিন
        "ip": request.remote_addr
    }
    user_activities[u].insert(0, entry) # Newest first
    user_activities[u] = user_activities[u][:20] # Limit to 20 logs

# --- [FIXED] START, STOP, RESTART লজিক ---

import time

def capture(fk, fn, p, log_file_path):
    try:
        # ফাইলটি .html ফরম্যাটে সেভ করলে ব্রাউজারে কালার দেখা যাবে
        with open(log_file_path, "a", encoding="utf-8") as f:
            
            # Start message in Green (HTML Style)
            start_time = time.strftime('%H:%M:%S')
            f.write(f'<div style="color: #2ecc71;">[{start_time}] 💞 {fn} sᴛᴀʀᴛɪɴɢ...</div>\n')
            f.flush()
            
            for line in iter(p.stdout.readline, b''):
                decoded_line = line.decode('utf-8', errors='ignore')
                # সাধারণ লাইনগুলো সাদা বা কালো রঙে থাকবে
                f.write(f'<div style="color: #ffffff; background: #1e1e1e; font-family: monospace;">{decoded_line}</div>')
                f.flush()
                
            p.stdout.close()
            
            # Stop message in Red (HTML Style)
            stop_time = time.strftime('%H:%M:%S')
            f.write(f'<div style="color: #e74c3c;">[{stop_time}] ⛔ pʀᴏᴄᴇss sᴛᴏᴘᴘᴇᴅ।</div>\n')
            f.flush()
            
    except Exception as e:
        print(f"Logging Error: {e}")
    finally:
        if fk in running_processes: del running_processes[fk]
        if fk in file_start_times: del file_start_times[fk]


@app.route('/run/<path:filename>')
def start_file(filename):
    if 'username' not in session: return jsonify({"status":"error", "msg":"Login first"})
    
    user = session['username']
    users = load_users()
    u = users.get(user, {})
    
    user_dir = get_user_path()
    current_usage_mb = get_dir_size(user_dir)
    mem_limit_str = str(u.get('memory', '512MB')).upper()
    
    limit_in_mb = 0
    match = re.match(r"(\d+)", mem_limit_str)
    if match:
        val = float(match.group(1))
        if 'GB' in mem_limit_str: limit_in_mb = val * 1024
        elif 'KB' in mem_limit_str: limit_in_mb = val / 1024
        else: limit_in_mb = val
    else:
        limit_in_mb = u.get('disk', 1024)

    if current_usage_mb >= limit_in_mb:
        return jsonify({"status": "error", "msg": f"❌ Storage Full!"})

    file_key = f"{user}_{filename}"
    file_path = _safe_join(user_dir, filename)
    if not file_path:
        return jsonify({"status":"error", "msg":"Invalid path"}), 400

    if not os.path.exists(file_path):
        return jsonify({"status":"error", "msg":"File not found!"})

    # --- [RENDER FRIENDLY KILL LOGIC] ---
    if file_key in running_processes:
        try: 
            pid = running_processes[file_key]
            # Kill the whole process tree (children included)
            _kill_tree(pid)
            
            time.sleep(1) # Wait for port release
        except: pass
        finally:
            # Always remove from dict before starting new
            running_processes.pop(file_key, None)

    try:
        log_activity("server:run", f"Started: {filename}")
        # [24/7] detached spawn + নিজের log ফাইলে output → প্যানেল বন্ধ/রিস্টার্ট হলেও bot চলে
        _keep = str(request.args.get('keep', '')).lower() not in ('0', 'false', 'no')
        if filename.lower().endswith(('.bat', '.cmd', '.sh')):
            _keep = False  # build script sesh hole auto-restart loop hobe na
        pid, err = spawn_bot(user, user_dir, filename, auto=_keep, reset_fails=True)
        if not pid:
            return jsonify({"status": "error", "msg": f"Launch Error: {err}"})
        return jsonify({"status": "success",
                        "msg": f"{filename} Rᴜɴɴɪɴɢ (PID {pid}) ... 🔄",
                        "pid": pid, "autorestart": _keep})
    except Exception as e:
        return jsonify({"status":"error", "msg": f"Launch Error: {str(e)}"})




# --- গিটহাব ব্যাকআপ লজিক (এটি সবার উপরে থাকবে) ---
def auto_github_backup(username, filename, file_path):
    GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "").strip() # টোকেন ঠিক থাকলে কাজ করবে
    GITHUB_REPO = (os.environ.get("GITHUB_BACKUP_REPO", "").strip()
                   or os.environ.get("GITHUB_REPO", "").strip())
    if _DX_BACKUP_STATE.get('private') is not True:
        return  # private verify na hole public-e file jabe na

    # কনফিগ ছাড়া কোনো কলই না — নাহলে প্রতি ফাইলে 404 spam + API অপচয় (লগ ভরে যায়)
    if not (GITHUB_TOKEN and GITHUB_REPO):
        return

    github_path = f"backup/users/{username}/{filename}"
    url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{github_path}"
    
    try:
        if not os.path.exists(file_path): return

        # Low RAM guard: boro file puro base64 kore RAM-e neya jabe na
        # (25MB upload-e ~33MB+ string spike). 5MB-er beshi hole backup skip.
        if os.path.getsize(file_path) > 5 * 1024 * 1024:
            print(f"⏭️ Backup skip (file >5MB, RAM guard): {filename}")
            return

        with open(file_path, "rb") as f:
            content = base64.b64encode(f.read()).decode("utf-8")
        
        headers = {
            "Authorization": f"token {GITHUB_TOKEN}", 
            "Accept": "application/vnd.github.v3+json"
        }
        
        # SHA চেক করা (ফাইল আপডেট করার জন্য এটি মাস্ট)
        get_res = requests.get(url, headers=headers, timeout=10)
        data = {
            "message": f"Auto Backup: {filename} (User: {username})",
            "content": content
        }
        
        if get_res.status_code == 200:
            data["sha"] = get_res.json()["sha"]

        # গিটহাবে পুশ
        put_res = requests.put(url, json=data, headers=headers, timeout=10)
        if put_res.status_code in [200, 201]:
            print(f"✅ Backup Success: {filename}")
        else:
            print(f"❌ Backup Failed: {put_res.json()}")
            
    except Exception as e:
        print(f"⚠️ Backup Error: {e}")


def _safe_retry(fn, tries=4, delay=0.3):
    """Windows-এ ফাইল lock-এর কারণে PermissionError হলে রিট্রাই (Linux-এ কোনো প্রভাব নেই)"""
    for i in range(tries):
        try:
            return fn()
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(delay)


# --- ব্যাকগ্রাউন্ড টাস্ক ওয়ার্কার (একটা persistent thread + queue) ---
# রিকোয়েস্ট টাইমে নতুন থ্রেড বানানোর ঝামেলা এড়াতে সব ব্যাকগ্রাউন্ড কাজ এখানে queue হয়ে যায়
import queue as _queue

_task_queue = _queue.Queue()

def _task_worker():
    while True:
        item = _task_queue.get()
        if item is None:
            break
        fn, args = item
        try:
            fn(*args)
        except Exception as e:
            print(f"⚠️ Task worker error: {e}")

_task_thread = threading.Thread(target=_task_worker, daemon=True)
_task_thread.start()

def enqueue_task(fn, *args):
    """নতুন থ্রেড না বানিয়ে ব্যাকগ্রাউন্ড টাস্ক queue-তে পাঠায়"""
    try:
        _task_queue.put((fn, args))
    except Exception as e:
        print(f"⚠️ Queue error: {e}")

def queue_github_backup(username, filename, file_path):
    enqueue_task(auto_github_backup, username, filename, file_path)

@app.route('/stop/<path:filename>')
def stop_file(filename):
    if 'username' not in session: return jsonify({"status":"error"})
    
    user = session.get('username')
    file_key = f"{user}_{filename}"
    user_dir = get_user_path()

    # [ACTIVITY LOG] Stop track korbe
    log_activity("server:stop", f"Stopped process: {filename}")
    
    # লগ ফাইলের পাথ
    log_file_path = os.path.join(user_dir, f"{filename}.log")
    
    # ১. প্রসেস কিল করা (যদি রানিং থাকে)
    _close_bot_stdin(file_key)
    if file_key in running_processes:
        try:
            _kill_tree(running_processes[file_key])
            del running_processes[file_key]
            if file_key in file_start_times: del file_start_times[file_key]
        except:
            if file_key in running_processes: del running_processes[file_key]

    # [24/7] ইউজার নিজে থামিয়েছে → 'stopped' দাগ। supervisor ও পরের বুট — কেউ আর নিজে থেকে চালাবে না।
    # (আগে এন্ট্রি মুছে দেওয়া হতো, তাই প্যানেল রিস্টার্ট করলেই main.py আবার উঠে যেত)
    try:
        _mark_bot_stopped(user_dir, filename)
    except Exception:
        pass

    # ২. অটোমেটিক লগ ক্লিয়ার করা (ফাইল ডিলিট)
    try:
        if os.path.exists(log_file_path):
            os.remove(log_file_path) # স্টপ করলে লগ ফাইল মুছে যাবে
        
        # গ্লোবাল লগ ডিকশনারি ক্লিয়ার করা
        if file_key in console_logs:
            console_logs[file_key] = "" 
    except:
        pass

    return jsonify({"status":"success", "msg":"Bᴏᴛ Sᴛᴏᴩ Sᴜꜱꜰᴜʟʟʏ! 🧹"})

@app.route('/restart/<path:filename>')
def restart_file(filename):
    if 'username' not in session: 
        return jsonify({"status":"error", "msg":"Login first"})
    
    user = session['username']
    users = load_users()
    u = users.get(user, {})
    
    # --- [SMART FIX] Storage Limit Check --- (Keeping your logic exactly as is)
    user_dir = get_user_path()
    current_usage_mb = get_dir_size(user_dir)
    
    mem_limit_str = str(u.get('memory', '512MB')).upper()
    limit_in_mb = 0
    match = re.match(r"(\d+)", mem_limit_str)
    
    if match:
        val = float(match.group(1))
        if 'GB' in mem_limit_str: limit_in_mb = val * 1024
        elif 'KB' in mem_limit_str: limit_in_mb = val / 1024
        else: limit_in_mb = val 
    else:
        limit_in_mb = u.get('disk', 1024)

    if current_usage_mb >= limit_in_mb:
        return jsonify({
            "status": "error", 
            "msg": f"❌ Storage Full! ({current_usage_mb}MB / {mem_limit_str}). Delete files to restart!"
        })

    # --- [IMPROVED RESTART LOGIC] ---
    file_key = f"{user}_{filename}"
    
    # 1. Force Kill existing process if it exists
    if file_key in running_processes:
        pid = running_processes[file_key]
        # Kill the whole process tree (children included)
        _kill_tree(pid)
        
        # Cleanup tracking data - Using pop to avoid KeyError crashes
        running_processes.pop(file_key, None)
        if file_key in file_start_times:
            del file_start_times[file_key]

    # 2. Activity Log
    log_activity("server:restart", f"Restarting: {filename}")
    
    # 3. Pause - Increased to 1.5s for Render's slower port release
    time.sleep(1.5) 
    
    # 4. Directly call start_file logic
    return start_file(filename)







# গ্লোবাল ভেরিয়েবল (ফাংশনের বাইরে ফাইলের উপরে রাখুন)
last_net_stats = {"in": 0, "out": 0, "time": time.time()}


def get_dir_size(path):
    total = 0
    try:
        if not os.path.exists(path):
            return 0
        for dirpath, dirnames, filenames in os.walk(path):
            for f in filenames:
                fp = os.path.join(dirpath, f)
                # সিম্বলিক লিঙ্ক বাদ দিয়ে আসল ফাইলের সাইজ নেওয়া হচ্ছে
                if not os.path.islink(fp):
                    total += os.path.getsize(fp)
    except Exception as e:
        print(f"Size Error: {e}")
        return 0
    
    # বাইট থেকে মেগাবাইটে রূপান্তর (দশমিকের পর ২ ঘর পর্যন্ত)
    size_in_mb = total / (1024 * 1024)
    return round(size_in_mb, 2)


_dir_size_cache = {}


def get_dir_size_cached(path, ttl=30):
    """ড্যাশবোর্ড প্রতি সেকেন্ডে /stats পোল করে — প্রতি পোলে পুরো ফোল্ডার walk
    (lib_env/node_modules সহ হাজারো ফাইল) মানে প্যানেল স্লো। ৩০ সেকেন্ড ক্যাশ যথেষ্ট;
    কোটার কঠোর চেকগুলো (আপলোড/টার্মিনাল/স্পন) আগের মতোই সরাসরি get_dir_size() ব্যবহার করে।
    """
    now = time.time()
    hit = _dir_size_cache.get(path)
    if hit and (now - hit[0]) < ttl:
        return hit[1]
    val = get_dir_size(path)
    _dir_size_cache[path] = (now, val)
    return val

# --- ২. তোমার ফিক্সড করা স্ট্যাটাস রুট ---
import os  # Eta jeno thake


# ── Settings (per-user, lightweight JSON; no secrets) ──
_DX_SETTINGS_LOCK = threading.Lock()
_DX_SETTINGS_DEFAULTS = {
    'lowRam': True, 'statsInterval': 15000, 'filePollInterval': 15000,
    'processPollInterval': 20000, 'notifPollInterval': 60000,
    'vpcQuality': 50, 'vpcTabCap': 2, 'vpcBlockAds': True,
    'botAutoRestart': True, 'logLines': 200,
}
def _dx_settings_path(user_dir=None):
    return os.path.join(user_dir or get_user_path(), '.dx_settings.json')
def _dx_load_settings(user_dir=None):
    out = dict(_DX_SETTINGS_DEFAULTS)
    try:
        with open(_dx_settings_path(user_dir), encoding='utf-8') as f:
            data = json.load(f)
        if isinstance(data, dict):
            for k, v in data.items():
                if isinstance(k, str) and len(k) <= 64 and isinstance(v, (str, int, float, bool)) and not isinstance(v, str) or (isinstance(v, str) and len(v) <= 200):
                    out[k] = v
    except Exception:
        pass
    return out
def _dx_save_settings(data, user_dir=None):
    clean = {}
    if isinstance(data, dict):
        for k, v in list(data.items())[:160]:
            if not isinstance(k, str) or len(k) > 64:
                continue
            if isinstance(v, bool) or isinstance(v, (int, float)):
                clean[k] = v
            elif isinstance(v, str) and len(v) <= 200 and not any(x in k.lower() for x in ('password','token','secret','key')):
                clean[k] = v
    path = _dx_settings_path(user_dir)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with _DX_SETTINGS_LOCK:
        tmp = path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(clean, f, ensure_ascii=False, separators=(',', ':'))
        os.replace(tmp, path)
    return {**_DX_SETTINGS_DEFAULTS, **clean}

@app.route('/api/settings', methods=['GET', 'POST'])
def api_settings():
    if 'username' not in session:
        return jsonify({'status': 'error', 'msg': 'Login first'}), 401
    if request.method == 'POST':
        data = request.get_json(silent=True) or {}
        saved = _dx_save_settings(data.get('settings', data))
        try:
            VPC_STATE['quality'] = max(30, min(50, int(saved.get('vpcQuality', 50))))
            VPC_STATE['tab_cap'] = max(1, min(2, int(saved.get('vpcTabCap', 2))))
            VPC_STATE['block_ads'] = bool(saved.get('vpcBlockAds', True))
        except Exception:
            pass
        return jsonify({'status': 'success', 'settings': saved})
    return jsonify({'status': 'success', 'settings': _dx_load_settings()})

_VERSION_CACHE = {'at': 0, 'data': None}
def _tool_version(cmd):
    exe = shutil.which(cmd[0])
    if not exe:
        return 'not installed'
    try:
        r = subprocess.run([exe] + cmd[1:], capture_output=True, text=True, timeout=4, env=_clean_env())
        txt = (r.stdout or r.stderr or '').strip().splitlines()
        return txt[0][:120] if txt else 'installed'
    except Exception:
        return 'installed (version check failed)'

_WORKSPACE_DU_CACHE = {}
def _workspace_used_mb(user_dir):
    now = time.time(); hit = _WORKSPACE_DU_CACHE.get(user_dir)
    if hit and now - hit[0] < 60:
        return hit[1]
    deadline = now + 2.0; total = 0; stack = [user_dir]
    try:
        while stack:
            if time.time() > deadline:
                return hit[1] if hit else None
            cur = stack.pop()
            try:
                with os.scandir(cur) as entries:
                    for e in entries:
                        try:
                            if e.is_symlink():
                                continue
                            if e.is_dir(follow_symlinks=False):
                                stack.append(e.path)
                            elif e.is_file(follow_symlinks=False):
                                total += e.stat(follow_symlinks=False).st_size
                        except OSError:
                            continue
            except OSError:
                continue
    except Exception:
        return hit[1] if hit else None
    val = round(total / (1024 * 1024), 2)
    _WORKSPACE_DU_CACHE[user_dir] = (now, val)
    return val

@app.route('/api/system-info')
def api_system_info():
    if 'username' not in session:
        return jsonify({'status': 'error', 'msg': 'Login first'}), 401
    now = time.time()
    if not _VERSION_CACHE['data'] or now - _VERSION_CACHE['at'] > 300:
        _VERSION_CACHE['data'] = {
            'python': platform.python_version(),
            'node': _tool_version(['node', '--version']),
            'ffmpeg': _tool_version(['ffmpeg', '-version']),
            'yt_dlp': _tool_version(['yt-dlp', '--version']),
            'platform': platform.system() + ' ' + platform.release(),
            'shell': os.environ.get('SHELL') or ('PowerShell/CMD' if os.name == 'nt' else '/bin/sh'),
        }
        _VERSION_CACHE['at'] = now
    rs = _real_stats()
    return jsonify({'status': 'success', 'user': session.get('username'),
                    'versions': _VERSION_CACHE['data'], 'real': rs,
                    'workspace_used_mb': _workspace_used_mb(get_user_path())})

@app.route('/api/workspace-backup.zip')
def api_workspace_backup():
    if 'username' not in session:
        return jsonify({'status': 'error', 'msg': 'Login first'}), 401
    user_dir = get_user_path()
    _tmp = tempfile.NamedTemporaryFile(prefix='dx-backup-', suffix='.zip', delete=False)
    _tmp_path = _tmp.name; _tmp.close()
    total = 0; count = 0
    with zipfile.ZipFile(_tmp_path, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for root, dirs, files in os.walk(user_dir):
            dirs[:] = [d for d in dirs if d not in ('__pycache__', 'node_modules', '.venv', 'automation_preview')]
            for name in files:
                if name.endswith(('.log', '.pyc')) or name == '.dx_settings.json.tmp':
                    continue
                full = os.path.join(root, name)
                try:
                    size = os.path.getsize(full)
                except OSError:
                    continue
                if size > 50 * 1024 * 1024 or total + size > 200 * 1024 * 1024:
                    continue
                z.write(full, os.path.relpath(full, user_dir))
                total += size; count += 1
    @after_this_request
    def _cleanup(resp):
        try: os.remove(_tmp_path)
        except OSError: pass
        return resp
    resp = send_file(_tmp_path, mimetype='application/zip', as_attachment=True,
                     download_name='developerx-workspace-backup.zip')
    resp.headers['X-Backup-Files'] = str(count)
    try:
        with open(os.path.join(user_dir, '.dx_backup_meta.json'), 'w') as _f:
            json.dump({'last_backup': int(time.time()), 'files': count, 'bytes': total}, _f)
    except OSError: pass
    return resp

@app.route('/api/backup-status')
def api_backup_status():
    if 'username' not in session:
        return jsonify({'status': 'error', 'msg': 'Login first'}), 401
    meta = {}
    try:
        with open(os.path.join(get_user_path(), '.dx_backup_meta.json')) as _f: meta = json.load(_f)
    except Exception: pass
    return jsonify({'status': 'success', 'last_backup': meta.get('last_backup'),
        'files': meta.get('files'), 'bytes': meta.get('bytes'),
        'github_auto': bool(os.environ.get('GITHUB_TOKEN','').strip() and (os.environ.get('GITHUB_BACKUP_REPO','').strip() or os.environ.get('GITHUB_REPO','').strip())),
        'auto': dict(_DX_BACKUP_STATE),
        'firebase': bool(os.environ.get('FIREBASE_SERVICE_ACCOUNT_JSON','').strip() and os.environ.get('FIREBASE_STORAGE_BUCKET','').strip()),
        'auto_interval_min': 5,
        'note': 'Secret Render Environment-e bosao, chat-e dio na. Private backup repo: GITHUB_TOKEN+GITHUB_BACKUP_REPO'})

@app.route('/api/workspace-restore', methods=['POST'])
def api_workspace_restore():
    if 'username' not in session:
        return jsonify({'status': 'error', 'msg': 'Login first'}), 401
    f = request.files.get('file')
    if not f or not f.filename.lower().endswith('.zip'):
        return jsonify({'status': 'error', 'msg': 'Backup .zip file dao'}), 400
    user_dir = os.path.realpath(get_user_path()); os.makedirs(user_dir, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(prefix='dx-restore-', suffix='.zip', delete=False); tmp_path = tmp.name; tmp.close()
    try:
        f.save(tmp_path)
        if os.path.getsize(tmp_path) > 200 * 1024 * 1024:
            return jsonify({'status': 'error', 'msg': 'Zip 200MB-er beshi'}), 400
        count = 0; total = 0; skipped = 0
        with zipfile.ZipFile(tmp_path) as z:
            for info in z.infolist():
                name = info.filename.replace('\\', '/')
                base = os.path.basename(name)
                if info.is_dir() or name.startswith('/') or '..' in name.split('/') or base in ('.dx_security.json', '.dx_login_history.json', 'users.json'):
                    skipped += 1; continue
                dest = os.path.realpath(os.path.join(user_dir, name))
                if not dest.startswith(user_dir + os.sep):
                    skipped += 1; continue
                if info.file_size > 50 * 1024 * 1024 or total + info.file_size > 200 * 1024 * 1024:
                    skipped += 1; continue
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with z.open(info) as src, open(dest, 'wb') as out:
                    while True:
                        chunk = src.read(1024 * 256)
                        if not chunk: break
                        out.write(chunk)
                count += 1; total += info.file_size
        return jsonify({'status': 'success', 'restored': count, 'skipped': skipped, 'bytes': total,
                        'msg': f'{count} file restore hoyeche'})
    except zipfile.BadZipFile:
        return jsonify({'status': 'error', 'msg': 'Zip file thik nai'}), 400
    finally:
        try: os.remove(tmp_path)
        except OSError: pass

# --- Full auto backup/restore: private GitHub repo ---
# Env (Render Environment-e Isabella nije bosabe, chat-e na):
#   GITHUB_TOKEN + GITHUB_BACKUP_REPO=owner/private-repo
#   optional GITHUB_BACKUP_BRANCH=main, DX_BACKUP_INTERVAL_MIN=5
# Public repo hole backup/restore refuse — bot file/secret public hobe na.
import hashlib as _hashlib
from urllib.parse import quote as _urlquote
_DX_BACKUP_STATE = {'configured': False, 'repo': '', 'private': None,
    'last_backup': None, 'last_restore': None, 'restored_files': 0,
    'backed_up_files': 0, 'error': '', 'running': ''}
_DX_BACKUP_LOCK = threading.Lock()
_DX_BACKUP_SKIP_DIRS = {'__pycache__', 'node_modules', '.venv', 'automation_preview', '.git'}
_DX_BACKUP_SKIP_FILES = {'.dx_security.json', '.dx_login_history.json', '.dx_backup_meta.json',
    '.winclean_signal', 'users.json'}

def _dx_backup_cfg():
    token = os.environ.get('GITHUB_TOKEN', '').strip()
    repo = (os.environ.get('GITHUB_BACKUP_REPO', '').strip()
            or os.environ.get('GITHUB_REPO', '').strip()).strip('/')
    branch = os.environ.get('GITHUB_BACKUP_BRANCH', 'main').strip() or 'main'
    return token, repo, branch

def _dx_backup_headers(token, raw=False):
    return {'Authorization': f'token {token}',
            'Accept': 'application/vnd.github.raw+json' if raw else 'application/vnd.github.v3+json'}

def _dx_backup_verify(token, repo):
    """Repo private kina verify; public hole refuse."""
    r = requests.get(f'https://api.github.com/repos/{repo}',
                     headers=_dx_backup_headers(token), timeout=15)
    if r.status_code != 200:
        raise RuntimeError(f'GitHub repo access fail ({r.status_code}) — token/repo check koro')
    info = r.json()
    _DX_BACKUP_STATE['private'] = bool(info.get('private'))
    if not info.get('private'):
        raise RuntimeError('Backup repo PUBLIC — private repo lagbe, backup bondho rakha holo')
    return info.get('default_branch') or 'main'

def _dx_backup_tree(token, repo, branch):
    r = requests.get(f'https://api.github.com/repos/{repo}/git/trees/{_urlquote(branch, safe="")}?recursive=1',
                     headers=_dx_backup_headers(token), timeout=30)
    if r.status_code == 404:
        return {}  # empty repo / branch nai
    if r.status_code != 200:
        raise RuntimeError(f'GitHub tree fail ({r.status_code})')
    return {i['path']: i for i in r.json().get('tree', []) if i.get('type') == 'blob'}

def _dx_backup_local_files():
    """(remote_path, local_path) list — sob user, nested shoho."""
    out = []
    if os.path.exists(DB_FILE):
        out.append(('backup/users.json', DB_FILE))
    if os.path.isdir(USERS_ROOT):
        for root, dirs, files in os.walk(USERS_ROOT):
            dirs[:] = [d for d in dirs if d not in _DX_BACKUP_SKIP_DIRS]
            for name in files:
                if name in _DX_BACKUP_SKIP_FILES or name.endswith(('.log', '.pyc', '.tmp')):
                    continue
                full = os.path.join(root, name)
                try:
                    if os.path.getsize(full) > 5 * 1024 * 1024:
                        continue
                except OSError:
                    continue
                rel = os.path.relpath(full, USERS_ROOT).replace(os.sep, '/')
                out.append((f'backup/users/{rel}', full))
    return out

def _dx_git_blob_sha(path):
    with open(path, 'rb') as f:
        data = f.read()
    return _hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest(), data

def dx_github_backup_now(reason='manual'):
    token, repo, branch = _dx_backup_cfg()
    _DX_BACKUP_STATE.update(configured=bool(token and repo), repo=repo)
    if not (token and repo):
        _DX_BACKUP_STATE['error'] = 'GITHUB_TOKEN + GITHUB_BACKUP_REPO env set nai'
        return False
    if not _DX_BACKUP_LOCK.acquire(blocking=False):
        return False
    _DX_BACKUP_STATE['running'] = 'backup'
    try:
        default_branch = _dx_backup_verify(token, repo)
        if branch == 'main':
            branch = default_branch
        tree = _dx_backup_tree(token, repo, branch)
        local = _dx_backup_local_files()
        changed = 0
        for remote, full in local:
            sha, data = _dx_git_blob_sha(full)
            if tree.get(remote, {}).get('sha') == sha:
                continue
            payload = {'message': f'DeveloperX auto backup ({reason}): {remote}',
                       'content': base64.b64encode(data).decode(), 'branch': branch}
            if remote in tree:
                payload['sha'] = tree[remote]['sha']
            r = requests.put(f'https://api.github.com/repos/{repo}/contents/{_urlquote(remote, safe="/")}',
                             headers=_dx_backup_headers(token), json=payload, timeout=30)
            if r.status_code not in (200, 201):
                raise RuntimeError(f'Backup upload fail {remote} ({r.status_code})')
            changed += 1
        # Local-e muche fela file backup thekeo sorano (local faka hole na — restore-er age wipe rokhe)
        local_remotes = {r for r, _ in local}
        if len(local) > 1:
            for remote, info in tree.items():
                if remote.startswith('backup/') and remote not in local_remotes:
                    requests.delete(f'https://api.github.com/repos/{repo}/contents/{_urlquote(remote, safe="/")}',
                        headers=_dx_backup_headers(token),
                        json={'message': f'DeveloperX backup delete: {remote}',
                              'sha': info['sha'], 'branch': branch}, timeout=30)
        _DX_BACKUP_STATE.update(last_backup=int(time.time()), backed_up_files=len(local),
                                error='', running='')
        print(f'✅ [AUTO-BACKUP] {len(local)} file check, {changed} changed → private repo')
        return True
    except Exception as e:
        _DX_BACKUP_STATE.update(error=str(e)[:300], running='')
        print(f'⚠️ [AUTO-BACKUP] {e}')
        return False
    finally:
        _DX_BACKUP_LOCK.release()

def dx_github_restore_now(reason='startup'):
    token, repo, branch = _dx_backup_cfg()
    _DX_BACKUP_STATE.update(configured=bool(token and repo), repo=repo)
    if not (token and repo):
        _DX_BACKUP_STATE['error'] = 'GITHUB_TOKEN + GITHUB_BACKUP_REPO env set nai'
        return False
    if not _DX_BACKUP_LOCK.acquire(blocking=False):
        return False
    _DX_BACKUP_STATE['running'] = 'restore'
    try:
        default_branch = _dx_backup_verify(token, repo)
        if branch == 'main':
            branch = default_branch
        tree = _dx_backup_tree(token, repo, branch)
        count = 0
        users_root = os.path.realpath(USERS_ROOT)
        for remote in sorted(tree):
            if remote == 'backup/users.json':
                dest = DB_FILE
            elif remote.startswith('backup/users/'):
                rel = remote[len('backup/users/'):]
                if os.path.basename(rel) in _DX_BACKUP_SKIP_FILES or '..' in rel.split('/'):
                    continue
                dest = os.path.realpath(os.path.join(users_root, rel))
                if not dest.startswith(users_root + os.sep):
                    continue
            elif remote.startswith('users/') and '/' in remote[6:]:
                rel = remote[6:]  # legacy backup path
                if os.path.basename(rel) in _DX_BACKUP_SKIP_FILES or '..' in rel.split('/'):
                    continue
                dest = os.path.realpath(os.path.join(users_root, rel))
                if not dest.startswith(users_root + os.sep):
                    continue
            else:
                continue
            if tree[remote].get('size', 0) > 5 * 1024 * 1024:
                continue
            r = requests.get(f'https://api.github.com/repos/{repo}/contents/{_urlquote(remote, safe="/")}?ref={_urlquote(branch, safe="")}',
                             headers=_dx_backup_headers(token, raw=True), timeout=30)
            if r.status_code != 200:
                continue
            if remote == 'backup/users.json':
                try:
                    if not isinstance(json.loads(r.content.decode('utf-8')), dict):
                        continue
                except Exception:
                    continue
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, 'wb') as f:
                f.write(r.content)
            # Bot state: purono PID restart-er por valid na — pid/fails reset,
            # stopped/auto flag thakbe, supervisor auto bot abar chalabe.
            if os.path.basename(dest) == 'vps_bots.json':
                try:
                    st = json.load(open(dest, encoding='utf-8'))
                    if isinstance(st, dict):
                        for info in st.values():
                            if isinstance(info, dict):
                                info['pid'] = 0; info['fails'] = 0
                        with open(dest, 'w', encoding='utf-8') as f:
                            json.dump(st, f)
                except Exception:
                    pass
            count += 1
        _users_cache['ts'] = 0.0; _users_cache['data'] = None
        _DX_BACKUP_STATE.update(last_restore=int(time.time()), restored_files=count,
                                error='', running='')
        print(f'✅ [AUTO-RESTORE] {count} file private repo theke restore ({reason})')
        return True
    except Exception as e:
        _DX_BACKUP_STATE.update(error=str(e)[:300], running='')
        print(f'⚠️ [AUTO-RESTORE] {e}')
        return False
    finally:
        _DX_BACKUP_LOCK.release()

def _dx_backup_loop():
    token, repo, _ = _dx_backup_cfg()
    if not (token and repo):
        print('ℹ️ [AUTO-BACKUP] env set nai — loop bondho')
        return
    try:
        interval = max(1, min(60, int(os.environ.get('DX_BACKUP_INTERVAL_MIN', '5')))) * 60
    except Exception:
        interval = 300
    while True:
        time.sleep(interval)
        dx_github_backup_now(reason='periodic')

@app.route('/api/backup-now', methods=['POST'])
def api_backup_now():
    if 'username' not in session:
        return jsonify({'status': 'error', 'msg': 'Login first'}), 401
    threading.Thread(target=dx_github_backup_now, kwargs={'reason': 'manual'}, daemon=True).start()
    return jsonify({'status': 'success', 'msg': 'Backup start hoyeche'})

@app.route('/api/restore-now', methods=['POST'])
def api_restore_now():
    if 'username' not in session:
        return jsonify({'status': 'error', 'msg': 'Login first'}), 401
    def _run():
        if dx_github_restore_now(reason='manual'):
            try: restart_all_active_bots()
            except Exception: pass
    threading.Thread(target=_run, daemon=True).start()
    return jsonify({'status': 'success', 'msg': 'Restore start hoyeche'})

@app.route('/stats')
def stats():
    if 'username' not in session:
        return jsonify({"status": "error"}), 401

    # WinClean signal: idle VPC Chromium bondho + panel gc/malloc_trim (real RAM free)
    try:
        _sig = os.path.join(get_user_path(), '.winclean_signal')
        if os.path.exists(_sig):
            os.remove(_sig)
            try: _vpc_stop()
            except Exception: pass
            VPC_STATE['ready'] = False; VPC_STATE['tabs'] = 0
            import gc as _gc; _gc.collect()
            try:
                import ctypes as _ct; _ct.CDLL('libc.so.6').malloc_trim(0)
            except Exception: pass
    except Exception:
        pass

    users = load_users()
    user = session.get('username')
    u = users.get(user, {})
    user_dir = get_user_path()
    user_storage_usage = get_dir_size_cached(user_dir)   # MB, user folder-er asol size

    # --- REAL stats: cgroup container CPU/RAM, host, load, net rate, uptime ---
    rs = _real_stats()

    # --- Disk: filesystem-er asol used/total (shutil) + user folder quota alada ---
    disk_used = disk_total = disk_percent = None
    try:
        du = shutil.disk_usage(user_dir if os.path.isdir(user_dir) else BASE_DIR)
        disk_used, disk_total = du.used, du.total
        disk_percent = round(du.used / du.total * 100, 1) if du.total else None
    except Exception:
        pass

    kolkata_tz = panel_tz()
    current_time_str = datetime.now(kolkata_tz).strftime('%d-%m-%Y %H:%M:%S')
    expiry_date = u.get('expiry_date', 'N/A')

    # --- Bot uptime (file= param) ---
    filename = request.args.get('file', 'main.py')
    file_key = f"{user}_{filename}"
    uptime_str = "Offline"
    if file_key in running_processes:
        pid = running_processes[file_key]
        if _pid_alive(pid) and file_key in file_start_times:
            uptime_str = _fmt_dur(int(time.time() - file_start_times[file_key]))
        else:
            running_processes.pop(file_key, None)
            file_start_times.pop(file_key, None)

    cpu_pct, ram_pct = rs['cpu_percent'], rs['ram_percent']
    return jsonify({
        # purono UI field (compat) — ekhon real value, na thakle '—'
        "cpu": (f"{cpu_pct}%" if cpu_pct is not None else "—"),
        "ram": (f"{_fmt_bytes(rs['ram_used_bytes'])} / {_fmt_bytes(rs['ram_limit_bytes'])}"
                if rs['ram_used_bytes'] is not None else "—"),
        "ram_percent": ram_pct,
        "disk": f"{_fmt_bytes(disk_used)} / {_fmt_bytes(disk_total)}",
        "uptime": uptime_str,
        "net_in": _fmt_rate(rs['net_in_bps']),
        "net_out": _fmt_rate(rs['net_out_bps']),
        "current_time": current_time_str,
        "expiry_date": expiry_date,
        # --- real detail (notun UI) ---
        "real": {
            "cpu_percent": cpu_pct,
            "cpu_source": rs['cpu_source'],
            "cpu_limit_cores": rs['cpu_limit_cores'],
            "cpu_cores_used": rs['cpu_cores_used'],
            "host_cpu_percent": rs['host_cpu_percent'],
            "ram_used_bytes": rs['ram_used_bytes'],
            "ram_limit_bytes": rs['ram_limit_bytes'],
            "ram_percent": ram_pct,
            "ram_source": rs['ram_source'],
            "ram_anon_bytes": rs.get('ram_anon_bytes'),
            "ram_file_bytes": rs.get('ram_file_bytes'),
            "ram_kernel_bytes": rs.get('ram_kernel_bytes'),
            "ram_shmem_bytes": rs.get('ram_shmem_bytes'),
            "ram_reclaimable_bytes": rs.get('ram_reclaimable_bytes'),
            "ram_real_bytes": rs.get('ram_real_bytes'),
            "host_ram_used_bytes": rs['host_ram_used_bytes'],
            "host_ram_total_bytes": rs['host_ram_total_bytes'],
            "load": rs['load'],
            "disk_used_bytes": disk_used,
            "disk_total_bytes": disk_total,
            "disk_percent": disk_percent,
            "user_folder_mb": user_storage_usage,
            "user_quota_mb": u.get('disk', 1024),
            "net_in_bps": rs['net_in_bps'],
            "net_out_bps": rs['net_out_bps'],
            "net_in_total_bytes": rs['net_in_total_bytes'],
            "net_out_total_bytes": rs['net_out_total_bytes'],
            "panel_uptime_sec": rs['panel_uptime_sec'],
            "host_uptime_sec": rs['host_uptime_sec'],
        },
    })



@app.route('/setuser')
def set_user_url():
    # গিটহাব কনফিগারেশন
    GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
    GITHUB_REPO = os.environ.get("GITHUB_REPO", "").strip()

    u = request.args.get('u')
    p = request.args.get('p')
    disk = request.args.get('disk')
    memory_input = request.args.get('memory', '512MB') 
    days_input = request.args.get('days', '30d')

    if not u or not p:
        return jsonify({"status": "error", "msg": "Username (u) and Password (p) are required! 🤬"})

    # ADMIN_SECRET_KEY সেট থাকলে (প্রোডাকশনে) এই রুটে ?key= বাধ্যতামূলক।
    # সেট না থাকলে আগের মতোই খোলা — লোকাল provisioning ভাঙবে না।
    if ADMIN_SECRET_KEY and not _admin_ok():
        return jsonify({"status": "error", "msg": "Unauthorized! Add ?key=<ADMIN_SECRET_KEY> 🤬"}), 403

    # --- সময় সেটআপ (Kolkata Timezone) ---
    kolkata_tz = panel_tz()
    now = datetime.now(kolkata_tz)
    
    # --- ডাইনামিক এক্সপায়ারি লজিক ---
    match_days = re.match(r"(\d+)([a-zA-Z]+)", days_input)
    if match_days:
        value = int(match_days.group(1))
        unit = match_days.group(2).lower()
        if unit in ['d', 'day', 'days']: expiry_time = now + timedelta(days=value)
        elif unit in ['h', 'hour', 'hours']: expiry_time = now + timedelta(hours=value)
        elif unit in ['m', 'min', 'minute', 'minutes']: expiry_time = now + timedelta(minutes=value)
        elif unit in ['month', 'months']: expiry_time = now + timedelta(days=value * 30)
        elif unit in ['y', 'year', 'years']: expiry_time = now + timedelta(days=value * 365)
        else: expiry_time = now + timedelta(days=value)
    else:
        expiry_time = now + timedelta(days=30)

    expiry_str = expiry_time.strftime('%d-%m-%Y %H:%M:%S')

    # --- মেমরি ইউনিট সাপোর্ট ---
    final_memory = memory_input.upper()
    if not any(unit in final_memory for unit in ['KB', 'MB', 'GB']):
        final_memory += 'MB'

    disk_val = int(disk) if disk else 500
    
    # ১. গিটহাব থেকে বর্তমান সব ইউজার লোড করা (যাতে পুরনো কেউ ডিলিট না হয়)
    users = load_users()
    
    # ২. নতুন ইউজার ডাটা অ্যাড বা এডিট করা
    users[u] = {
        "p": (p if _is_hashed(p) else _hash_pw(p)), 
        "disk": disk_val, 
        "memory": final_memory,
        "status": "active",
        "created_at": now.strftime('%d-%m-%Y %H:%M:%S'),
        "expiry_date": expiry_str 
    }
    
    # ৩. গিটহাব এবং লোকালে সেভ করা
    save_users(users)

    # ডিরেক্টরি এবং ফাইল তৈরি (লোকাল সার্ভারে)
    user_path = os.path.join(USERS_ROOT, u)
    if not os.path.exists(user_path):
        os.makedirs(user_path)

    app_file_path = os.path.join(user_path, 'main.py')
    if not os.path.exists(app_file_path):
        with open(app_file_path, 'w', encoding='utf-8') as f:
            f.write(f"# Developer X V2.0\n# User: {u}\n# Expiry: {expiry_str}\n\nprint('Hello {u}!')")

    return jsonify({
        "status": "success", 
        "msg": f"User '{u}' created and synced to GitHub! 🚀",
        "details": {
            "username": u,
            "memory_limit": final_memory,
            "expiry": expiry_str,
            "timezone": "Kolkata (IST)"
        }
    })




# --- বাকি সব ফাংশন (অবিকল রাখা হয়েছে) ---
import time
import threading
import subprocess
import os
import shutil
from flask import request, jsonify, session

# --- রিয়েল টার্মিনাল: per-user cwd স্টেট + হেল্পার ---
def get_user_cwd(user):
    """ইউজারের বর্তমান ওয়ার্কিং ডিরেক্টরি (নিজের home-এর ভেতরে সীমাবদ্ধ)"""
    user_dir = get_user_path()
    cwd = user_cwd.get(user, user_dir)
    try:
        cwd = os.path.abspath(cwd)
        if not (cwd == user_dir or cwd.startswith(user_dir + os.sep)):
            cwd = user_dir
    except:
        cwd = user_dir
    if not os.path.isdir(cwd):
        cwd = user_dir
    user_cwd[user] = cwd
    return cwd

def get_term_cwd(user, term_id):
    """প্রতি terminal-এর নিজস্ব cwd (extra term-এর জন্য)"""
    k = term_key(user, term_id)
    if k == f"{user}_terminal":
        return get_user_cwd(user)
    user_dir = get_user_path()
    cwd = user_cwd.get(k, user_dir)
    try:
        cwd = os.path.abspath(cwd)
        if not (cwd == user_dir or cwd.startswith(user_dir + os.sep)):
            cwd = user_dir
    except:
        cwd = user_dir
    if not os.path.isdir(cwd):
        cwd = user_dir
    return cwd

def rel_cwd(cwd, user_dir):
    try:
        rel = os.path.relpath(cwd, user_dir)
        return "~" if rel == "." else ("~/" + rel.replace("\\", "/"))
    except:
        return "~"

@app.route('/command', methods=['POST'])
def terminal():
    if 'username' not in session: 
        return jsonify({"status":"error", "msg": "Unauthorized"}), 401
        
    user = session['username']
    users = load_users()
    u = users.get(user, {})
    
    # --- [SMART FIX] স্টোরেজ লিমিট চেক লজিক ---
    user_dir = get_user_path()
    current_usage_mb = get_dir_size_cached(user_dir, ttl=30)  # fast: no full tree walk per command
    
    mem_limit_str = str(u.get('memory', '512MB')).upper()
    limit_in_mb = 0
    match = re.match(r"(\d+)", mem_limit_str)
    if match:
        val = float(match.group(1))
        if 'GB' in mem_limit_str: limit_in_mb = val * 1024
        elif 'KB' in mem_limit_str: limit_in_mb = val / 1024
        else: limit_in_mb = val 
    else:
        limit_in_mb = u.get('disk', 1024)

    if current_usage_mb >= limit_in_mb:
        return jsonify({
            "status": "error", 
            "msg": f"❌ Storage Full! ({current_usage_mb}MB / {mem_limit_str}). Please delete files first. "
        })
    # ------------------------------------------

    data = request.json
    cmd = (data.get('cmd') or '').strip()
    term_id = data.get('term') or 'main'
    mode = (data.get('mode') or 'cmd').strip().lower()
    log_key = term_key(user, term_id)
    target_lib_dir = os.path.join(user_dir, 'lib_env') 
    term_modes[log_key] = 'ps' if mode == 'ps' else 'cmd'
    if log_key not in console_logs:
        console_logs[log_key] = ''

    PY = sys.executable or ('python' if os.name == 'nt' else 'python3')

    # Ctrl+C cancel — চলমান process kill করো (real terminal feel)
    if data.get('cancel'):
        proc = term_procs.get(log_key)
        if proc and proc.poll() is None:
            try:
                if os.name != 'nt':
                    os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                else:
                    proc.kill()
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            console_logs[log_key] = console_logs.get(log_key, '') + '<span style="color:#ff4444;">[Process terminated by user]</span>\n'
        else:
            console_logs[log_key] = console_logs.get(log_key, '') + '<span style="color:#ff4444;">^C</span>\n'
        term_procs.pop(log_key, None)
        return jsonify({"status":"success", "cwd": rel_cwd(get_term_cwd(user, term_id), user_dir)})

    if not cmd: 
        return jsonify({"status":"error", "msg":"Empty command"}), 400
        
    cwd = get_term_cwd(user, term_id)
    cwd_disp = rel_cwd(cwd, user_dir)

    # PowerShell-like aliases (lightweight translation, no pwsh process) +
    # simulated sudo/root: allowlisted coding commands run as normal user.
    _ps_alias = {
        'get-childitem': 'ls', 'gci': 'ls', 'get-content': 'cat', 'gc': 'cat',
        'remove-item': 'rm', 'ri': 'rm', 'copy-item': 'cp', 'cpi': 'cp',
        'move-item': 'mv', 'mi': 'mv', 'rename-item': 'mv', 'set-location': 'cd',
        'sl': 'cd', 'get-location': 'pwd', 'gl': 'pwd', 'clear-host': 'clear',
        'write-host': 'echo', 'write-output': 'echo', 'get-command': 'which',
        'gcm': 'which', 'get-process': 'ps', 'gps': 'ps', 'stop-process': 'kill',
        'new-item': 'touch',
    }
    _sudo_allow = {'ls','cat','echo','mkdir','touch','cp','mv','rm','pwd','whoami','id','df','du','ps','kill','python','python3','pip','pip3','node','npm','npx','git','which','dir','type','del','copy','move','ren','get-childitem','get-content','remove-item','copy-item','move-item'}
    _sudo_note = ''
    _m_sudo = re.match(r'^(?:sudo|root)\s+(.+)$', cmd, re.I)
    if _m_sudo:
        _inner = _m_sudo.group(1).strip()
        _inner_base = (_split_cmd(_inner)[0] if _split_cmd(_inner) else '').lower()
        if _inner_base not in _sudo_allow:
            console_logs[log_key] += '<span style="color:#fbbf24;">sudo/root simulated: real root nai Render container-e. Allowlist coding command cholbe (ls/cat/mkdir/cp/mv/rm/python/pip/node/npm/git/ps/kill); system/apt/chmod/chown cholbe na.</span>\n'
            return jsonify({"status": "success", "cwd": cwd_disp})
        cmd = _inner
        _sudo_note = '<span style="color:#38bdf8;">[sudo simulated — real root na, normal user hisebe cholche]</span>\n'
        console_logs[log_key] += _sudo_note
    _first = cmd.split(None, 1)[0].lower() if cmd.split() else ''
    if _first in _ps_alias:
        _rest = cmd[len(cmd.split(None,1)[0]):].strip()
        if _first == 'new-item' and re.search(r'-ItemType\s+Directory', _rest, re.I):
            _rest = re.sub(r'-ItemType\s+Directory', '', _rest, flags=re.I).strip()
            _rest = re.sub(r'-(?:Path|Name)\s+', '', _rest, flags=re.I).strip()
            cmd = 'mkdir ' + _rest
        else:
            _rest = re.sub(r'-(?:Path|LiteralPath)\s+', '', _rest, flags=re.I)
            _rest = re.sub(r'-Recurse\b', '-r', _rest, flags=re.I)
            _rest = re.sub(r'-Force\b', '-f', _rest, flags=re.I)
            cmd = _ps_alias[_first] + ((' ' + _rest) if _rest else '')
    elif re.match(r'^[A-Za-z]+-[A-Za-z]+(?:\s|$)', cmd):
        console_logs[log_key] += '<span style="color:#fbbf24;">PowerShell alias bujhlam na: Get-ChildItem, Get-Content, Remove-Item, Copy-Item, Move-Item, New-Item, Set-Location, Get-Location, Clear-Host, Write-Host, Get-Process, Stop-Process cholbe.</span>\n'
        return jsonify({"status": "success", "cwd": cwd_disp})

    # Linux server terminal: support normal shell syntax (&&, ;, |, redirects).
    # A leading cd updates this terminal tab's persistent cwd.
    if os.name != 'nt' and (any(op in cmd for op in ('&&', '||', ';', '|', '>', '<'))
                            or re.match(r'^(?:[A-Za-z_][A-Za-z0-9_]*=(?:\'[^\']*\'|\"[^\"]*\"|\S+)\s+)+\S', cmd)
                            or cmd.startswith('export ')):
        shell_cmd = cmd
        cd_match = re.match(r'^cd\s+([^;&|]+?)\s*(?:&&|;)\s*(.+)$', cmd)
        if cd_match:
            target = cd_match.group(1).strip().strip('\"').strip("'")
            new_cwd = os.path.abspath(target) if os.path.isabs(target) else os.path.abspath(os.path.join(cwd, target))
            if (new_cwd == user_dir or new_cwd.startswith(user_dir + os.sep)) and os.path.isdir(new_cwd):
                user_cwd[log_key] = new_cwd
                if log_key == f"{user}_terminal":
                    user_cwd[user] = new_cwd
                cwd = new_cwd
                cwd_disp = rel_cwd(cwd, user_dir)
                shell_cmd = cd_match.group(2).strip()
        def _run_shell():
            # run_process is defined below; resolved at call time in this scope.
            run_process(['/bin/bash', '-lc', shell_cmd], stdin_text=data.get('stdin'))
        # Defer until run_process definition by storing command for router below.
        data['_shell_cmd'] = shell_cmd + "; __devx_ec=$?; printf '\\n__DEVX_CWD__:%s\\n' \"$PWD\"; exit $__devx_ec"

    # প্রম্পট echo এখন ক্লায়েন্ট-সাইড (real terminal-এর মতো) — এখানে prompt লেখা বাদ

    # --- কোটেড আর্গুমেন্ট সাপোর্টসহ পার্সিং ---
    try:
        parts = _split_cmd(cmd)
    except ValueError:
        parts = cmd.split(' ')
    base = parts[0] if parts else ''
    if data.get('_shell_cmd'):
        base = '__shell__'  # compound shell must not be intercepted by cd/echo/mkdir builtins
    # Windows-style aliases on Linux (and vice versa) for PC-like feel
    _aliases = {'dir': 'ls', 'type': 'cat', 'del': 'rm', 'copy': 'cp', 'move': 'mv', 'ren': 'mv', 'where': 'which'}
    if base in _aliases:
        base = _aliases[base]
        parts = [base] + parts[1:]
        cmd = ' '.join(parts)

    # ================= BUILT-IN COMMANDS =================
    if base == 'cd':
        target = ' '.join(parts[1:]) if len(parts) > 1 else '~'
        if target in ('~', '~/'):
            target = user_dir
        elif target.startswith('~/'):
            target = os.path.join(user_dir, target[2:])
        elif target == '-':
            target = user_dir
        new_cwd = os.path.abspath(target) if os.path.isabs(target) else os.path.abspath(os.path.join(cwd, target))
        if not (new_cwd == user_dir or new_cwd.startswith(user_dir + os.sep)):
            console_logs[log_key] += '<span style="color:#f1f5f9;">⚠️ Cannot go outside your home directory</span>\n'
        elif os.path.isdir(new_cwd):
            user_cwd[log_key] = new_cwd
            if log_key == f"{user}_terminal":
                user_cwd[user] = new_cwd
            return jsonify({"status":"success", "cwd": rel_cwd(new_cwd, user_dir)})
        else:
            console_logs[log_key] += f'<span style="color:#f87171;">cd: no such directory: {target}</span>\n'
        return jsonify({"status":"success", "cwd": cwd_disp})

    if base == 'pwd':
        console_logs[log_key] += cwd + '\n'
        return jsonify({"status":"success", "cwd": cwd_disp})

    if base == 'ls':
        show_all = any(f in ('-a', '-la', '-al') for f in parts[1:])
        target = parts[-1] if len(parts) > 1 and not parts[-1].startswith('-') else cwd
        target_abs = os.path.abspath(target if os.path.isabs(target) else os.path.join(cwd, target))
        if os.path.isdir(target_abs):
            entries = sorted(os.listdir(target_abs))
            if not show_all:
                entries = [e for e in entries if not e.startswith('.')]
            if entries:
                lines = []
                for e in entries:
                    ep = os.path.join(target_abs, e)
                    lines.append(e + ('/' if os.path.isdir(ep) else ''))
                console_logs[log_key] += '  '.join(lines) + '\n'
            else:
                console_logs[log_key] += '(empty)\n'
        else:
            console_logs[log_key] += f'ls: cannot access \'{target}\': No such file or directory\n'
        return jsonify({"status":"success", "cwd": cwd_disp})

    if base == 'cat':
        if len(parts) < 2:
            console_logs[log_key] += 'usage: cat <file>\n'
        else:
            fp = os.path.abspath(os.path.join(cwd, parts[1]))
            if os.path.isfile(fp):
                try:
                    with open(fp, 'r', encoding='utf-8', errors='replace') as f:
                        content = f.read(100000)
                    console_logs[log_key] += content
                    if len(content) >= 100000:
                        console_logs[log_key] += '\n... (file truncated)\n'
                except Exception as e:
                    console_logs[log_key] += f'cat: {e}\n'
            else:
                console_logs[log_key] += f'cat: {parts[1]}: No such file\n'
        return jsonify({"status":"success", "cwd": cwd_disp})

    if base == 'echo':
        console_logs[log_key] += ' '.join(parts[1:]) + '\n'
        return jsonify({"status":"success", "cwd": cwd_disp})

    if base == 'mkdir':
        if len(parts) < 2:
            console_logs[log_key] += 'usage: mkdir <dir>\n'
        else:
            os.makedirs(os.path.join(cwd, ' '.join(parts[1:])), exist_ok=True)
        return jsonify({"status":"success", "cwd": cwd_disp})

    if base == 'touch':
        if len(parts) < 2:
            console_logs[log_key] += 'usage: touch <file>\n'
        else:
            open(os.path.join(cwd, ' '.join(parts[1:])), 'a').close()
        return jsonify({"status":"success", "cwd": cwd_disp})

    if base == 'rm':
        recursive = any(f in ('-r', '-rf', '-fr') for f in parts[1:])
        targets = [p for p in parts[1:] if not p.startswith('-')]
        if not targets:
            console_logs[log_key] += 'usage: rm [-r] <file|dir> ...\n'
        else:
            for t in targets:
                tp = os.path.abspath(os.path.join(cwd, t))
                if tp == user_dir or not tp.startswith(user_dir + os.sep):
                    console_logs[log_key] += f'rm: refusing to delete \'{t}\' (outside home)\n'
                    continue
                try:
                    if os.path.isdir(tp):
                        if recursive:
                            shutil.rmtree(tp)
                            console_logs[log_key] += f'removed directory: {t}\n'
                        else:
                            console_logs[log_key] += f'rm: {t}: is a directory (use rm -r)\n'
                    elif os.path.exists(tp):
                        os.remove(tp)
                    else:
                        console_logs[log_key] += f'rm: {t}: No such file\n'
                except Exception as e:
                    console_logs[log_key] += f'rm: {t}: {e}\n'
        return jsonify({"status":"success", "cwd": cwd_disp})

    if base in ('cp', 'mv'):
        if len(parts) < 3:
            console_logs[log_key] += f'usage: {base} <src> <dst>\n'
        else:
            src = os.path.abspath(os.path.join(cwd, parts[-2]))
            dst = os.path.abspath(os.path.join(cwd, parts[-1]))
            try:
                if base == 'cp':
                    if os.path.isfile(src): shutil.copy2(src, dst)
                    elif os.path.isdir(src): shutil.copytree(src, dst)
                    else: raise FileNotFoundError(src)
                else:
                    shutil.move(src, dst)
                console_logs[log_key] += f'{base}: done\n'
            except Exception as e:
                console_logs[log_key] += f'{base}: {e}\n'
        return jsonify({"status":"success", "cwd": cwd_disp})

    if base == 'whoami':
        console_logs[log_key] += user + '\n'
        return jsonify({"status":"success", "cwd": cwd_disp})

    if base == 'date':
        console_logs[log_key] += datetime.now().strftime('%a %b %d %H:%M:%S %Y') + '\n'
        return jsonify({"status":"success", "cwd": cwd_disp})

    if base == 'help':
        console_logs[log_key] += (
            'Built-in: cd · pwd · ls/dir · cat/type · echo · mkdir · touch · rm/del · cp/copy · mv/move · whoami · date · clear/cls · help\n'
            '  PowerShell alias: Get-ChildItem · Get-Content · Remove-Item · Copy-Item · Move-Item · New-Item · Set-Location · Get-Location · Clear-Host · Write-Host · Get-Process\n'
            '  sudo <coding command> → simulated (real root nai)\n'
            '  pip install <pkg>      → install into your lib_env\n'
            '  pip uninstall <pkg>    → remove package\n'
            '  python3 <file> [args]  → run a python script\n'
            '  anything else          → runs as a system command in your home dir\n'
            '  ↑ / ↓ history · Ctrl+L clear · Ctrl+C cancel\n'
        )
        return jsonify({"status":"success", "cwd": cwd_disp})

    if base == 'ver':
        console_logs[log_key] += 'Developer X VPS Terminal (Linux)\n' if os.name != 'nt' else 'Developer X VPS Terminal (Windows)\n'
        return jsonify({"status":"success", "cwd": cwd_disp})

    if base in ('clear', 'cls'):
        console_logs[log_key] = ''
        return jsonify({"status":"success", "cwd": cwd_disp})

    # ── VENV activation / deactivation (real PC feel) ──
    if base in ('activate', 'deactivate') or (('Scripts' in cmd or '/bin/' in cmd) and 'activate' in cmd) or cmd.startswith('source '):
        venv_state = term_env.setdefault(log_key, {})
        if base == 'deactivate' or cmd.strip() == 'deactivate':
            if venv_state.get('venv'):
                venv_state['venv'] = ''
                console_logs[log_key] += '<span style="color:#50fa7b;">Deactivated virtual environment.</span>\n'
            else:
                console_logs[log_key] += '<span style="color:#f87171;">No virtual environment active.</span>\n'
            return jsonify({"status":"success", "cwd": cwd_disp})

        venv_path = None
        for tok in parts:
            t = tok.replace('\\', '/')
            if t.endswith('activate') or t.endswith('activate.bat') or 'Scripts' in t or '/bin/' in t:
                cand = os.path.abspath(os.path.join(cwd, tok))
                p = os.path.dirname(cand)
                if os.path.basename(p) in ('Scripts', 'bin'):
                    p = os.path.dirname(p)
                if os.path.isdir(p) and os.path.exists(os.path.join(p, 'Scripts', 'activate.bat') if os.name == 'nt' else os.path.join(p, 'bin', 'activate')):
                    venv_path = p
                    break
        if venv_path is None:
            for vname in ('venv', '.venv', 'env'):
                cand = os.path.join(cwd, vname)
                if os.path.exists(os.path.join(cand, 'Scripts', 'activate.bat')) or os.path.exists(os.path.join(cand, 'bin', 'activate')):
                    venv_path = cand
                    break
        if venv_path:
            venv_state['venv'] = venv_path
            console_logs[log_key] += f'<span style="color:#50fa7b;">({os.path.basename(venv_path)}) activated — python & pip এখন এই venv ব্যবহার করবে</span>\n'
        else:
            console_logs[log_key] += '<span style="color:#f87171;">activate: এখানে কোনো virtual environment নেই (আগে "python -m venv venv" চালাও)</span>\n'
        return jsonify({"status":"success", "cwd": cwd_disp})

    # ── Python version management ──
    if base == 'pythons':
        found = [sys.executable]
        search_dirs = []
        la = os.environ.get('LOCALAPPDATA', '')
        pf = os.environ.get('ProgramFiles', '')
        pfx86 = os.environ.get('ProgramFiles(x86)', '')
        for d in (la, pf, pfx86):
            base_d = os.path.join(d, 'Programs', 'Python') if d else ''
            if base_d and os.path.isdir(base_d):
                for name in os.listdir(base_d):
                    cand = os.path.join(base_d, name, 'python.exe')
                    if os.path.isfile(cand) and cand not in found:
                        found.append(cand)
        console_logs[log_key] += '<span style="color:#38bdf8;">Available Python versions:</span>\n'
        for i, p in enumerate(found, 1):
            console_logs[log_key] += f'  {i}. {p}\n'
        console_logs[log_key] += '<span style="color:#e2e8f0;">নতুন version install করতে: install-python 3.11 (বা 3.10 / 3.12 / 3.13)</span>\n'
        return jsonify({"status":"success", "cwd": cwd_disp})

    if base == 'install-python':
        ver = parts[1] if len(parts) > 1 else '3.12'
        ver_id = ver.replace('.', '')
        console_logs[log_key] += f'<span style="color:#50fa7b;">🔄 Python {ver} install হচ্ছে (winget) — এতে ২-৩ মিনিট লাগতে পারে...</span>\n'

        def install_flow():
            try:
                run_process(['winget', 'install', f'Python.Python.{ver}', '--silent', '--accept-package-agreements', '--accept-source-agreements', '--disable-interactivity'])
                cand = os.path.join(os.environ.get('LOCALAPPDATA', ''), 'Programs', 'Python', f'Python{ver_id}', 'python.exe')
                if os.path.isfile(cand):
                    console_logs[log_key] += f'\n<span style="color:#50fa7b;">✅ Python {ver} installed: {cand}</span>\n<span style="color:#e2e8f0;">venv বানাচ্ছি...</span>\n'
                    venv_dir = os.path.join(user_dir, 'venv')
                    run_process([cand, '-m', 'venv', venv_dir])
                    console_logs[log_key] += f'\n<span style="color:#50fa7b;">✅ venv প্রস্তুত! এখন চালাও: venv\\Scripts\\activate</span>\n'
                else:
                    console_logs[log_key] += '\n<span style="color:#f87171;">⚠️ Install হয়েছে কিন্তু path পাওয়া যায়নি — "pythons" টাইপ করে দেখো।</span>\n'
            except Exception as e:
                console_logs[log_key] += f'\n<span style="color:#f87171;">⚠️ Error: {e}</span>\n'
        threading.Thread(target=install_flow, daemon=True).start()
        return jsonify({"status":"success", "msg":f"Installing Python {ver}...", "cwd": cwd_disp})

    # ================= EXTERNAL COMMANDS (async) =================
    def run_process(full_cmd, is_uninstall=False, pkg_name=None, is_install=False, stdin_text=None):
        try:
            env = _clean_env()
            if os.name != 'nt':
                # cPanel/shared host-এ PATH ঠিক রাখো (Passenger-এর env-এ PATH কম থাকতে পারে)
                env["PATH"] = env.get("PATH", "") + os.pathsep + "/usr/local/bin:/usr/bin:/bin"
            if term_env.get(log_key, {}).get('venv'):
                env["PYTHONPATH"] = env.get('PYTHONPATH', '')  # venv active — lib_env বাদ (real PC behavior)
            else:
                env["PYTHONPATH"] = target_lib_dir + os.pathsep + env.get('PYTHONPATH', '')
            env["PYTHONUNBUFFERED"] = "1" 
            env["PYTHONIOENCODING"] = "utf-8"
            env["PYTHONUTF8"] = "1"
            nm = user_node_modules(user_dir)
            if nm:
                env["NODE_PATH"] = nm
            _augment_path(env)   # python / node / npm সবসময় PATH-এ (real VPS feel)

            popen_kwargs = {}
            if os.name == 'nt':
                # CREATE_NO_WINDOW: terminal children get their own hidden console, so a
                # Ctrl+C inside a user command can never reach the panel process
                popen_kwargs['creationflags'] = (subprocess.CREATE_NEW_PROCESS_GROUP
                                                 | getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000))
            else:
                popen_kwargs['start_new_session'] = True

            if is_uninstall and pkg_name:
                # আনইনস্টল লজিক (অবিকল রাখা হয়েছে)
                console_logs[log_key] += f'<span style="color: #ff4444;">[{time.strftime("%H:%M:%S")}] 🧹 Manually removing {pkg_name}...</span>\n'
                deleted_items = []
                if os.path.exists(target_lib_dir):
                    clean_name = pkg_name.replace('-', '_').lower()
                    for item in os.listdir(target_lib_dir):
                        item_lower = item.lower()
                        if item_lower.startswith(clean_name) or item_lower.startswith(pkg_name.lower()):
                            item_path = os.path.join(target_lib_dir, item)
                            try:
                                if os.path.isdir(item_path): shutil.rmtree(item_path)
                                else: os.remove(item_path)
                                deleted_items.append(item)
                                console_logs[log_key] += f'<span style="color: #00d4ff;">🗑️ Removed: {item}</span>\n'
                            except Exception:
                                console_logs[log_key] += f'<span style="color: #ffcc00;">⚠️ Error deleting {item}</span>\n'
                if deleted_items:
                    console_logs[log_key] += f'<span style="color: #50fa7b;">✅ Successfully uninstalled {pkg_name}.</span>\n'
                console_logs[log_key] += f'\n<span style="color: #ff4444;">[{time.strftime("%H:%M:%S")}] » Pʀᴏᴄᴇꜱꜱ Exɪᴛᴇᴅ (Cᴏᴅᴇ: 0)</span>\n'
                return

            try:
                proc = subprocess.Popen(
                    full_cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    stdin=subprocess.PIPE if stdin_text is not None else None,
                    text=True,
                    cwd=cwd,
                    env=env,
                    bufsize=1,
                    universal_newlines=True,
                    **popen_kwargs
                )
            except (FileNotFoundError, OSError):
                # Windows: cmd বিল্ট-ইন কমান্ড (dir, ver, type...) বা .cmd ফাইল (npm) সরাসরি Popen-এ চলে না
                # UTF-8 codepage সেট করে cmd-এ চালাও যাতে ইউনিকোড আউটপুট ঠিক দেখা যায়
                if os.name == 'nt':
                    full_cmd = ['cmd', '/c', 'chcp', '65001>nul', '&&'] + list(full_cmd)
                    proc = subprocess.Popen(
                        full_cmd,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        stdin=subprocess.PIPE if stdin_text is not None else None,
                        text=True,
                        cwd=cwd,
                        env=env,
                        bufsize=1,
                        universal_newlines=True,
                        **popen_kwargs
                    )
                else:
                    raise

            # stdin ইনপুট দাও (যেমন script prompt-এ উত্তর)
            if stdin_text is not None:
                try:
                    proc.stdin.write(stdin_text)
                    proc.stdin.close()
                except Exception:
                    pass
            
            term_procs[log_key] = proc
            try:
                for line in proc.stdout:
                    if line.startswith('__DEVX_CWD__:'):
                        _new_cwd = line.split(':', 1)[1].strip()
                        if _new_cwd == user_dir or _new_cwd.startswith(user_dir + os.sep):
                            user_cwd[log_key] = _new_cwd
                            if log_key == f"{user}_terminal":
                                user_cwd[user] = _new_cwd
                        continue
                    # আউটপুট মেমোরি-ক্যাপড রাখো — দীর্ঘ প্রিন্টে সাইট ধীর না হওয়ার জন্য
                    cur = console_logs.get(log_key, '')
                    if len(cur) > 250000:
                        console_logs[log_key] = cur[-200000:]
                    console_logs[log_key] += line
                proc.wait()
            finally:
                term_procs.pop(log_key, None)

            if is_install and proc.returncode == 0:
                if pkg_name and '--dry-run' in str(pkg_name):
                    console_logs[log_key] += '<span style="color: #00ff88; font-weight: bold;">✅ Dry-run OK — kichu install hoyni.</span>\n'
                else:
                    console_logs[log_key] += f'<span style="color: #00ff88; font-weight: bold;">✅ Successfully installed {pkg_name}.</span>\n'

            console_logs[log_key] += f'\n<span style="color: #ff4444;">[{time.strftime("%H:%M:%S")}] » Pʀᴏᴄᴇꜱꜱ Exɪᴛᴇᴅ (Cᴏᴅᴇ: {proc.returncode})</span>\n'
            
        except Exception as e:
            console_logs[log_key] = console_logs.get(log_key, '') + f'\n<span style="color: #ff3333; font-family: monospace;">[SYSTEM ERROR]: {str(e)}</span>\n'

    # ---- [REAL VPS] `runtimes` — python / node / npm ভার্সন ও ইনস্টল-করা লাইব্রেরি ----
    if cmd.strip().lower() in ('runtimes', 'runtime'):
        nv = node_version()
        mv = npm_version()
        libs = 0
        try:
            libs = len([d for d in os.listdir(target_lib_dir)
                        if not d.endswith(('.dist-info', '.egg-info')) and d != '__pycache__'])
        except Exception:
            pass
        nmods = 0
        try:
            nm_dir = user_node_modules(user_dir)
            if nm_dir:
                nmods = len([d for d in os.listdir(nm_dir) if not d.startswith('.')])
        except Exception:
            pass
        txt = (f'\n=== RUNTIMES ===\n'
               f'Python : {sys.version.split()[0]}   ({PY})\n'
               f'Node   : {nv or "❌ নেই"}' + (f'   ({node_cmd()})' if nv else '') + '\n'
               f'npm    : {mv or "❌ নেই"}' + (f'   ({npm_cmd()})' if mv else '') + '\n'
               f'pip libs (lib_env) : {libs}\n'
               f'node_modules      : {nmods}\n')
        console_logs[log_key] = console_logs.get(log_key, '') + txt
        return jsonify({"status": "success", "msg": "Runtimes 🧩", "cwd": cwd_disp})

    def _start_term_thread(fn, args=(), **_kw):
        term_busy_counts[log_key] = term_busy_counts.get(log_key, 0) + 1
        def _wrap():
            lock = term_locks.setdefault(log_key, threading.Lock())
            with lock:
                try:
                    fn(*args)
                finally:
                    pass
            try:
                pass
            finally:
                term_busy_counts[log_key] = max(0, term_busy_counts.get(log_key, 1) - 1)
        threading.Thread(target=_wrap, daemon=True).start()

    # Logic Router
    if data.get('_shell_cmd'):
        _start_term_thread(run_process, args=(['/bin/bash', '-lc', data['_shell_cmd']], False, None, False, data.get('stdin')), daemon=True)
        return jsonify({"status":"success", "msg":"Executing... 🛠️", "cwd": cwd_disp})
    elif cmd.startswith(('pip install ', 'pkg install ')):
        pkg = cmd.split('install ', 1)[1].strip()
        py_exe = venv_python(log_key, PY)
        if py_exe == PY and not os.path.exists(target_lib_dir): os.makedirs(target_lib_dir)
        target_cmd = [py_exe, '-m', 'pip', 'install'] + _split_cmd(pkg) + ['--no-cache-dir', '--no-user'] + ([] if py_exe != PY else ['--target', target_lib_dir])
        _start_term_thread(run_process, args=(target_cmd, False, pkg, True), daemon=True)
        return jsonify({"status":"success", "msg":f"Installing {pkg} 🚀", "cwd": cwd_disp})

    elif cmd.startswith(('npm install ', 'npm i ', 'npm add ', 'npm install')):
        # npm install → ইউজারের নিজের node_modules-এ ইনস্টল হবে
        parts_npm = _split_cmd(cmd)
        if len(parts_npm) >= 3 and parts_npm[1] in ('install', 'i', 'add'):
            pkg = ' '.join(parts_npm[2:]).strip()
            target_cmd = npm_argv('install', '--no-audit', '--no-fund', '--prefix', user_dir)
            if pkg:
                target_cmd.extend(_split_cmd(pkg))
            _start_term_thread(run_process, args=(target_cmd, False, pkg or 'package.json deps', True), daemon=True)
            return jsonify({"status":"success", "msg":f"npm installing {pkg or 'packages'} 🚀", "cwd": cwd_disp})
        elif cmd.strip() == 'npm install':
            target_cmd = npm_argv('install', '--no-audit', '--no-fund', '--prefix', user_dir)
            _start_term_thread(run_process, args=(target_cmd, False, 'package.json deps', True), daemon=True)
            return jsonify({"status":"success", "msg":"npm installing packages 🚀", "cwd": cwd_disp})

    elif cmd.startswith('npm uninstall '):
        pkg = cmd.split('uninstall ', 1)[1].strip()
        target_cmd = npm_argv('uninstall', '--prefix', user_dir) + _split_cmd(pkg)
        _start_term_thread(run_process, args=(target_cmd, False, pkg, True), daemon=True)
        return jsonify({"status":"success", "msg":f"npm uninstalling {pkg} 🧹", "cwd": cwd_disp})

    elif cmd.startswith('pip uninstall '):
        pkg = cmd.split('uninstall ', 1)[1].strip()
        py_exe = venv_python(log_key, PY)
        if py_exe != PY:
            # venv active — venv-এর pip দিয়ে আনইনস্টল
            _start_term_thread(run_process, args=([py_exe, '-m', 'pip', 'uninstall', '-y', pkg], False, pkg, False), daemon=True)
        else:
            _start_term_thread(run_process, args=(None, True, pkg), daemon=True)
        return jsonify({"status":"success", "msg":f"Uninstalling {pkg}... 🧹", "cwd": cwd_disp})

    elif cmd in ('python', 'python3', 'py') and not data.get('stdin'):
        # খালি python চালালে (REPL) স্পষ্ট বার্তা — বট/স্ক্রিপ্ট .py ফাইল হিসেবে চালাও
        console_logs[log_key] += '<span style="color:#50fa7b;">💡 Tip: এখানে ইন্টার‌্যাক্টিভ REPL নেই — একটা .py ফাইল বানিয়ে চালাও:\n  python myfile.py\n\npip প্যাকেজ: pip install requests\n</span>\n'
        return jsonify({"status": "success", "cwd": cwd_disp})

    elif cmd.startswith(('python3 ', 'python ')):
        parts2 = _split_cmd(cmd)
        py_exe = venv_python(log_key, PY)
        if len(parts2) > 1 and parts2[1].startswith('-'):
            # ফ্ল্যাগ সহ পাইথন কমান্ড (যেমন: python --version / python -c "...") — -u unbuffered, আউটপুট সাথে সাথে দেখায়
            target_cmd = [py_exe, '-u'] + parts2[1:]
            target_file = parts2[1]
        else:
            target_file = parts2[1] if len(parts2) > 1 else ""
            target_cmd = [py_exe, '-u', target_file] + parts2[2:]
        _start_term_thread(run_process, args=(target_cmd, False, None, False, data.get('stdin')), daemon=True)
        return jsonify({"status":"success", "msg":f"Running {target_file} ⚡", "cwd": cwd_disp})

    elif cmd.startswith(('pip ', 'pip3 ')):
        # সাধারণ pip কমান্ড (pip list, pip show, pip freeze, pip --version...) — PY -m pip দিয়ে চালাও
        py_exe = venv_python(log_key, PY)
        if py_exe == PY and not os.path.exists(target_lib_dir): os.makedirs(target_lib_dir)
        pip_args = _split_cmd(cmd)[1:]
        target_cmd = [py_exe, '-m', 'pip'] + pip_args
        _start_term_thread(run_process, args=(target_cmd,), daemon=True)
        return jsonify({"status":"success", "msg":"Executing pip... 🛠️", "cwd": cwd_disp})

    elif cmd.startswith(('powershell ', 'pwsh ')) or cmd.startswith('$'):
        # PowerShell কমান্ড (Get-Process, Set-Location, Remove-Item...) — UTF-8 আউটপুট ফিক্স সহ
        if cmd.startswith('powershell '): ps_cmd = cmd[11:].strip()
        elif cmd.startswith('pwsh '): ps_cmd = cmd[5:].strip()
        else: ps_cmd = cmd
        if os.name != 'nt':
            console_logs[log_key] += '<span style="color:#38bdf8;">PowerShell-like mode: real pwsh na (RAM bachate), alias command cholbe — Get-ChildItem / Get-Content / Remove-Item / Set-Location / Write-Host.</span>\n'
            return jsonify({"status":"success", "msg":"PowerShell-like alias mode", "cwd": cwd_disp})
        target_cmd = ['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command',
                      '[Console]::OutputEncoding=[Text.Encoding]::UTF8; ' + ps_cmd]
        _start_term_thread(run_process, args=(target_cmd,), daemon=True)
        return jsonify({"status":"success", "msg":"PowerShell... 🛠️", "cwd": cwd_disp})

    elif mode == 'ps':
        if os.name != 'nt':
            target_cmd = ['/bin/bash', '-lc', cmd + "; __devx_ec=$?; printf '\\n__DEVX_CWD__:%s\\n' \"$PWD\"; exit $__devx_ec"]
        else:
            target_cmd = ['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command',
                          '[Console]::OutputEncoding=[Text.Encoding]::UTF8; ' + cmd]
        _start_term_thread(run_process, args=(target_cmd, False, None, False, data.get('stdin')), daemon=True)
        return jsonify({"status":"success", "msg":"Executing... 🛠️", "cwd": cwd_disp})

    elif base == 'input':
        # input <text> <command...> — command-কে stdin দিয়ে চালাও (script prompt-এর উত্তর দেওয়ার জন্য)
        # একাধিক উত্তর: ';' দিয়ে আলাদা করো, যেমন: input 1;n python devin_create.py
        rest = parts[1:]
        if len(rest) < 2:
            console_logs[log_key] += 'usage: input <stdin-text> <command...>\n  উদাহরণ: input 1;n python devin_create.py  (n = browser window ছাড়া headless)\n'
        else:
            stdin_text = '\n'.join(rest[0].split(';')) + '\n'
            sub_cmd = ' '.join(rest[1:])
            sub_parts = _split_cmd(sub_cmd)
            if sub_parts and sub_parts[0] in ('python', 'python3'):
                py_exe = venv_python(log_key, PY)
                target_cmd = [py_exe, '-u'] + sub_parts[1:]
                _start_term_thread(run_process, args=(target_cmd, False, None, False, stdin_text), daemon=True)
            else:
                _start_term_thread(run_process, args=(sub_parts, False, None, False, stdin_text), daemon=True)
            console_logs[log_key] += f'<span style="color:#50fa7b;">Input: {rest[0]} → {sub_cmd}</span>\n'
        return jsonify({"status":"success", "cwd": cwd_disp})

    else:
        _start_term_thread(run_process, args=(parts, False, None, False, data.get('stdin')), daemon=True)
        return jsonify({"status":"success", "msg":"Executing... 🛠️", "cwd": cwd_disp})







@app.route('/create_file', methods=['POST'])
def create_file():
    if 'username' not in session: 
        return jsonify({"status": "error", "msg": "Login first"}), 401

    user = session.get('username')
    users = load_users()
    u = users.get(user, {})
    
    # --- [SMART FIX] স্টোরেজ লিমিট চেক লজিক ---
    user_dir = get_user_path()
    current_usage_mb = get_dir_size(user_dir) # বর্তমান সাইজ (MB)
    
    # মেমরি ইউনিট অনুযায়ী লিমিট বের করা
    mem_limit_str = str(u.get('memory', '512MB')).upper()
    limit_in_mb = 0
    match = re.match(r"(\d+)", mem_limit_str)
    
    if match:
        val = float(match.group(1))
        if 'GB' in mem_limit_str: limit_in_mb = val * 1024
        elif 'KB' in mem_limit_str: limit_in_mb = val / 1024
        else: limit_in_mb = val 
    else:
        limit_in_mb = u.get('disk', 1024)

    # চেক করা হচ্ছে স্টোরেজ ফুল কি না
    if current_usage_mb >= limit_in_mb:
        return jsonify({
            "status": "error", 
            "msg": f"❌ Storage Full! ({current_usage_mb}MB / {mem_limit_str}). Delete some files! "
        })
    # ------------------------------------------

    data = request.json
    filename = data.get('name')
    
    if not filename:
        return jsonify({"status": "error", "msg": "File name is required!"})

    log_activity("file:create", f"Created new file: {filename}")
    
    path = _safe_join(user_dir, data.get('path', ''), filename)
    if not path:
        return jsonify({"status": "error", "msg": "Invalid path"}), 400
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.lexists(path):
        return jsonify({"status": "error", "msg": f"'{filename}' already exists — overwrite kori ni"}), 409
    try:
        with open(path, 'x', encoding='utf-8') as f:
            f.write("")
        
        # --- [NEW] অটোমেটিক গিটহাব ব্যাকআপ অ্যাড করা হলো ---
        # যেহেতু নতুন ফাইল খালি (Empty), তাই গিটহাবেও একটি খালি ফাইল ব্যাকআপ হবে
        queue_github_backup(user, filename, path)
        # -----------------------------------------------

        return jsonify({"status": "success", "msg": f"'{filename}' ᴄʀᴇᴀᴛᴇᴅ! 📄"})
    except Exception as e:
        return jsonify({"status": "error", "msg": str(e)})




@app.route('/create_folder', methods=['POST'])
def create_folder():
    if 'username' not in session:
        return jsonify({"status": "error", "msg": "Login first"}), 401
    data = request.json or {}
    foldername = data.get('name')
    # [ACTIVITY LOG]
    log_activity("file:create_folder", f"Created folder: {foldername}")
    
    path = _safe_join(get_user_path(), data.get('path', ''), foldername)
    if not path:
        return jsonify({"status": "error", "msg": "Invalid path"}), 400
    if os.path.lexists(path) and not os.path.isdir(path):
        return jsonify({"status": "error", "msg": "Oi name-e file ache — overwrite kori ni"}), 409
    os.makedirs(path, exist_ok=True)
    return jsonify({"status":"success"})

@app.route('/edit/<path:name>', methods=['GET', 'POST'])
def web_edit_file(name):
    if 'username' not in session:
        return jsonify({"status": "error", "msg": "Login first"}), 401
    path = _safe_join(get_user_path(), name)
    if not path:
        return jsonify({"status": "error", "msg": "Invalid path"}), 400
    user = session['username']
    
    if request.method == 'POST':
        log_activity("file:edit", f"Updated file content: {name}")
        content = request.json.get('content')
        if content is None or len(content.encode('utf-8', 'replace')) > 256 * 1024:
            return jsonify({"status": "error", "msg": "File onek boro (256KB+) — editor-e save hobe na, Download use koro"}), 413
        try:
            with open(path, 'w', encoding='utf-8') as f: 
                f.write(content)
            
            # --- [NEW] এডিট করার সাথে সাথে অটো ব্যাকআপ ---
            queue_github_backup(user, name, path)
            
            msg = f'<b style="color: #2ecc71; font-size: 25px;">✅ {name.upper()} ᴜᴘᴅᴀᴛᴇ ᴅᴏɴᴇ</b>'
            return jsonify({"status": "success", "msg": msg})
            
        except Exception as e:
            msg = f'<b style="color: #e74c3c; font-size: 25px;">❌ ᴇʀʀᴏʀ: {str(e).upper()}</b>'
            return jsonify({"status": "error", "msg": msg})
    
    if not os.path.isfile(path):
        return jsonify({"status": "error", "msg": "File not found"}), 404
    if os.path.getsize(path) > 256 * 1024:  # Round19: textarea layout boro file-e freeze kore (1MB ~37s)
        return jsonify({"status": "error", "msg": "File onek boro (256KB+) — editor-e khola jabe na, Download/Preview use koro"}), 413
    with open(path, 'rb') as f:
        raw = f.read()
    if b'\x00' in raw[:8192]:
        return jsonify({"status": "error", "msg": "Binary file — editor-e khola jabe na, Preview/Download use koro"}), 415
    return jsonify({"content": raw.decode('utf-8', errors='replace')})



@app.route('/delete/<path:name>')
def delete_item(name):
    if 'username' not in session:
        return jsonify({"status": "error", "msg": "Login first"}), 401
    # [ACTIVITY LOG]
    log_activity("file:delete", f"Permanently deleted: {name}")
    
    user = session['username']
    path = _safe_join(get_user_path(), name)
    if not path or path == os.path.abspath(get_user_path()):
        return jsonify({"status": "error", "msg": "Invalid path"}), 400
    
    # --- [NEW] গিটহাব থেকে ডিলিট করার লজিক ---
    def delete_from_github(username, filename):
        GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
        GITHUB_REPO = os.environ.get("GITHUB_REPO", "").strip()
        github_path = f"users/{username}/{filename}"
        url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{github_path}"
        headers = {"Authorization": f"token {GITHUB_TOKEN}", "Accept": "application/vnd.github.v3+json"}

        try:
            # গিটহাব থেকে ফাইলের SHA সংগ্রহ করা
            res = requests.get(url, headers=headers)
            if res.status_code == 200:
                sha = res.json()['sha']
                # ফাইল ডিলিট করার রিকোয়েস্ট
                del_data = {
                    "message": f"Auto Delete: {filename} (User: {username})",
                    "sha": sha
                }
                requests.delete(url, json=del_data, headers=headers)
        except Exception as e:
            print(f"GitHub Delete Error: {e}")

    # যদি এটি ফাইল হয় তবেই গিটহাব থেকে ডিলিট করার থ্রেড চলবে
    if os.path.isfile(path):
        enqueue_task(delete_from_github, user, name)
        _safe_retry(lambda: os.remove(path))
    elif os.path.isdir(path):
        shutil.rmtree(path)
        # ফোল্ডার ডিলিট করার ক্ষেত্রে গিটহাব এপিআই একটু জটিল, 
        # তাই শুধু ফাইলের জন্য এই ব্যাকআপ ডিলিট সিস্টেমটি পারফেক্ট কাজ করবে।

    return jsonify({"status":"success"})


@app.route('/rename', methods=['POST'])
def rename_item():
    if 'username' not in session:
        return jsonify({"status": "error", "msg": "Login first"}), 401
    data = request.json or {}
    old_name = data.get('old')
    new_name = data.get('new')
    user = session['username']
    
    log_activity("file:rename", f"Renamed {old_name} to {new_name}")
    
    user_dir = get_user_path()
    old = _safe_join(user_dir, old_name)
    # UI sends a bare new name for files inside folders: keep same folder.
    new_rel = new_name if ('/' in str(new_name) or '\\' in str(new_name)) else os.path.join(os.path.dirname(str(old_name)), str(new_name))
    new = _safe_join(user_dir, new_rel)
    if not old or not new:
        return jsonify({"status": "error", "msg": "Invalid path"}), 400
    new_name = os.path.relpath(new, user_dir).replace('\\', '/')

    if os.path.lexists(new):
        return jsonify({"status": "error", "msg": f"'{new_name}' already exists!"})

    try:
        _safe_retry(lambda: os.rename(old, new))
    except Exception as e:
        return jsonify({"status": "error", "msg": str(e)})

    # --- [NEW] নতুন নামে গিটহাবে ব্যাকআপ পাঠানো ---
    if os.path.isfile(new):
        queue_github_backup(user, new_name, new)

    return jsonify({"status":"success"})


import base64
import requests

GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "").strip() # আপনার টোকেন
GITHUB_REPO = os.environ.get("GITHUB_REPO", "").strip()

def sync_from_github():
    """Legacy fallback — sudhu verified private backup repo theke"""
    if _DX_BACKUP_STATE.get('private') is not True:
        print("ℹ️ Legacy sync skip — private backup repo verify hoyni")
        return
    print("🔄 Syncing files from GitHub...")
    url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/users"
    headers = {"Authorization": f"token {GITHUB_TOKEN}"}
    
    res = requests.get(url, headers=headers)
    if res.status_code == 200:
        user_folders = res.json()
        for folder in user_folders:
            if folder['type'] == 'dir':
                u_name = folder['name']
                u_path = os.path.join(USERS_ROOT, u_name)
                if not os.path.exists(u_path): os.makedirs(u_path)
                
                # ওই ইউজারের সব ফাইল নামিয়ে আনা
                files_url = folder['url']
                f_res = requests.get(files_url, headers=headers)
                if f_res.status_code == 200:
                    for f_data in f_res.json():
                        f_name = f_data['name']
                        f_download_url = f_data['download_url']
                        # ফাইলটি লোকালি সেভ করা
                        content = requests.get(f_download_url).content
                        with open(os.path.join(u_path, f_name), 'wb') as f:
                            f.write(content)
        print("✅ Sync Complete!")

@app.route('/logs/<path:filename>')
def get_logs(filename):
    if 'username' not in session: return jsonify({"logs": ""})
    
    user = session.get('username')
    user_dir = os.path.join(USERS_ROOT, user)
    
    # টার্মিনাল লগের জন্য
    if filename == "terminal":
        term_id = request.args.get('term') or 'main'
        log_key = term_key(user, term_id)
        tcwd = get_term_cwd(user, term_id)
        raw_logs = console_logs.get(log_key, "")
        # Incremental: client sends offset, only new output is sent (super fast).
        try: _off = int(request.args.get('offset') or 0)
        except Exception: _off = 0
        if _off < 0 or _off > len(raw_logs): _off = 0
        _delta = raw_logs[_off:]
        if len(_delta) > 60000: _delta = _delta[-60000:]
        return jsonify({
            "logs": _delta,
            "offset": len(raw_logs),
            "cwd": rel_cwd(tcwd, user_dir),
            "win_cwd": rel_cwd(tcwd, user_dir),
            "mode": term_modes.get(log_key, "cmd"),
            "busy": term_busy_counts.get(log_key, 0) > 0 or log_key in term_procs,
            "venv": os.path.basename(term_env.get(log_key, {}).get('venv', '')) or None
        })
    
    # [FIX] সঠিক লগ ফাইল পাথ চেক
    log_file_path = _safe_join(user_dir, f"{filename}.log")
    if not log_file_path:
        return jsonify({"logs": ""}), 400
    
    if os.path.exists(log_file_path):
        try:
            with open(log_file_path, "r", encoding="utf-8") as f:
                content = f.read()
                # শেষ ২০ হাজার ক্যারেক্টার দেখানো হচ্ছে যাতে ওয়েবসাইট ফাস্ট থাকে
                return jsonify({"logs": content[-max(2000, min(120000, int(request.args.get('chars') or _dx_load_settings(user_dir).get('logLines', 500)) * 120)):]})
        except:
            return jsonify({"logs": "Eʀʀᴏʀ 404!"})
    
    return jsonify({"logs": "Yᴏᴜʀ Mᴀ𝙸ɴ.ᴩʏ 𝙸ꜱ Nᴏᴛ Rᴜɴɴ𝙸ɴɢ।"})


def _dx_live_placeholder(msg='Browser ekhono start hoyni'):
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="640" viewBox="0 0 1024 640">'
           '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
           '<stop offset="0" stop-color="#0f172a"/><stop offset="1" stop-color="#164e63"/></linearGradient></defs>'
           '<rect width="1024" height="640" fill="url(#g)"/>'
           '<circle cx="512" cy="250" r="58" fill="none" stroke="#22d3ee" stroke-width="10"/>'
           '<path d="M512 192v116M454 250h116" stroke="#22d3ee" stroke-width="10" stroke-linecap="round"/>'
           '<text x="512" y="370" text-anchor="middle" font-family="Arial,sans-serif" font-size="34" font-weight="700" fill="#e2e8f0">Live Browser</text>'
           f'<text x="512" y="420" text-anchor="middle" font-family="Arial,sans-serif" font-size="22" fill="#94a3b8">{msg}</text>'
           '<text x="512" y="462" text-anchor="middle" font-family="Arial,sans-serif" font-size="18" fill="#67e8f9">Browser / automation start korle screenshot ekhane asbe</text></svg>')
    resp = app.response_class(svg, mimetype='image/svg+xml')
    resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    resp.headers['X-DX-Live-State'] = 'empty'
    return resp

def _dx_valid_image(path):
    try:
        if not path or os.path.getsize(path) < 128:
            return None
        with open(path, 'rb') as f:
            head = f.read(12)
        if head.startswith(b'\x89PNG\r\n\x1a\n'):
            return 'image/png'
        if head.startswith(b'\xff\xd8\xff'):
            return 'image/jpeg'
        if head.startswith((b'GIF87a', b'GIF89a')):
            return 'image/gif'
        if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
            return 'image/webp'
    except Exception:
        pass
    return None

def _dx_send_live_image(path):
    mime = _dx_valid_image(path)
    if not mime:
        return None
    resp = send_file(path, mimetype=mime)
    resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    resp.headers['Pragma'] = 'no-cache'
    resp.headers['X-DX-Live-State'] = 'ready'
    return resp

@app.route('/live')
def live_view():
    """Newest valid live screenshot; na thakle broken image-er bodle placeholder."""
    if 'username' not in session:
        return _dx_live_placeholder('Login lagbe'), 401
    user_dir = get_user_path()
    candidates = []
    shots_dir = os.path.join(user_dir, 'live_shots')
    try:
        candidates += [os.path.join(shots_dir, f) for f in os.listdir(shots_dir)
                       if f.lower().endswith(('.png', '.jpg', '.jpeg', '.webp'))]
    except Exception:
        pass
    candidates.sort(key=lambda p: os.path.getmtime(p) if os.path.exists(p) else 0, reverse=True)
    candidates.append(VPC_STATE.get('shot_path', ''))
    candidates += [os.path.join(user_dir, 'automation_preview', n)
                   for n in ('latest.png', 'latest.jpg', 'latest.jpeg')]
    for path in candidates:
        resp = _dx_send_live_image(path)
        if resp:
            return resp
    return _dx_live_placeholder()


# ═══════════════════════════════════════════════════════════════════════
# VPC — ANONYMOUS BROWSER ENGINE (Playwright, browser-in-browser)
#  * every identity = fresh context (zero trace): random UA / timezone / locale /
#    screen spoof / cpu cores / memory / canvas + WebGL + audio fingerprint noise
#  * WebRTC real-IP leak blocked at launch
#  * optional proxy pool (proxies.txt) -> random proxy per identity
#  * auto identity rotation every N seconds (idle-safe, never interrupts typing)
#  * fast actions: no long fixed sleeps
# Playwright sync API is not thread-safe -> dedicated worker thread + command queue
# ═══════════════════════════════════════════════════════════════════════
import queue as _vpcq
import random as _rnd
import time as _tm
import json as _json
import io
from urllib.parse import urlparse, unquote

VPC_CMD_Q = _vpcq.Queue()
VPC_RESP_Q = _vpcq.Queue()
VPC_STOP = '__VPC_STOP__'
APP_DIR = os.path.dirname(os.path.abspath(__file__))
PROXY_FILE = os.path.join(APP_DIR, 'proxies.txt')
VPC_WORK = {'fp_seq': 0, 'last_act': 0.0, 'last_viewer': 0.0, 'last_ip': 0.0, 'last_shot_dir': '', 'running': False}

def _vpc_stop():
    # Duplicate WinClean/idle signals must not leave a stale STOP that kills
    # the next browser worker.
    if VPC_WORK.get('running'):
        VPC_WORK['running'] = False
        VPC_CMD_Q.put(VPC_STOP)
    VPC_STATE.update({'ready': False, 'shot_path': '', 'tabs': 0, 'tab_info': []})
VPC_STATE = {
    'ready': False, 'shot_path': '', 'err': '',
    'tabs': 0, 'active': 0, 'tab_info': [],
    'vw': 1024, 'vh': 640, 'quality': 50, 'tab_cap': 2,
    'fp_id': 0, 'ua': '', 'ua_short': '', 'tz': '', 'locale': '',
    'ip': None, 'ip_ok': False, 'proxy': None, 'proxy_count': 0,
    'rotate_every': 30, 'rotate_on': False,
    'seq': 0,
}

# ---------- identity pools ----------
UA_POOL = [
    ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36', 'Chrome 120 · Win10', 'Win32'),
    ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36', 'Chrome 124 · Win10', 'Win32'),
    ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36', 'Chrome 126 · Win10', 'Win32'),
    ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36', 'Chrome 128 · Win11', 'Win32'),
    ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36', 'Chrome 131 · Win11', 'Win32'),
    ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/133.0.0.0 Safari/537.36', 'Chrome 133 · Win11', 'Win32'),
    ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36', 'Chrome 134 · Win11', 'Win32'),
    ('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36', 'Chrome 128 · macOS', 'MacIntel'),
    ('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36', 'Chrome 131 · macOS', 'MacIntel'),
    ('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/133.0.0.0 Safari/537.36', 'Chrome 133 · macOS', 'MacIntel'),
    ('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36', 'Chrome 126 · Linux', 'Linux x86_64'),
    ('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36', 'Chrome 131 · Linux', 'Linux x86_64'),
]
TZ_POOL = ['Asia/Dhaka', 'Asia/Kolkata', 'Asia/Dubai', 'Asia/Karachi', 'Asia/Singapore', 'Asia/Tokyo',
           'Asia/Riyadh', 'Europe/London', 'Europe/Berlin', 'Europe/Paris', 'America/New_York',
           'America/Chicago', 'America/Los_Angeles', 'America/Sao_Paulo', 'Australia/Sydney']
LOCALE_POOL = [
    ('en-US', ['en-US', 'en']), ('en-GB', ['en-GB', 'en']),
    ('bn-BD', ['bn-BD', 'bn', 'en-US']), ('hi-IN', ['hi-IN', 'hi', 'en-US']),
    ('ar-AE', ['ar-AE', 'ar', 'en-US']), ('de-DE', ['de-DE', 'de', 'en-US']),
    ('fr-FR', ['fr-FR', 'fr', 'en-US']), ('es-ES', ['es-ES', 'es', 'en-US']),
    ('tr-TR', ['tr-TR', 'tr', 'en-US']), ('ru-RU', ['ru-RU', 'ru', 'en-US']),
    ('pt-BR', ['pt-BR', 'pt', 'en-US']), ('id-ID', ['id-ID', 'id', 'en-US']),
]
SCREEN_POOL = [(1366, 768), (1440, 900), (1536, 864), (1600, 900), (1920, 1080)]
CORE_POOL = [2, 2, 4, 4, 8, 8, 8, 16]
MEM_POOL = [4, 4, 8, 8]
GPU_POOL = [
    ('Google Inc. (Intel)', 'ANGLE (Intel, Intel(R) UHD Graphics 620 Direct3D11 vs_5_0 ps_5_0, D3D11)'),
    ('Google Inc. (NVIDIA)', 'ANGLE (NVIDIA, NVIDIA GeForce GTX 1660 Direct3D11 vs_5_0 ps_5_0, D3D11)'),
    ('Google Inc. (AMD)', 'ANGLE (AMD, AMD Radeon RX 580 Direct3D11 vs_5_0 ps_5_0, D3D11)'),
    ('Google Inc. (Apple)', 'ANGLE (Apple, Apple M1 Direct3D11 vs_5_0 ps_5_0, D3D11)'),
    ('Google Inc. (Intel)', 'ANGLE (Intel, Intel(R) Iris(R) Xe Graphics Direct3D11 vs_5_0 ps_5_0, D3D11)'),
]


def _pick(seq):
    return seq[_rnd.randrange(len(seq))]


def load_proxies():
    try:
        raw = io.open(PROXY_FILE, 'r', encoding='utf-8').read().splitlines()
    except Exception:
        return []
    out = []
    for ln in raw:
        ln = ln.strip()
        if not ln or ln.startswith('#'):
            continue
        if '://' in ln:
            out.append(ln)
            continue
        parts = ln.split(':')
        if len(parts) == 2:
            out.append('http://%s:%s' % (parts[0], parts[1]))
        elif len(parts) == 4:
            out.append('http://%s:%s@%s:%s' % (parts[2], parts[3], parts[0], parts[1]))
    return out


def mask_proxy(p):
    if not p:
        return None
    try:
        p = p.split('://', 1)[-1]
        if '@' in p:
            p = p.split('@', 1)[-1]
        return p
    except Exception:
        return p


def new_identity():
    ua, short, platform = _pick(UA_POOL)
    locale, langs = _pick(LOCALE_POOL)
    sw, sh = _pick(SCREEN_POOL)
    vendor, renderer = _pick(GPU_POOL)
    return {'ua': ua, 'short': short, 'platform': platform, 'tz': _pick(TZ_POOL),
            'locale': locale, 'langs': langs, 'sw': sw, 'sh': sh,
            'cores': _pick(CORE_POOL), 'mem': _pick(MEM_POOL),
            'vendor': vendor, 'renderer': renderer, 'noise': _rnd.randint(11, 245)}


def fp_script(i):
    langs = _json.dumps(i['langs'])
    vendor = _json.dumps(i['vendor'])
    renderer = _json.dumps(i['renderer'])
    platform = _json.dumps(i['platform'])
    return ('''
(() => {
  const sw = %(sw)d, sh = %(sh)d, cores = %(cores)d, mem = %(mem)d;
  const vendor = %(vendor)s, renderer = %(renderer)s;
  const platform = %(platform)s, langs = %(langs)s, noise = %(noise)d;
  const ok = (o, k, v) => { try { Object.defineProperty(o, k, { get: () => v, configurable: true }); } catch (e) {} };
  ok(navigator, 'hardwareConcurrency', cores);
  ok(navigator, 'deviceMemory', mem);
  ok(navigator, 'platform', platform);
  ok(navigator, 'languages', langs);
  ok(navigator, 'maxTouchPoints', 0);
  ok(navigator, 'webdriver', undefined);
  ok(Screen.prototype, 'width', sw);
  ok(Screen.prototype, 'height', sh);
  ok(Screen.prototype, 'availWidth', sw);
  ok(Screen.prototype, 'availHeight', sh);
  ok(Screen.prototype, 'colorDepth', 24);
  try {
    const g1 = WebGLRenderingContext.prototype.getParameter;
    WebGLRenderingContext.prototype.getParameter = function (p) {
      if (p === 37445) return vendor;
      if (p === 37446) return renderer;
      return g1.call(this, p);
    };
    if (window.WebGL2RenderingContext) {
      const g2 = WebGL2RenderingContext.prototype.getParameter;
      WebGL2RenderingContext.prototype.getParameter = function (p) {
        if (p === 37445) return vendor;
        if (p === 37446) return renderer;
        return g2.call(this, p);
      };
    }
  } catch (e) {}
  try {
    const og = CanvasRenderingContext2D.prototype.getImageData;
    CanvasRenderingContext2D.prototype.getImageData = function () {
      const img = og.apply(this, arguments);
      const d = img.data;
      for (let j = 0; j < d.length; j += 499) { let v = d[j] + noise; d[j] = v > 255 ? v - 256 : v; }
      return img;
    };
  } catch (e) {}
  try {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (AC) {
      const oc = AC.prototype.createOscillator;
      AC.prototype.createOscillator = function () {
        const o = oc.apply(this, arguments);
        try { o.detune.value = (Math.random() * 0.6 - 0.3); } catch (e) {}
        return o;
      };
    }
  } catch (e) {}
})();
''' % {'sw': i['sw'], 'sh': i['sh'], 'cores': i['cores'], 'mem': i['mem'],
        'vendor': vendor, 'renderer': renderer, 'platform': platform,
        'langs': langs, 'noise': i['noise']})


def vpc_worker():
    VPC_WORK['running'] = True
    lib_env = os.path.join(APP_DIR, 'users', 'admin', 'lib_env')
    if lib_env not in sys.path:
        sys.path.insert(0, lib_env)
    VPC_STATE.update({'ready': False, 'err': '', 'shot_path': ''})
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:
        VPC_STATE['err'] = 'Playwright installed nei: pip install playwright && playwright install chromium (%s)' % e
        VPC_WORK['running'] = False
        return
    try:
        pw = sync_playwright().start()
    except Exception as e:
        VPC_STATE['err'] = 'Playwright start failed: %s' % e
        VPC_WORK['running'] = False
        return
    # Prefer Playwright's bundled Chromium (known-good flags/version). Only use
    # a system Chrome when CHROME_PATH is explicitly configured, or on Windows
    # where the original panel expected the installed Chrome.
    chrome_path = os.environ.get('CHROME_PATH', '').strip()
    if not chrome_path and os.name == 'nt':
        _win_chrome = r'C:\Program Files\Google\Chrome\Application\chrome.exe'
        chrome_path = _win_chrome if os.path.exists(_win_chrome) else ''
    launch = {'headless': True, 'args': [
        '--disable-blink-features=AutomationControlled',
        '--disable-infobars', '--no-default-browser-check', '--no-sandbox', '--disable-gpu', '--disable-setuid-sandbox',
        '--disable-dev-shm-usage',
        '--webrtc-ip-handling-policy=disable_non_proxied_udp',
        '--force-webrtc-ip-handling-policy=disable_non_proxied_udp',
        # ---- speed: stop Chrome doing background work we never see ----
        '--no-first-run', '--no-service-autorun', '--disable-sync',
        '--disable-background-networking', '--disable-component-update',
        '--disable-default-apps', '--disable-extensions', '--disable-plugins',
        '--metrics-recording-only', '--mute-audio', '--disable-translate',
        '--disable-backgrounding-occluded-windows', '--disable-renderer-backgrounding',
        '--window-size=1024,640', '--renderer-process-limit=1', '--process-per-site', '--in-process-gpu', '--disable-software-rasterizer', '--disable-gpu-sandbox', '--disk-cache-size=33554432', '--media-cache-size=4194304',
        '--js-flags=--max-old-space-size=96', '--autoplay-policy=document-user-activation-required',
        '--disable-features=Translate,OptimizationHints,MediaRouter,InterestFeedContentSuggestions',
        '--disable-background-timer-throttling', '--force-prefers-reduced-motion',
    ]}
    if os.path.exists(chrome_path):
        launch['executable_path'] = chrome_path
    try:
        browser = pw.chromium.launch(**launch)
    except Exception as e:
        VPC_STATE['err'] = 'chromium launch: %s' % e
        VPC_WORK['running'] = False
        try:
            pw.stop()
        except Exception:
            pass
        return
    holder = {'ctx': None}
    pages = []
    active = [0]
    last_rotate = [_tm.time()]

    def tab_state():
        info = []
        for p in pages:
            try:
                info.append({'url': p.url, 'title': p.title()})
            except Exception:
                pass
        VPC_STATE['tabs'] = len(pages)
        VPC_STATE['active'] = active[0]
        VPC_STATE['tab_info'] = info

    def _cap():
        return max(1, min(2, int(VPC_STATE.get('tab_cap', 2))))

    def _page_url(pg):
        try: return pg.url or ''
        except Exception: return ''

    def sync_pages(make_active=None):
        # Closed page baad, duplicate URL dedupe (active/newest rakho), cap reuse.
        alive = []
        for pg in pages:
            try:
                if not pg.is_closed() and pg not in alive:
                    alive.append(pg)
            except Exception:
                pass
        pages[:] = alive
        if make_active is not None and make_active in pages:
            active[0] = pages.index(make_active)
        # dedupe same non-blank URL: active ta rakho, baki close
        seen = {}
        for i, pg in enumerate(list(pages)):
            u = _page_url(pg)
            if not u or u == 'about:blank':
                continue
            if u in seen:
                keep = seen[u]
                drop = i if active[0] != i else keep
                keep_i = keep if drop == i else i
                try: pages[drop].close()
                except Exception: pass
                pages.pop(drop)
                if active[0] > drop: active[0] -= 1
                seen[u] = keep_i if keep_i < drop else keep_i - 1
            else:
                seen[u] = i
        while len(pages) > _cap():
            old = next((i for i in range(len(pages)) if i != active[0]), 0)
            try: pages[old].close()
            except Exception: pass
            pages.pop(old)
            if active[0] > old: active[0] -= 1
        if pages:
            active[0] = max(0, min(active[0], len(pages) - 1))
        tab_state()

    def register_page(pg, make_active=False):
        if pg not in pages:
            pages.append(pg)
        if make_active:
            active[0] = pages.index(pg)
        try:
            pg.on('framenavigated', lambda fr, _pg=pg: tab_state() if fr == _pg.main_frame else None)
        except Exception:
            pass
        try:
            pg.on('close', lambda _pg=pg: sync_pages() if _pg in pages else None)
        except Exception:
            pass
        sync_pages(pg if make_active else None)

    def on_popup(pg):
        # target=_blank / window.open: notun page tab hisebe adopt + active.
        register_page(pg, make_active=True)
        VPC_WORK['last_act'] = _tm.time()

    def do_shot():
        d = VPC_WORK.get('last_shot_dir') or ''
        if not d or not pages:
            return
        try:
            path = os.path.join(d, 'vpc_screen.jpg')
            _q=max(30,min(50,int(VPC_STATE.get('quality',50)))); pages[active[0]].screenshot(path=path, type='jpeg', quality=_q, animations='disabled')
            VPC_STATE['shot_path'] = path
            VPC_STATE['seq'] = VPC_STATE.get('seq', 0) + 1
            VPC_WORK['last_shot'] = _tm.time()
        except Exception:
            pass

    def refresh_ip(p):
        try:
            ip = p.evaluate('''async () => {
              try {
                const r = await fetch('https://api.ipify.org?format=json', {mode: 'cors'});
                const j = await r.json();
                return j.ip || null;
              } catch (e) { return null; }
            }''', timeout=4000)
            if ip:
                VPC_STATE['ip'] = ip
                VPC_STATE['ip_ok'] = bool(VPC_STATE['proxy'])
        except Exception:
            pass
        VPC_WORK['last_ip'] = _tm.time()

    def spawn(url, tmo=30000):
        ident = new_identity()
        proxies = load_proxies()
        proxy = _pick(proxies) if proxies else None
        kw = {
            'viewport': {'width': 1024, 'height': 640}, 'device_scale_factor': 1, 'reduced_motion': 'reduce',
            'user_agent': ident['ua'],
            'locale': ident['locale'],
            'timezone_id': ident['tz'],
            'color_scheme': 'light',
            'extra_http_headers': {'Accept-Language': ', '.join(ident['langs'])},
            'ignore_https_errors': True,
        }
        if proxy:
            kw['proxy'] = {'server': proxy}
        else:
            # Servers behind an egress proxy (and this local QA VM) need the
            # standard proxy env vars; Chromium does not read them itself.
            # Never store/log the value: it may contain credentials.
            _env_proxy = (os.environ.get('HTTPS_PROXY') or os.environ.get('https_proxy')
                          or os.environ.get('HTTP_PROXY') or os.environ.get('http_proxy') or '')
            if _env_proxy:
                try:
                    _u = urlparse(_env_proxy)
                    if _u.hostname:
                        _server = '%s://%s' % (_u.scheme or 'http', _u.hostname)
                        if _u.port:
                            _server += ':%s' % _u.port
                        _px = {'server': _server, 'bypass': 'localhost,127.0.0.1'}
                        if _u.username:
                            _px['username'] = unquote(_u.username)
                        if _u.password:
                            _px['password'] = unquote(_u.password)
                        kw['proxy'] = _px
                except Exception:
                    pass
        nctx = browser.new_context(**kw)
        def _vpc_route(route):
            try:
                u = route.request.url.lower()
                if VPC_STATE.get('block_ads', True) and (route.request.resource_type == 'media' or any(d in u for d in (
                    'doubleclick.net','googlesyndication.com','google-analytics.com',
                    'googletagmanager.com','facebook.net/tr','connect.facebook.net',
                    'hotjar.com','clarity.ms'))):
                    return route.abort()
            except Exception:
                pass
            return route.continue_()
        try:
            nctx.route('**/*', _vpc_route)
        except Exception:
            pass
        nctx.add_init_script(fp_script(ident))
        try:
            nctx.on('page', on_popup)
        except Exception:
            pass
        npg = nctx.new_page()
        old = holder['ctx']
        holder['ctx'] = nctx
        pages[:] = [npg]
        active[0] = 0
        VPC_WORK['fp_seq'] += 1
        VPC_STATE.update({
            'fp_id': VPC_WORK['fp_seq'], 'ua': ident['ua'],
            'ua_short': ident['short'], 'tz': ident['tz'],
            'locale': ident['locale'], 'proxy': proxy,
            'proxy_count': len(proxies), 'ip': None, 'ip_ok': False,
            'vw': 1024, 'vh': 640, 'quality': 50, 'tab_cap': 2,
        })
        if old is not None:
            try:
                old.close()
            except Exception:
                pass
        try:
            npg.goto(url, timeout=min(tmo,12000), wait_until='commit')
        except Exception:
            pass
        npg.wait_for_timeout(80)
        tab_state()
        return npg

    try:
        # about:blank => worker ready in ~1s (was: up to 30s waiting on google.com)
        spawn('about:blank', 8000)
        VPC_WORK['last_act'] = _tm.time(); VPC_WORK['last_viewer'] = _tm.time()
        VPC_STATE['ready'] = True
    except Exception as e:
        VPC_STATE['err'] = 'spawn: %s' % e
        VPC_STATE['ready'] = False

    def rotate_due():
        return (VPC_STATE['rotate_on'] and pages and
                (_tm.time() - last_rotate[0]) >= VPC_STATE['rotate_every'] and
                (_tm.time() - VPC_WORK.get('last_act', 0)) > 6)

    while True:
        try:
            cmd = VPC_CMD_Q.get(timeout=0.25)
        except _vpcq.Empty:
            cmd = None
        if cmd is None:
            now = _tm.time()
            # Lightweight: no viewer heartbeat => no screenshots/IP work.
            # No user action for 60s => close Chromium entirely and free RAM.
            if VPC_STATE.get('ready') and VPC_WORK.get('last_act') and (now - VPC_WORK['last_act']) > 60:
                break
            try:
                if not pages:
                    try:
                        spawn('about:blank', 8000)
                        VPC_STATE['ready'] = True
                        do_shot()
                    except Exception as e:
                        VPC_STATE['err'] = 'spawn: %s' % e
                elif (now - VPC_WORK.get('last_viewer', 0)) > 15:
                    pass  # zero viewer: polling/screenshot/IP sob bondho
                elif rotate_due():
                    last_rotate[0] = now
                    VPC_WORK['last_act'] = now
                    try:
                        cur = pages[active[0]].url
                        spawn(cur, 20000)
                        do_shot()
                    except Exception as e:
                        VPC_STATE['err'] = 'rotate: %s' % e
                elif (now - VPC_WORK.get('last_shot', 0)) > (0.6 if (now - VPC_WORK.get('last_act', 0)) < 20 else 2.5):
                    # Fast live screen while user is controlling (0.6s), slow
                    # when idle to save free-tier CPU. Actions shot instantly.
                    VPC_WORK['last_shot'] = now
                    do_shot()
                elif (now - VPC_WORK.get('last_ip', 0)) > 180:
                    refresh_ip(pages[active[0]])
            except Exception:
                pass
            continue
        if cmd == VPC_STOP:
            break
        action = cmd.get('action')
        resp = {'status': 'error', 'msg': 'unknown action'}
        try:
            VPC_WORK['last_act'] = _tm.time()
            if cmd.get('shot_dir'):
                VPC_WORK['last_shot_dir'] = cmd['shot_dir']
            page = pages[active[0]]
            if action == 'open':
                target = cmd.get('url', 'https://www.google.com')
                tmo = int(cmd.get('timeout') or 20000)
                sync_pages()
                dup = next((i for i, pg in enumerate(pages) if _page_url(pg) == target), None)
                if dup is not None and dup != active[0]:
                    active[0] = dup; page = pages[dup]
                    resp = {'status': 'success', 'url': page.url, 'title': page.title(),
                            'tabs': len(pages), 'active': active[0], 'deduped': True}
                else:
                    try:
                        page.goto(target, timeout=min(tmo,12000), wait_until='commit')
                        resp = {'status': 'success', 'url': page.url, 'title': page.title()}
                    except Exception as nav_err:
                        resp = {'status': 'success', 'url': page.url or target, 'title': '',
                                'note': 'partial load (%s)' % str(nav_err)[:60]}
                    page.wait_for_timeout(350)
                    sync_pages()
                    page = pages[active[0]]
                    resp.update({'url': page.url, 'tabs': len(pages), 'active': active[0]})
                    try: resp['title'] = page.title()
                    except Exception: pass
            elif action == 'newtab':
                sync_pages()
                target = cmd.get('url') or 'about:blank'
                dup = next((i for i, pg in enumerate(pages) if target != 'about:blank' and _page_url(pg) == target), None)
                blank = next((i for i, pg in enumerate(pages) if _page_url(pg) in ('', 'about:blank')), None)
                if dup is not None:
                    active[0] = dup; np = pages[dup]
                elif blank is not None and target != 'about:blank':
                    active[0] = blank; np = pages[blank]
                    try: np.goto(target, timeout=12000, wait_until='commit')
                    except Exception: pass
                elif len(pages) >= _cap() and target != 'about:blank':
                    # Cap full: notun Chromium tab na khule purono non-active slot reuse.
                    reuse = next((i for i in range(len(pages)) if i != active[0]), active[0])
                    active[0] = reuse; np = pages[reuse]
                    try: np.goto(target, timeout=12000, wait_until='commit')
                    except Exception: pass
                elif len(pages) >= _cap():
                    # Blank new tab cap-e: existing blank/active-i ferot, extra tab na.
                    np = pages[blank] if blank is not None else pages[active[0]]
                    active[0] = pages.index(np)
                else:
                    np = holder['ctx'].new_page()
                    register_page(np, make_active=True)
                    if target != 'about:blank':
                        try: np.goto(target, timeout=12000, wait_until='commit')
                        except Exception: pass
                np.wait_for_timeout(80)
                sync_pages(np)
                resp = {'status': 'success', 'tabs': len(pages), 'active': active[0], 'url': np.url, 'title': np.title()}
            elif action == 'switchtab':
                idx = int(cmd.get('idx', 0))
                if 0 <= idx < len(pages):
                    active[0] = idx
                    resp = {'status': 'success', 'tabs': len(pages), 'active': active[0],
                            'url': pages[idx].url, 'title': pages[idx].title()}
                else:
                    resp = {'status': 'error', 'msg': 'bad tab idx'}
            elif action == 'closetab':
                idx = int(cmd.get('idx', active[0]))
                if len(pages) > 1 and 0 <= idx < len(pages):
                    pages[idx].close()
                    pages.pop(idx)
                    if active[0] >= len(pages):
                        active[0] = len(pages) - 1
                    elif idx < active[0]:
                        active[0] -= 1
                    resp = {'status': 'success', 'tabs': len(pages), 'active': active[0]}
                else:
                    resp = {'status': 'error', 'msg': 'cannot close last tab'}
            elif action == 'scroll':
                # Wheel only scrolls the element under the cursor; the cursor
                # starts at 0,0, so move into the page first.
                try:
                    page.mouse.move(int(cmd.get('x', 512)), int(cmd.get('y', 320)))
                except Exception:
                    pass
                page.mouse.wheel(int(cmd.get('dx', 0)), int(cmd.get('dy', 0)))
                page.wait_for_timeout(60)
                resp = {'status': 'success'}
            elif action == 'click':
                _before_url = _page_url(page); _before_n = len(pages)
                page.mouse.click(int(cmd.get('x', 0)), int(cmd.get('y', 0)))
                page.wait_for_timeout(650)
                sync_pages(pages[active[0]] if pages else None)
                page = pages[active[0]]
                foc = False
                try:
                    foc = bool(page.evaluate('''() => {
                      try {
                        const a = document.activeElement;
                        if (!a || a === document.body || a === document.documentElement) return false;
                        const t = (a.tagName || '').toLowerCase();
                        return t === 'input' || t === 'textarea' || a.isContentEditable === true ||
                               (a.getAttribute && (a.getAttribute('contenteditable') === 'true' || a.getAttribute('contenteditable') === ''));
                      } catch (e) { return false; }
                    }'''))
                except Exception:
                    pass
                resp = {'status': 'success', 'url': page.url, 'focus': foc, 'tabs': len(pages), 'active': active[0], 'navigated': (_page_url(page) != _before_url or len(pages) != _before_n)}
            elif action == 'type':
                page.keyboard.type(cmd.get('text', ''))
                page.wait_for_timeout(60)
                resp = {'status': 'success'}
            elif action == 'key':
                page.keyboard.press(cmd.get('key', 'Enter'))
                page.wait_for_timeout(80)
                resp = {'status': 'success'}
            elif action == 'hover':
                hx = int(cmd.get('x', 0))
                hy = int(cmd.get('y', 0))
                try:
                    page.mouse.move(hx, hy)
                except Exception:
                    pass
                kind = 'default'
                try:
                    kind = page.evaluate('''([x, y]) => {
                      try {
                        const el = document.elementFromPoint(x, y);
                        if (!el || !el.closest) return 'default';
                        if (el.closest('input, textarea, select, [contenteditable="true"], [contenteditable=""], [role="textbox"]')) return 'text';
                        if (el.closest('a, button, [role="button"], [role="link"], summary, label, [onclick], [tabindex]')) return 'link';
                        return 'default';
                      } catch (e) { return 'default'; }
                    }''', [hx, hy])
                except Exception:
                    pass
                resp = {'status': 'success', 'kind': kind or 'default'}
            elif action == 'back':
                try:
                    page.go_back(timeout=8000, wait_until='commit')
                except Exception:
                    pass
                page.wait_for_timeout(120)
                sync_pages(); page = pages[active[0]]
                resp = {'status': 'success', 'url': page.url, 'title': page.title(), 'tabs': len(pages), 'active': active[0]}
            elif action == 'forward':
                try:
                    page.go_forward(timeout=8000, wait_until='commit')
                except Exception:
                    pass
                page.wait_for_timeout(120)
                sync_pages(); page = pages[active[0]]
                resp = {'status': 'success', 'url': page.url, 'title': page.title(), 'tabs': len(pages), 'active': active[0]}
            elif action == 'reload':
                try:
                    page.reload(timeout=12000, wait_until='commit')
                except Exception:
                    pass
                page.wait_for_timeout(120)
                sync_pages(); page = pages[active[0]]
                resp = {'status': 'success', 'url': page.url, 'title': page.title(), 'tabs': len(pages), 'active': active[0]}
            elif action == 'rotate':
                cur = page.url
                npg = spawn(cur, 25000)
                resp = {'status': 'success', 'url': npg.url, 'fp_id': VPC_STATE['fp_id']}
            tab_state()
            if action != 'hover':
                do_shot()
        except Exception as e:
            resp = {'status': 'error', 'msg': str(e)}
        VPC_RESP_Q.put(resp)
    try:
        if holder['ctx'] is not None and pages:
            try:
                _cdp = holder['ctx'].new_cdp_session(pages[active[0]])
                _cdp.send('Network.clearBrowserCache')
                _cdp.detach()
            except Exception:
                pass
    except Exception:
        pass
    try:
        if holder['ctx'] is not None:
            holder['ctx'].close()
    except Exception:
        pass
    try:
        _shot = VPC_STATE.get('shot_path', '')
        if _shot and os.path.exists(_shot):
            os.remove(_shot)
    except Exception:
        pass
    VPC_WORK['running'] = False
    VPC_STATE.update({'ready': False, 'shot_path': '', 'tabs': 0, 'tab_info': []})
    try:
        import gc as _gc; _gc.collect()
        import ctypes as _ct; _ct.CDLL('libc.so.6').malloc_trim(0)
    except Exception:
        pass
    try:
        browser.close()
    except Exception:
        pass
    try:
        pw.stop()
    except Exception:
        pass
    # Zombie renderer/driver beche thakle process-tree kill + reap (RAM leak guard)
    try:
        _killed, _remaining = _kill_browser_tree()
        VPC_STATE['last_close_killed'] = _killed
        VPC_STATE['last_close_remaining'] = _remaining
    except Exception:
        pass
    VPC_STATE['ready'] = False


_vpc_start_lock = threading.Lock()


def _vpc_start():
    if VPC_STATE['ready']:
        return
    with _vpc_start_lock:
        if VPC_STATE['ready']:
            return
        VPC_STATE['err'] = ''
        threading.Thread(target=vpc_worker, daemon=True).start()
        deadline = _tm.time() + 45
        while not VPC_STATE['ready'] and _tm.time() < deadline:
            if VPC_STATE.get('err'):
                break
            _tm.sleep(0.2)
        if not VPC_STATE['ready']:
            raise RuntimeError(VPC_STATE.get('err') or 'browser start failed')


def vpc_call(action, **kw):
    _vpc_start()
    VPC_CMD_Q.put({'action': action, **kw})
    return VPC_RESP_Q.get(timeout=120)


def _anon_snapshot():
    return {
        'status': 'success',
        'ready': VPC_STATE.get('ready', False),
        'fp_id': VPC_STATE.get('fp_id', 0),
        'ua_short': VPC_STATE.get('ua_short', ''),
        'tz': VPC_STATE.get('tz', ''),
        'locale': VPC_STATE.get('locale', ''),
        'ip': VPC_STATE.get('ip'),
        'ip_ok': VPC_STATE.get('ip_ok', False),
        'proxy': mask_proxy(VPC_STATE.get('proxy')),
        'proxy_count': VPC_STATE.get('proxy_count', 0),
        'rotate_every': VPC_STATE.get('rotate_every', 0),
        'rotate_on': VPC_STATE.get('rotate_on', False),
        'err': VPC_STATE.get('err', ''),
    }


def _normalize_vpc_url(url):
    url = (url or '').strip()
    if not url:
        return 'https://www.google.com'
    if url.startswith(('http://', 'https://', 'about:')):
        return url
    # A phrase / single word is a search, not a hostname (youtube -> search,
    # youtube.com -> site). This matches real Chrome omnibox behavior.
    host = url.split('/')[0].split('?')[0]
    if ' ' in url or '.' not in host:
        from urllib.parse import quote_plus
        return 'https://www.google.com/search?q=' + quote_plus(url)
    return 'https://' + url


@app.route('/vpc/open', methods=['POST'])
def vpc_open():
    if 'username' not in session:
        return jsonify({"status": "error"}), 401
    _body = request.json or {}
    url = (_body.get('url') or 'https://www.google.com').strip()
    url = _normalize_vpc_url(url)
    _tmo = int(_body.get('timeout') or 20000)
    try:
        return jsonify(vpc_call('open', url=url, timeout=_tmo, shot_dir=get_user_path()))
    except Exception as e:
        return jsonify({"status": "error", "msg": str(e)}), 500


@app.route('/vpc/screen')
def vpc_screen():
    if 'username' not in session:
        return jsonify({"status": "error"}), 401
    VPC_WORK['last_viewer'] = _tm.time()
    shot = VPC_STATE.get('shot_path', '')
    if not shot or not os.path.exists(shot):
        return jsonify({"status": "error", "msg": "browser open kora hoyni - URL din"}), 404
    resp = send_file(shot, mimetype='image/jpeg')
    resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    resp.headers['Pragma'] = 'no-cache'
    resp.headers['X-Seq'] = str(VPC_STATE.get('seq', 0))
    return resp


@app.route('/vpc/seq')
def vpc_seq():
    if 'username' not in session:
        return jsonify({"status": "error"}), 401
    VPC_WORK['last_viewer'] = _tm.time()
    return jsonify({
        "status": "success",
        "seq": VPC_STATE.get('seq', 0),
        "ready": VPC_STATE.get('ready', False),
    })


@app.route('/vpc/click', methods=['POST'])
def vpc_click():
    if 'username' not in session:
        return jsonify({"status": "error"}), 401
    try:
        return jsonify(vpc_call('click', x=int((request.json or {}).get('x', 0)),
                                y=int((request.json or {}).get('y', 0)), shot_dir=get_user_path()))
    except Exception as e:
        return jsonify({"status": "error", "msg": str(e)}), 500


@app.route('/vpc/type', methods=['POST'])
def vpc_type():
    if 'username' not in session:
        return jsonify({"status": "error"}), 401
    try:
        return jsonify(vpc_call('type', text=(request.json or {}).get('text', ''), shot_dir=get_user_path()))
    except Exception as e:
        return jsonify({"status": "error", "msg": str(e)}), 500


@app.route('/vpc/key', methods=['POST'])
def vpc_key():
    if 'username' not in session:
        return jsonify({"status": "error"}), 401
    try:
        return jsonify(vpc_call('key', key=(request.json or {}).get('key', 'Enter'), shot_dir=get_user_path()))
    except Exception as e:
        return jsonify({"status": "error", "msg": str(e)}), 500


@app.route('/vpc/back')
def vpc_back():
    if 'username' not in session:
        return jsonify({"status": "error"}), 401
    try:
        return jsonify(vpc_call('back', shot_dir=get_user_path()))
    except Exception as e:
        return jsonify({"status": "error", "msg": str(e)}), 500


@app.route('/vpc/forward')
def vpc_forward():
    if 'username' not in session:
        return jsonify({"status": "error"}), 401
    try:
        return jsonify(vpc_call('forward', shot_dir=get_user_path()))
    except Exception as e:
        return jsonify({"status": "error", "msg": str(e)}), 500


@app.route('/vpc/reload')
def vpc_reload():
    if 'username' not in session:
        return jsonify({"status": "error"}), 401
    try:
        return jsonify(vpc_call('reload', shot_dir=get_user_path()))
    except Exception as e:
        return jsonify({"status": "error", "msg": str(e)}), 500


@app.route('/vpc/close')
def vpc_close():
    if 'username' not in session:
        return jsonify({"status": "error"}), 401
    try:
        _vpc_stop()
    except Exception:
        pass
    VPC_STATE['ready'] = False
    VPC_STATE['shot_path'] = ''
    VPC_STATE['tabs'] = 0
    VPC_STATE['tab_info'] = []
    return jsonify({"status": "success"})


def _winclean_signal_watcher():
    while True:
        try:
            _tm.sleep(2)
            for _u in os.listdir(USERS_ROOT) if os.path.isdir(USERS_ROOT) else []:
                _sig = os.path.join(USERS_ROOT, _u, '.winclean_signal')
                if os.path.exists(_sig):
                    try: os.remove(_sig)
                    except Exception: pass
                    try: _vpc_stop()
                    except Exception: pass
                    VPC_STATE.update({'ready': False, 'shot_path': '', 'tabs': 0, 'tab_info': []})
                    try:
                        import gc as _gc; _gc.collect()
                        import ctypes as _ct; _ct.CDLL('libc.so.6').malloc_trim(0)
                    except Exception: pass
        except Exception:
            pass

threading.Thread(target=_winclean_signal_watcher, daemon=True).start()

@app.route('/vpc/rotate', methods=['POST'])
def vpc_rotate():
    if 'username' not in session:
        return jsonify({"status": "error"}), 401
    try:
        return jsonify(vpc_call('rotate', shot_dir=get_user_path()))
    except Exception as e:
        return jsonify({"status": "error", "msg": str(e)}), 500


@app.route('/vpc/anon', methods=['GET', 'POST'])
def vpc_anon():
    if 'username' not in session:
        return jsonify({"status": "error"}), 401
    if request.method == 'POST':
        try:
            val = int((request.json or {}).get('interval', 0))
        except Exception:
            val = 0
        val = 0 if val <= 0 else max(10, min(3600, val))
        VPC_STATE['rotate_every'] = val
        VPC_STATE['rotate_on'] = val > 0
    return jsonify(_anon_snapshot())


@app.route('/vpc/proxy', methods=['POST'])
def vpc_proxy():
    if 'username' not in session:
        return jsonify({"status": "error"}), 401
    text = (request.json or {}).get('text', '')
    try:
        with io.open(PROXY_FILE, 'w', encoding='utf-8') as f:
            f.write(text)
        cnt = len(load_proxies())
        VPC_STATE['proxy_count'] = cnt
        return jsonify({"status": "success", "count": cnt})
    except Exception as e:
        return jsonify({"status": "error", "msg": str(e)}), 500


@app.route('/vpc/newtab', methods=['POST'])
def vpc_newtab():
    if 'username' not in session:
        return jsonify({"status": "error"}), 401
    try:
        return jsonify(vpc_call('newtab', url=_normalize_vpc_url((request.json or {}).get('url') or 'about:blank'),
                                shot_dir=get_user_path()))
    except Exception as e:
        return jsonify({"status": "error", "msg": str(e)}), 500


@app.route('/vpc/switchtab', methods=['POST'])
def vpc_switchtab():
    if 'username' not in session:
        return jsonify({"status": "error"}), 401
    try:
        return jsonify(vpc_call('switchtab', idx=int((request.json or {}).get('idx', 0)), shot_dir=get_user_path()))
    except Exception as e:
        return jsonify({"status": "error", "msg": str(e)}), 500


@app.route('/vpc/closetab', methods=['POST'])
def vpc_closetab():
    if 'username' not in session:
        return jsonify({"status": "error"}), 401
    try:
        return jsonify(vpc_call('closetab', idx=int((request.json or {}).get('idx', VPC_STATE.get('active', 0))),
                                shot_dir=get_user_path()))
    except Exception as e:
        return jsonify({"status": "error", "msg": str(e)}), 500


@app.route('/vpc/scroll', methods=['POST'])
def vpc_scroll():
    if 'username' not in session:
        return jsonify({"status": "error"}), 401
    try:
        return jsonify(vpc_call('scroll', dx=int((request.json or {}).get('dx', 0)),
                                dy=int((request.json or {}).get('dy', 0)),
                                x=int((request.json or {}).get('x', 512)),
                                y=int((request.json or {}).get('y', 320)), shot_dir=get_user_path()))
    except Exception as e:
        return jsonify({"status": "error", "msg": str(e)}), 500


@app.route('/vpc/hover', methods=['POST'])
def vpc_hover():
    if 'username' not in session:
        return jsonify({"status": "error"}), 401
    try:
        return jsonify(vpc_call('hover', x=int((request.json or {}).get('x', 0)),
                                y=int((request.json or {}).get('y', 0)), shot_dir=get_user_path()))
    except Exception as e:
        return jsonify({"status": "error", "msg": str(e)}), 500


@app.route('/vpc/status')
def vpc_status():
    if 'username' not in session:
        return jsonify({"status": "error"}), 401
    VPC_WORK['last_viewer'] = _tm.time()
    return jsonify({
        "status": "success",
        "tabs": VPC_STATE.get('tabs', 0),
        "active": VPC_STATE.get('active', 0),
        "ready": VPC_STATE.get('ready', False),
        "shot": bool(VPC_STATE.get('shot_path')) and os.path.exists(VPC_STATE.get('shot_path', '')),
        "tab_info": VPC_STATE.get('tab_info', []),
        "vw": VPC_STATE.get('vw', 1024),
        "vh": VPC_STATE.get('vh', 640),
        "anon": _anon_snapshot(),
    })



@app.route('/terminal/new', methods=['POST'])
def terminal_new():
    """নতুন terminal session তৈরি (multiple tabs)"""
    if 'username' not in session:
        return jsonify({"status":"error", "msg":"Login first"}), 401
    user = session['username']
    term_id = os.urandom(3).hex()
    log_key = term_key(user, term_id)
    console_logs[log_key] = ''
    term_modes[log_key] = 'cmd'
    user_cwd[log_key] = get_user_path()
    return jsonify({"status":"success", "term": term_id})


@app.route('/terminal/close', methods=['POST'])
def terminal_close():
    """terminal session বন্ধ (process kill সহ)"""
    if 'username' not in session:
        return jsonify({"status":"error", "msg":"Login first"}), 401
    user = session['username']
    term_id = (request.json or {}).get('term') or ''
    if not term_id or term_id == 'main':
        return jsonify({"status":"error", "msg":"Cannot close main terminal"}), 400
    log_key = term_key(user, term_id)
    console_logs.pop(log_key, None)
    term_modes.pop(log_key, None)
    user_cwd.pop(log_key, None)
    proc = term_procs.pop(log_key, None)
    if proc and proc.poll() is None:
        try:
            proc.kill()
        except Exception:
            pass
    return jsonify({"status":"success"})


@app.route('/')
def index():
    if 'username' not in session: return render_template('login.html')
    user_dir = get_user_path()
    rel_path = request.args.get('path', '')
    target_path = os.path.abspath(os.path.join(user_dir, rel_path))
    files = []
    
    for entry in os.scandir(target_path):
        files.append({
            "name": entry.name, "is_dir": entry.is_dir(),
            "rel_path": os.path.relpath(entry.path, user_dir)
        })
    files = sorted(files, key=lambda x: (not x['is_dir'], x['name']))
    
    # total_users রিমুভ করা হয়েছে
    return render_template('index.html', files=files, user=session['username'], current_path=rel_path)


from flask import jsonify, request, session, render_template, redirect, url_for


# Session TTL: 7 din sliding (proti request-e refresh), env diye 1-30 din clamp.
# Cookie HttpOnly+SameSite=Lax; HTTPS (Render) hole Secure, local http-te na.
try:
    _dx_session_days = max(1, min(30, int(os.environ.get('DX_SESSION_DAYS', '7'))))
except Exception:
    _dx_session_days = 7
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(days=_dx_session_days)
app.config['SESSION_REFRESH_EACH_REQUEST'] = True
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['SESSION_COOKIE_SECURE'] = bool(os.environ.get('RENDER') or os.environ.get('DX_COOKIE_SECURE'))



# --- Login history: kon device/browser/OS/IP theke login holo / holo na ---
# Per-user cap 100, newest first. Password kokhono save hoy na.
DX_LOGIN_HISTORY_FILE = os.path.join(BASE_DIR, '.dx_login_history.json')
DX_SECURITY_FILE = os.path.join(BASE_DIR, '.dx_security.json')
DX_LOGIN_HISTORY_CAP = 100
_dx_login_hist_lock = threading.Lock()
_dx_security_lock = threading.Lock()

def _dx_load_security():
    try:
        with open(DX_SECURITY_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}

def _dx_save_security(data):
    tmp = DX_SECURITY_FILE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, DX_SECURITY_FILE)

def _dx_session_public_id(sid):
    return hashlib.sha256(str(sid or '').encode()).hexdigest()[:20] if sid else ''

def _dx_now_dhaka():
    try:
        return datetime.now(pytz.timezone('Asia/Dhaka'))
    except Exception:
        return datetime.now()

def _dx_register_session(username):
    sid = _dx_secrets.token_urlsafe(32)
    session['dx_sid'] = sid
    device, browser, os_name = _dx_parse_ua(request.headers.get('User-Agent', ''))
    now = _dx_now_dhaka()
    pub = _dx_session_public_id(sid)
    with _dx_security_lock:
        data = _dx_load_security()
        sessions = data.get('sessions') if isinstance(data.get('sessions'), dict) else {}
        sessions[pub] = {
            'username': str(username), 'ip': _dx_client_ip(), 'device': device,
            'browser': browser, 'os': os_name, 'created_ts': int(now.timestamp()),
            'created': now.strftime('%Y-%m-%d %I:%M:%S %p'), 'last_seen_ts': int(now.timestamp()),
            'revoked': False,
        }
        # Purono revoked/expired session prune (cap 200, newest first)
        items = sorted(sessions.items(), key=lambda kv: kv[1].get('last_seen_ts', 0), reverse=True)
        data['sessions'] = dict(items[:200])
        try: _dx_save_security(data)
        except Exception: pass
    return pub

def _dx_blocked_ips(data=None):
    data = _dx_load_security() if data is None else data
    rows = data.get('blocked_ips') if isinstance(data.get('blocked_ips'), list) else []
    return [r for r in rows if isinstance(r, dict) and r.get('ip')]

def _dx_ip_is_blocked(ip):
    return bool(ip) and any(r.get('ip') == ip for r in _dx_blocked_ips())

@app.before_request
def _dx_security_gate():
    # Health/static sobsomoy cholbe; baki khetre blocked IP + revoked session atkabe.
    if request.path.startswith('/static/') or request.path in ('/healthz', '/health'):
        return None
    ip = _dx_client_ip()
    if _dx_ip_is_blocked(ip):
        if 'username' in session:
            session.clear()
        if request.path == '/login' and request.method == 'GET':
            return None  # lock screen dekhabe, POST atkabe
        return jsonify({"status": "error", "msg": "Ei IP block kora ache. Admin onno device theke unblock korle abar try koro."}), 403
    if 'username' in session:
        sid = session.get('dx_sid')
        if not sid:
            # Legacy session (feature asar ager login) — ekhon register kore nao
            try: _dx_register_session(session['username'])
            except Exception: pass
            return None
        pub = _dx_session_public_id(sid)
        with _dx_security_lock:
            data = _dx_load_security()
            rec = (data.get('sessions') or {}).get(pub)
            if rec and rec.get('revoked'):
                session.clear()
                if request.path.startswith('/api/'):
                    return jsonify({"status": "error", "msg": "Session sign out kora hoyeche. Abar login koro."}), 401
                return redirect(url_for('login'))
            if rec:
                now_ts = int(time.time())
                if now_ts - int(rec.get('last_seen_ts') or 0) > 300:
                    rec['last_seen_ts'] = now_ts
                    rec['ip'] = ip or rec.get('ip', '')
                    try: _dx_save_security(data)
                    except Exception: pass
    return None

def _dx_parse_ua(ua):
    ua = str(ua or '')[:512]
    low = ua.lower()
    if 'edg/' in low or 'edge' in low: browser = 'Edge'
    elif 'opr/' in low or 'opera' in low: browser = 'Opera'
    elif 'samsungbrowser' in low: browser = 'Samsung Internet'
    elif 'firefox' in low or 'fxios' in low: browser = 'Firefox'
    elif 'crios' in low or 'chrome' in low or 'chromium' in low: browser = 'Chrome'
    elif 'safari' in low: browser = 'Safari'
    else: browser = 'Unknown browser'
    if 'windows' in low: os_name = 'Windows'
    elif 'android' in low: os_name = 'Android'
    elif 'iphone' in low or 'ipad' in low or 'ipod' in low: os_name = 'iOS'
    elif 'mac os' in low or 'macintosh' in low: os_name = 'macOS'
    elif 'cros' in low: os_name = 'ChromeOS'
    elif 'linux' in low: os_name = 'Linux'
    else: os_name = 'Unknown OS'
    if 'ipad' in low or 'tablet' in low: device = 'Tablet'
    elif 'iphone' in low: device = 'iPhone'
    elif 'android' in low and 'mobile' in low: device = 'Android phone'
    elif 'android' in low: device = 'Android tablet'
    elif 'mobile' in low: device = 'Mobile'
    else: device = 'Desktop / Laptop'
    return device, browser, os_name

def _dx_client_ip():
    try:
        # XFF sudhu trusted proxy (Render / DX_TRUST_PROXY=1) holei trust — na hole spoof hobe
        if os.environ.get('RENDER') or os.environ.get('DX_TRUST_PROXY'):
            xff = (request.headers.get('X-Forwarded-For') or '').split(',')[0].strip()
            if xff:
                return xff[:64]
        return (request.remote_addr or '')[:64]
    except Exception:
        return ''

def _dx_load_login_history():
    try:
        with open(DX_LOGIN_HISTORY_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}

def _dx_record_login(username, success, reason, session_public_id=''):
    """Login attempt record kore; fail holeo login flow atkabe na."""
    try:
        uname = str(username or '').strip()[:64]
        if not uname:
            return
        device, browser, os_name = _dx_parse_ua(request.headers.get('User-Agent', ''))
        try:
            now = datetime.now(pytz.timezone('Asia/Dhaka'))
        except Exception:
            now = datetime.now()
        entry = {
            'id': _dx_uuid.uuid4().hex[:16],
            'session_id': str(session_public_id or ''),
            'time': now.strftime('%Y-%m-%d %I:%M:%S %p'),
            'ts': int(now.timestamp()),
            'username': uname,
            'success': bool(success),
            'reason': str(reason or ('success' if success else 'failed'))[:32],
            'device': device,
            'browser': browser,
            'os': os_name,
            'ip': _dx_client_ip(),
        }
        with _dx_login_hist_lock:
            data = _dx_load_login_history()
            key = uname.lower()
            rows = data.get(key) if isinstance(data.get(key), list) else []
            rows.insert(0, entry)
            data[key] = rows[:DX_LOGIN_HISTORY_CAP]
            tmp = DX_LOGIN_HISTORY_FILE + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False)
            os.replace(tmp, DX_LOGIN_HISTORY_FILE)
    except Exception:
        pass

@app.route('/api/login-history', methods=['GET', 'DELETE'])
def api_login_history():
    if 'username' not in session:
        return jsonify({"status": "error", "msg": "Login first"}), 401
    key = str(session['username']).lower()
    if request.method == 'DELETE':
        with _dx_login_hist_lock:
            data = _dx_load_login_history()
            data.pop(key, None)
            try:
                tmp = DX_LOGIN_HISTORY_FILE + '.tmp'
                with open(tmp, 'w', encoding='utf-8') as f:
                    json.dump(data, f, ensure_ascii=False)
                os.replace(tmp, DX_LOGIN_HISTORY_FILE)
            except Exception:
                pass
        return jsonify({"status": "success", "history": []})
    with _dx_login_hist_lock:
        rows = _dx_load_login_history().get(key) or []
    sec = _dx_load_security()
    sessions = sec.get('sessions') if isinstance(sec.get('sessions'), dict) else {}
    blocked = _dx_blocked_ips(sec)
    blocked_set = {r.get('ip') for r in blocked}
    current_pub = _dx_session_public_id(session.get('dx_sid'))
    out = []
    for h in rows[:DX_LOGIN_HISTORY_CAP]:
        row = dict(h)
        rec = sessions.get(row.get('session_id') or '')
        row['session_active'] = bool(rec and not rec.get('revoked'))
        row['session_revoked'] = bool(rec and rec.get('revoked'))
        row['is_current_session'] = bool(row.get('session_id') and row.get('session_id') == current_pub)
        row['ip_blocked'] = row.get('ip') in blocked_set
        out.append(row)
    active = []
    for pub, rec in sessions.items():
        if str(rec.get('username','')).lower() == key and not rec.get('revoked'):
            active.append(dict(rec, session_id=pub, is_current=(pub == current_pub),
                               ip_blocked=rec.get('ip') in blocked_set))
    active.sort(key=lambda r: r.get('last_seen_ts', 0), reverse=True)
    return jsonify({"status": "success", "history": out, "blocked_ips": blocked,
                    "active_sessions": active, "current_ip": _dx_client_ip(),
                    "current_session_id": current_pub})

@app.route('/api/login-history/sign-out', methods=['POST'])
def api_login_history_sign_out():
    if 'username' not in session:
        return jsonify({"status": "error", "msg": "Login first"}), 401
    data = request.get_json(silent=True) or {}
    pub = str(data.get('session_id') or '').strip()
    key = str(session['username']).lower()
    with _dx_security_lock:
        sec = _dx_load_security()
        sessions = sec.get('sessions') if isinstance(sec.get('sessions'), dict) else {}
        if data.get('all_others'):
            current_pub = _dx_session_public_id(session.get('dx_sid'))
            count = 0
            for sid_pub, rec in sessions.items():
                if str(rec.get('username','')).lower() == key and sid_pub != current_pub and not rec.get('revoked'):
                    rec['revoked'] = True; rec['revoked_ts'] = int(time.time()); count += 1
            sec['sessions'] = sessions
            try: _dx_save_security(sec)
            except Exception: pass
            return jsonify({"status": "success", "signed_out": count})
        rec = sessions.get(pub)
        if not rec or str(rec.get('username','')).lower() != key:
            return jsonify({"status": "error", "msg": "Session pai ni"}), 404
        rec['revoked'] = True
        rec['revoked_ts'] = int(time.time())
        sec['sessions'] = sessions
        try: _dx_save_security(sec)
        except Exception: pass
    is_current = pub == _dx_session_public_id(session.get('dx_sid'))
    if is_current:
        session.clear()
    return jsonify({"status": "success", "signed_out": 1, "is_current": is_current})

@app.route('/api/blocked-ips', methods=['POST'])
def api_block_ip():
    if 'username' not in session:
        return jsonify({"status": "error", "msg": "Login first"}), 401
    data = request.get_json(silent=True) or {}
    raw = str(data.get('ip') or '').strip()
    try:
        ip = str(ipaddress.ip_address(raw))
    except Exception:
        return jsonify({"status": "error", "msg": "Valid IP na"}), 400
    current_ip = _dx_client_ip()
    if ip == current_ip:
        # Nijer current IP block korle nijei lock hoye jabe — protect kori.
        return jsonify({"status": "error", "code": "current_ip",
                        "msg": "Eta tomar current IP — block korle tumi nijei lock hoye jabe, tai block kora holo na."}), 409
    now = _dx_now_dhaka()
    with _dx_security_lock:
        sec = _dx_load_security()
        blocked = _dx_blocked_ips(sec)
        if not any(r.get('ip') == ip for r in blocked):
            blocked.insert(0, {'ip': ip, 'by': str(session['username']),
                               'time': now.strftime('%Y-%m-%d %I:%M:%S %p'),
                               'ts': int(now.timestamp())})
        sec['blocked_ips'] = blocked[:200]
        # Oi IP-r active session gulao sign out
        sessions = sec.get('sessions') if isinstance(sec.get('sessions'), dict) else {}
        for rec in sessions.values():
            if rec.get('ip') == ip and not rec.get('revoked'):
                rec['revoked'] = True; rec['revoked_ts'] = int(time.time())
        sec['sessions'] = sessions
        try: _dx_save_security(sec)
        except Exception: pass
    return jsonify({"status": "success", "blocked_ips": sec['blocked_ips']})

@app.route('/api/blocked-ips/unblock', methods=['POST'])
def api_unblock_ip():
    if 'username' not in session:
        return jsonify({"status": "error", "msg": "Login first"}), 401
    data = request.get_json(silent=True) or {}
    raw = str(data.get('ip') or '').strip()
    try:
        ip = str(ipaddress.ip_address(raw))
    except Exception:
        return jsonify({"status": "error", "msg": "Valid IP na"}), 400
    with _dx_security_lock:
        sec = _dx_load_security()
        sec['blocked_ips'] = [r for r in _dx_blocked_ips(sec) if r.get('ip') != ip]
        try: _dx_save_security(sec)
        except Exception: pass
    return jsonify({"status": "success", "blocked_ips": sec['blocked_ips']})

# --- গ্লোবাল গিটহাব সেটিংস (Updated) ---
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
GITHUB_REPO = os.environ.get("GITHUB_REPO", "").strip()
GITHUB_URL = f"https://api.github.com/repos/{GITHUB_REPO}/contents/users.json"

def check_github_user(u_input, p_input):
    # লোকাল মোড: GitHub টোকেন/রিপো না থাকলে লোকাল users.json দিয়েই login হয়
    # (GitHub কনফিগ থাকলে নিচের নরমাল GitHub ফ্লো চলবে)
    if not GITHUB_TOKEN or not GITHUB_REPO:
        try:
            users = load_users()
            for username, data in users.items():
                if str(username).lower() == str(u_input).lower():
                    ok, kind = _verify_pw(data.get('p'), p_input)
                    if ok:
                        if kind == 'legacy':
                            # পুরনো plaintext পাসওয়ার্ড → hash-এ upgrade (ব্যাকগ্রাউন্ডে সেভ)
                            users[username]['p'] = _hash_pw(p_input)
                            try:
                                enqueue_task(save_users, users)
                            except Exception:
                                pass
                        return {"status": "success", "data": data, "username": username}
                    return {"status": "wrong_password"}
            return {"status": "not_found"}
        except Exception as e:
            print(f"⚠️ Local login error: {e}")
            return {"status": "error"}

    headers = {
        "Authorization": f"token {GITHUB_TOKEN}",
        "Accept": "application/vnd.github.v3+json"
    }
    try:
        # সরাসরি GitHub API থেকে users.json রিকোয়েস্ট করা হচ্ছে
        res = requests.get(GITHUB_URL, headers=headers, timeout=10)
        
        if res.status_code == 200:
            content = res.json()['content']
            # বেস-৬৪ ডিকোড করে ডিকশনারিতে কনভার্ট করা
            users = json.loads(base64.b64decode(content).decode('utf-8'))
            
            # Case insensitive username search (বড়-ছোট হাতের অক্ষর ম্যাটার করবে না)
            for original_name, data in users.items():
                if original_name.lower() == u_input.lower():
                    # পাসওয়ার্ড চেক (hash অথবা পুরনো plaintext)
                    ok, kind = _verify_pw(data.get('p'), p_input)
                    if ok:
                        if kind == 'legacy':
                            users[original_name]['p'] = _hash_pw(p_input)
                            try:
                                enqueue_task(save_users, users)
                            except Exception:
                                pass
                        return {"status": "success", "username": original_name, "data": data}
                    else:
                        return {"status": "wrong_password"}
            
            return {"status": "not_found"}
            
        elif res.status_code == 404:
            print("❌ users.json file not found in the repo!")
            return {"status": "error"}
        elif res.status_code == 401:
            print("❌ Invalid GitHub Token! 🤬")
            return {"status": "error"}
            
    except Exception as e:
        print(f"⚠️ GitHub Auth Connection Error: {e}")
        return {"status": "error"}
        
    return {"status": "not_found"}


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        try:
            data = request.get_json()
            u_input = data.get('username', '').strip()
            p_input = data.get('password', '').strip()

            if not u_input or not p_input:
                _dx_record_login(u_input, False, 'empty')
                return jsonify({"status": "error", "msg": "Empty! Error"}), 400

            # সরাসরি গিটহাব থেকে চেক করা হচ্ছে
            result = check_github_user(u_input, p_input)

            if result["status"] == "success":
                user_data = result["data"]
                
                if user_data.get('status') == 'suspended':
                    _dx_record_login(result["username"], False, 'suspended')
                    return jsonify({"status": "error", "msg": "Account Banned! "}), 403

                # সেশন সেটআপ
                session.clear()
                session.permanent = True
                session['username'] = result["username"]
                _dx_pub = _dx_register_session(result["username"])
                
                # লোকাল ডাটাবেস আপডেট (ব্যাকআপ হিসেবে)
                load_users()
                _dx_record_login(result["username"], True, 'success', _dx_pub)

                return jsonify({"status": "success", "msg": "Login Successful! 🚀"})
            
            elif result["status"] == "wrong_password":
                _dx_record_login(u_input, False, 'wrong_password')
                return jsonify({"status": "error", "msg": "Wrong Password! ❌"}), 401

            elif result["status"] == "not_found":
                _dx_record_login(u_input, False, 'not_found')
                return jsonify({"status": "error", "msg": "Usar Not Found! 🔍"}), 404

            else:
                _dx_record_login(u_input, False, 'error')
                return jsonify({"status": "error", "msg": "Unknown ERROR! ⚠️"}), 500
                
        except Exception as e:
            return jsonify({"status": "error", "msg": f"Server Crash: {str(e)}"}), 500
        
    return render_template('login.html')


@app.route('/logout')
def logout():
    # [ACTIVITY LOG] Logout track korbe
    if 'username' in session:
        log_activity("server:logout", "User session terminated by logout.")
        try:
            pub = _dx_session_public_id(session.get('dx_sid'))
            with _dx_security_lock:
                sec = _dx_load_security()
                rec = (sec.get('sessions') or {}).get(pub)
                if rec:
                    rec['revoked'] = True; rec['revoked_ts'] = int(time.time())
                    _dx_save_security(sec)
        except Exception:
            pass
    session.clear()
    return redirect(url_for('login'))

def sync_to_githubv2(users_dict, commit_message):
    """GitHub এ সরাসরি ফাইল আপডেট করার উন্নত ফাংশন (v2)"""
    try:
        url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{GITHUB_FILE_PATH}"
        headers = {"Authorization": f"token {GITHUB_TOKEN}"}
        
        # ১. বর্তমান ফাইলের SHA সংগ্রহ করা
        r = requests.get(url, headers=headers)
        if r.status_code == 200:
            sha = r.json()['sha']
            
            # ২. কন্টেন্ট আপডেট করা
            import json
            updated_content = json.dumps(users_dict, indent=4)
            encoded_content = base64.b64encode(updated_content.encode()).decode()
            
            data = {
                "message": commit_message,
                "content": encoded_content,
                "sha": sha
            }
            # ৩. ফাইলটি GitHub-এ পুশ (Update) করা
            requests.put(url, headers=headers, json=data)
    except Exception as e:
        print(f"GitHub Sync Error: {e}")

# --- পাসওয়ার্ড রিকভারি লজিক ---
# --- পাসওয়ার্ড রিকভারি লজিক (Old Password System) ---
@app.route('/recover', methods=['GET', 'POST'])
def recover_password():
    if request.method == 'POST':
        u = request.json.get('username', '').strip()
        old_p = request.json.get('old_password', '').strip()
        new_p = request.json.get('new_password', '').strip()
        
        users = load_users()
        
        if u in users and _verify_pw(users[u].get('p'), old_p)[0]:
            users[u]['p'] = _hash_pw(new_p)
            save_users(users)
            
            # নতুন ফাংশন কল
            sync_to_githubv2(users, f"Password recovered for user: {u}")
            
            return jsonify({"status": "success", "msg": "Password changed & synced!"})
        
        return jsonify({"status": "error", "msg": "Invalid username or old password!"})
    
    return render_template('login.html')


@app.route('/upload', methods=['POST'])
def upload_file():
    if 'username' not in session:
        return jsonify({"status": "error", "msg": "Login first"}), 401
    if request.content_length and request.content_length > app.config['MAX_CONTENT_LENGTH']:
        return jsonify({"status": "error", "msg": f"File too large — max {DX_MAX_UPLOAD_MB}MB per upload."}), 413

    user = session['username']
    users = load_users()
    u = users.get(user, {})
    
    # --- [SMART FIX] স্টোরেজ লিমিট চেক লজিক ---
    user_dir = get_user_path()
    current_usage_mb = get_dir_size(user_dir) # বর্তমান ব্যবহারের পরিমাণ (MB তে)
    
    # ডাটাবেস থেকে মেমরি লিমিট নেওয়া (যেমন: '6KB', '512MB', '1GB')
    mem_limit_str = str(u.get('memory', '512MB')).upper()
    
    # ইউনিট কনভার্ট করে MB তে নিয়ে আসা (যাতে তুলনা করা সহজ হয়)
    limit_in_mb = 0
    match = re.match(r"(\d+)", mem_limit_str)
    if match:
        val = float(match.group(1))
        if 'GB' in mem_limit_str: limit_in_mb = val * 1024
        elif 'KB' in mem_limit_str: limit_in_mb = val / 1024
        else: limit_in_mb = val # Default MB
    else:
        limit_in_mb = u.get('disk', 1024) 

    # ১. আপলোড করার আগেই চেক: বর্তমান স্টোরেজ কি ফুল?
    if current_usage_mb >= limit_in_mb:
        return jsonify({
            "status": "error", 
            "msg": f"❌ Storage Full! ({current_usage_mb}MB / {mem_limit_str}). Delete some files. "
        }), 403
    # ------------------------------------------

    if 'file' not in request.files:
        return jsonify({"status": "error", "msg": "No file part!"})
    
    file = request.files['file']
    if file.filename == '':
        return jsonify({"status": "error", "msg": "No selected file!"})

    if file:
        # ২. নতুন ফাইলের সাইজ চেক (যাতে আপলোড হয়ে লিমিট ক্রস না করে)
        file.seek(0, os.SEEK_END)
        file_length = file.tell() / (1024 * 1024) # MB তে কনভার্ট
        file.seek(0) # পয়েন্টার শুরুতে ফেরত আনা যাতে ফাইল সেভ করা যায়

        if (current_usage_mb + file_length) > limit_in_mb:
            return jsonify({
                "status": "error", 
                "msg": f"❌ Upload Failed! This file ({round(file_length, 2)}MB) exceeds your limit. 🚨"
            }), 403

        log_activity("file:upload", f"Uploaded: {file.filename}")
        
        rel_path = request.form.get('path', '')
        target_dir = _safe_join(user_dir, rel_path)
        safe_name = os.path.basename(file.filename.replace('\\', '/'))
        if not target_dir or not safe_name:
            return jsonify({"status": "error", "msg": "Invalid path"}), 400
        if not os.path.exists(target_dir):
            os.makedirs(target_dir)
        file_path = _safe_join(target_dir, safe_name)
        if not file_path:
            return jsonify({"status": "error", "msg": "Invalid path"}), 400
        file_path = _unique_path(file_path)  # drag-drop upload kokhono overwrite na
        safe_name = os.path.basename(file_path)

        # Streamed save: 256KB chunks, quota enforced while writing, partial
        # file removed on overflow/error (never loads whole upload into RAM).
        import uuid as _uuid
        tmp_path = file_path + '.' + _uuid.uuid4().hex[:8] + '.part'
        written = 0
        try:
            file.stream.seek(0)
            with open(tmp_path, 'xb') as out:
                while True:
                    chunk = file.stream.read(256 * 1024)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > app.config['MAX_CONTENT_LENGTH'] or (current_usage_mb + written / (1024 * 1024)) > limit_in_mb:
                        out.close(); os.remove(tmp_path)
                        return jsonify({"status": "error", "msg": "Upload limit/quota exceeded — partial file deleted."}), 413
                    out.write(chunk)
            # re-check at commit time: race-e onno file eleo clobber na
            file_path = _unique_path(file_path)
            safe_name = os.path.basename(file_path)
            os.replace(tmp_path, file_path)
        except Exception:
            try:
                if os.path.exists(tmp_path): os.remove(tmp_path)
            except Exception:
                pass
            raise
        
        # --- [NEW] অটোমেটিক গিটহাব ব্যাকআপ অ্যাড করা হলো ---
        # এটি ব্যাকগ্রাউন্ডে কাজ করবে, তাই আপলোড স্পিড স্লো হবে না
        try:
            queue_github_backup(user, file.filename, file_path)
        except Exception as e:
            print(f"Queue Error: {e}")
        # -----------------------------------------------

        return jsonify({"status": "success", "msg": f"'{safe_name}' uploaded 🚀", "name": safe_name})




# --- সিকিউরিটি কি সেট করুন ---
ADMIN_SECRET_KEY = os.environ.get("ADMIN_SECRET_KEY", "").strip()

# --- নির্দিষ্ট ইউজার ডিলিট করার রুট ---
@app.route('/remove_user/<username>')
def remove_user(username):
    # URL query key must match ADMIN_SECRET_KEY from Railway Variables.
    if not _admin_ok():
        return jsonify({"status": "error", "msg": "Unauthorized! Wrong Admin Key. 😡"}), 403

    users = load_users()
    
    if username in users:
        # ১. ডাটাবেস (json) থেকে রিমুভ
        del users[username]
        save_users(users)
        
        # ২. ইউজারের ফোল্ডার ডিলিট করা
        user_path = os.path.join(USERS_ROOT, username)
        if os.path.exists(user_path):
            shutil.rmtree(user_path)
            
        return jsonify({"status": "success", "msg": f"User '{username}' and their files removed! 🗑️"})
    
    return jsonify({"status": "error", "msg": "User not found!"})


# --- সব ইউজার ডিলিট করার রুট ---
@app.route('/remove_all')
def remove_all_users():
    # URL query key must match ADMIN_SECRET_KEY from Railway Variables.
    if not _admin_ok():
        return jsonify({"status": "error", "msg": "Unauthorized Access! 🚫"}), 403

    try:
        # ১. ডাটাবেস রিসেট করা
        save_users({})
        
        # ২. ইউজার্স রুট ফোল্ডার ডিলিট করে আবার নতুন করে তৈরি করা
        if os.path.exists(USERS_ROOT):
            shutil.rmtree(USERS_ROOT)
        os.makedirs(USERS_ROOT)
        
        return jsonify({"status": "success", "msg": "All users and data have been wiped! 🧹"})
    except Exception as e:
        return jsonify({"status": "error", "msg": str(e)})


# --- সব পুরনো plaintext পাসওয়ার্ড একবারে hash-এ migrate ---
@app.route('/hash_passwords')
def hash_passwords():
    """`/hash_passwords?key=<ADMIN_SECRET_KEY>` — সব ইউজারের পাসওয়ার্ড hash করা হবে।"""
    if not _admin_ok():
        return jsonify({"status": "error", "msg": "Unauthorized! Set ADMIN_SECRET_KEY first. 😡"}), 403
    users = load_users(force=True)
    migrated = []
    for uname, data in users.items():
        if not _is_hashed(data.get('p')):
            data['p'] = _hash_pw(data.get('p') or '')
            migrated.append(uname)
    if migrated:
        save_users(users)
    return jsonify({"status": "success", "migrated": migrated,
                    "already_hashed": len(users) - len(migrated), "total_users": len(users)})







from flask import Flask, render_template_string, request, jsonify, session, redirect, url_for




# 🚀 Security & Database
ADMIN_SECRET_KEY = os.environ.get("ADMIN_SECRET_KEY", "").strip()
notifications_db = []

ADMIN_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Admin Panel | Developer X</title>
    <script src="/static/vendor/tailwind.js"></script>
    <link rel="stylesheet" href="/static/vendor/font-awesome.min.css">
    <style>
        
        body { 
            background-color: #05060b; 
            color: white; 
            font-family: 'Inter', sans-serif; 
            overflow: hidden;
            position: relative;
            height: 100vh;
            margin: 0;
        }

        /* 🌌 FAST MOVING STARFIELD 🚀 */
        .stars-container {
            position: fixed;
            top: 0;
            left: 0;
            width: 100%;
            height: 100%;
            z-index: -3;
            background: radial-gradient(ellipse at bottom, #1B2735 0%, #090A0F 100%);
        }

        .star {
            position: absolute;
            background: white;
            border-radius: 50%;
            opacity: 0.6;
            animation: twinkle var(--duration) infinite ease-in-out, 
                       moveStar var(--move-duration) linear infinite;
        }

        @keyframes twinkle {
            0%, 100% { opacity: 0.3; transform: scale(1); }
            50% { opacity: 1; transform: scale(1.3); }
        }

        @keyframes moveStar {
            from { transform: translateX(-10vw); }
            to { transform: translateX(110vw); }
        }

        /* Background Layers */
        .bg-container {
            position: fixed;
            top: 0;
            left: 0;
            width: 100%;
            height: 100%;
            z-index: -2;
        }

        .bg-grid {
            position: absolute;
            width: 200%;
            height: 200%;
            top: -50%;
            left: -50%;
            background-image: 
                linear-gradient(rgba(26, 79, 204, 0.08) 1px, transparent 1px),
                linear-gradient(90deg, rgba(26, 79, 204, 0.08) 1px, transparent 1px);
            background-size: 60px 60px;
            transform: perspective(1000px) rotateX(60deg);
            animation: grid-scroll 25s linear infinite;
        }

        @keyframes grid-scroll {
            0% { transform: perspective(1000px) rotateX(60deg) translateY(0); }
            100% { transform: perspective(1000px) rotateX(60deg) translateY(60px); }
        }

        .glow-orb {
            position: absolute;
            width: 800px;
            height: 800px;
            background: radial-gradient(circle, rgba(26, 79, 204, 0.15) 0%, transparent 75%);
            border-radius: 50%;
            filter: blur(100px);
            z-index: -1;
            animation: orb-drift 15s infinite alternate;
        }

        @keyframes orb-drift {
            0% { transform: translate(-30%, -30%); }
            100% { transform: translate(40%, 30%); }
        }

        .glass-panel { 
            background: rgba(13, 15, 23, 0.75); 
            border: 1px solid rgba(255, 255, 255, 0.08); 
            border-radius: 28px; 
            backdrop-filter: blur(25px);
            box-shadow: 0 30px 60px -15px rgba(0, 0, 0, 0.9);
        }

        .glow-btn {
            background: linear-gradient(135deg, #1a4fcc, #4483eb);
            position: relative;
            overflow: hidden;
            transition: all 0.4s cubic-bezier(0.175, 0.885, 0.32, 1.275);
            box-shadow: 0 0 25px rgba(26, 79, 204, 0.4);
        }

        .glow-btn:hover {
            box-shadow: 0 0 40px rgba(26, 79, 204, 0.7);
            transform: translateY(-4px) scale(1.03);
        }

        .neon-text {
            text-shadow: 0 0 20px rgba(26, 79, 204, 0.7);
            font-family: 'Orbitron', sans-serif;
            letter-spacing: 2px;
        }

        /* 🚨 Universal Pop-up Styling 🤬 */
        .status-popup {
            display: none;
            position: fixed;
            top: 20px;
            right: 20px;
            border: 1px solid rgba(255, 255, 255, 0.2);
            padding: 15px 25px;
            border-radius: 15px;
            z-index: 100;
            backdrop-filter: blur(10px);
            animation: slideIn 0.5s ease-out;
        }

        #errorPopup { 
            background: rgba(220, 38, 38, 0.9); 
            box-shadow: 0 10px 30px rgba(220, 38, 38, 0.4);
        }

        #successPopup { 
            background: rgba(16, 185, 129, 0.9); 
            box-shadow: 0 10px 30px rgba(16, 185, 129, 0.4);
        }

        @keyframes slideIn {
            from { transform: translateX(100%); opacity: 0; }
            to { transform: translateX(0); opacity: 1; }
        }
    
        /* Server visual fix: admin */
        body{background:radial-gradient(900px 500px at 10% -10%,rgba(37,99,235,.5),transparent 60%),radial-gradient(850px 500px at 96% 0%,rgba(168,85,247,.38),transparent 58%),linear-gradient(145deg,#0b1226,#070b18 55%,#140b28)!important;overflow-x:hidden}
        .glass,.card,.panel{background:linear-gradient(150deg,rgba(30,41,82,.80),rgba(15,23,42,.90),rgba(46,16,101,.72))!important;border-color:rgba(96,165,250,.30)!important;backdrop-filter:blur(14px)}
        @media(max-width:640px){body{padding:12px!important}}
</style>
</head>
<body class="flex items-center justify-center min-h-screen p-4">
    
    <div class="stars-container" id="starfield"></div>
    <div class="bg-container">
        <div class="bg-grid"></div>
        <div class="glow-orb"></div>
    </div>

    <div id="errorPopup" class="status-popup">
        <div class="flex items-center gap-3">
            <i class="fas fa-triangle-exclamation animate-bounce"></i>
            <div>
                <p class="text-xs font-black uppercase tracking-tighter">Invalid Key! </p>
                <p class="text-[10px] opacity-80">Access Denied. Try Again.</p>
            </div>
        </div>
    </div>

    <div id="successPopup" class="status-popup">
        <div class="flex items-center gap-3">
            <i class="fas fa-circle-check animate-pulse"></i>
            <div>
                <p class="text-xs font-black uppercase tracking-tighter">Verified! </p>
                <p class="text-[10px] opacity-80">Access Granted. Welcome Admin.</p>
            </div>
        </div>
    </div>

    {% if not logged_in %}
    <div class="glass-panel w-full max-w-sm p-10 shadow-2xl text-center border-t border-blue-400/20">
        <div class="mb-8">
            <div class="w-20 h-20 bg-blue-600/10 rounded-full flex items-center justify-center mx-auto border border-blue-500/30 shadow-[0_0_40px_rgba(26,79,204,0.4)] animate-pulse">
                <i class="fas fa-user-shield text-blue-400 text-3xl"></i>
            </div>
            <h2 class="text-2xl font-black mt-5 tracking-tight neon-text">VERIFY ACCOUNT</h2>
            <p class="text-[9px] text-blue-500/70 uppercase tracking-[5px] mt-2 font-black">Authorized Only</p>
        </div>
        
        <form id="loginForm" method="POST" action="/admin_login">
            <input type="password" id="adminKey" name="key" placeholder="SECURE KEY" required
                class="w-full bg-[#080a0f] border border-gray-800 rounded-2xl p-4 text-center text-sm outline-none text-white focus:border-blue-500 transition-all mb-6 tracking-widest shadow-inner">
            <button type="submit" class="glow-btn w-full py-4 rounded-2xl font-black text-xs uppercase tracking-[3px] text-white">Initialize Login</button>
        </form>
    </div>

    <script>
        window.onload = function() {
            const urlParams = new URLSearchParams(window.location.search);
            if (urlParams.has('error')) {
                showStatus('errorPopup');
            }
        };

        function showStatus(id) {
            const popup = document.getElementById(id);
            popup.style.display = 'block';
            setTimeout(() => { 
                popup.style.display = 'none';
                window.history.replaceState({}, document.title, window.location.pathname);
            }, 4000);
        }
    </script>
    
    {% else %}
    <div class="glass-panel w-full max-w-md p-8 shadow-2xl relative border-t border-blue-400/20">
        <a href="/admin_logout" class="absolute top-6 right-6 text-gray-500 hover:text-red-500 transition-all hover:rotate-180">
            <i class="fas fa-power-off text-lg"></i>
        </a>

        <div class="flex flex-col items-center mb-6 pb-6 border-b border-white/5">
            <div class="w-14 h-14 bg-gradient-to-tr from-blue-600 to-cyan-400 rounded-full flex items-center justify-center shadow-lg mb-3">
                <i class="fas fa-user-astronaut text-white text-xl"></i>
            </div>
            <div class="text-center">
                <p class="text-[9px] text-blue-500 uppercase tracking-[3px] font-bold">Authenticated Key</p>
                <h3 class="text-sm font-mono text-cyan-300 mt-1">{{ admin_key }}</h3>
            </div>
        </div>

        <div class="flex items-center gap-5 mb-8">
            <div class="w-16 h-16 bg-blue-600/20 rounded-2xl flex items-center justify-center shadow-[0_0_30px_rgba(26,79,204,0.3)] border border-blue-500/30">
                <i class="fas fa-signal text-blue-400 text-2xl animate-pulse"></i>
            </div>
            <div>
                <h2 class="text-xl font-black tracking-tight neon-text uppercase">Transmission</h2>
                <p class="text-[10px] text-green-400 font-bold uppercase tracking-widest flex items-center gap-2">
                    <span class="relative flex h-2 w-2">
                        <span class="animate-ping absolute inline-flex h-full w-full rounded-full bg-green-400 opacity-75"></span>
                        <span class="relative inline-flex rounded-full h-2 w-2 bg-green-500"></span>
                    </span> 
                    Admin Online
                </p>
            </div>
        </div>

        <div class="space-y-6">
            <textarea id="notifMsg" placeholder="Enter encrypted transmission data..." 
                class="w-full bg-[#080a0f] border border-gray-800 rounded-2xl p-6 text-sm outline-none h-44 resize-none text-white focus:border-blue-500 transition-all shadow-inner"></textarea>
            
            <button onclick="send()" class="glow-btn w-full py-4 rounded-2xl font-black text-xs uppercase tracking-[3px] flex items-center justify-center gap-3 text-white">
                <i class="fas fa-paper-plane"></i> Send Broadcast
            </button>
        </div>
        <p id="status" class="mt-6 text-center text-[10px] font-bold uppercase tracking-widest"></p>
    </div>


    <script>
        // Trigger Success Pop-up on Login Redirect
        window.onload = function() {
            const urlParams = new URLSearchParams(window.location.search);
            if (urlParams.has('login') && urlParams.get('login') === 'success') {
                const sPopup = document.getElementById('successPopup');
                sPopup.style.display = 'block';
                setTimeout(() => { 
                    sPopup.style.display = 'none';
                    window.history.replaceState({}, document.title, window.location.pathname);
                }, 4000);
            }
        };

        function send() {
            const msg = document.getElementById('notifMsg').value;
            const statusDiv = document.getElementById('status');
            if(!msg) { 
                statusDiv.className = "mt-6 text-center text-[10px] text-red-500 font-bold uppercase"; 
                statusDiv.innerText = "Error: Null Data "; 
                return; 
            }
            fetch(`/sendnotification?msg=${encodeURIComponent(msg)}&confirm=true`)
                .then(res => res.json())
                .then(data => {
                    if(data.status === "success") {
                        statusDiv.className = "mt-6 text-center text-[10px] text-green-400 font-bold uppercase";
                        statusDiv.innerText = " Success!";
                        document.getElementById('notifMsg').value = "";
                    }
                });
        }
    </script>
    {% endif %}

    <script>
        const starfield = document.getElementById('starfield');
        const starCount = 120; 
        for (let i = 0; i < starCount; i++) {
            const star = document.createElement('div');
            star.className = 'star';
            const size = Math.random() * 2 + 1 + 'px';
            const startTop = Math.random() * 100 + '%';
            const startLeft = Math.random() * 110 - 10 + '%'; 
            star.style.width = size;
            star.style.height = size;
            star.style.top = startTop;
            star.style.left = startLeft;
            star.style.setProperty('--duration', (Math.random() * 2 + 1) + 's');
            star.style.setProperty('--move-duration', (Math.random() * 8 + 4) + 's');
            starfield.appendChild(star);
        }
    </script>
</body>
</html>

"""

@app.route('/admin_login', methods=['POST'])
def admin_login():
    key = request.form.get('key')
    if ADMIN_SECRET_KEY and key == ADMIN_SECRET_KEY:
        session['admin_logged_in'] = True
        # Login success pop-up trigger korbe
        return redirect(url_for('send_notification', login='success'))
    
    return redirect(url_for('send_notification', error=1))


@app.route('/admin_logout')
def admin_logout():
    session.pop('admin_logged_in', None)
    return redirect(url_for('send_notification'))

# Initialize your DB if not already done
notifications_db = []

@app.route('/get_latest_notif')
def get_latest_notif():
    # Return the full list and specifically the last message text
    return jsonify({
        "all_msgs": notifications_db,
        "new_msg": notifications_db[-1]["text"] if notifications_db else None
    })

@app.route('/sendnotification', methods=['GET'])
def send_notification():
    msg = request.args.get('msg')
    
    # যদি শুধু পেজ লোড হয় (msg না থাকে)
    if not msg:
        return render_template_string(ADMIN_HTML, logged_in=session.get('admin_logged_in'), admin_key='••••••••')
    
    # অথরাইজেশন চেক
    if not session.get('admin_logged_in'):
        return jsonify({"status": "error", "message": "Unauthorized!"}), 403
    
    # নোটিফিকেশন সেভ করা
    import datetime # এটি নিশ্চিত করুন ফাইলের শুরুতে আছে
    notif_data = {"text": msg, "time": datetime.datetime.now().strftime("%I:%M %p")}
    notifications_db.append(notif_data)
    
    return jsonify({"status": "success", "msg": "Notification Broadcasted!"})


@app.route('/ban_user/<username>')
def ban_user(username):
    if not _admin_ok():
        return jsonify({"status": "error", "msg": "Unauthorized! 😡"}), 403

    users = load_users()
    if username in users:
        # ১. ডাটাবেসে ইউজার স্ট্যাটাস পরিবর্তন
        users[username]['status'] = 'suspended'
        save_users(users)

        # ২. ইউজারের চলমান প্রসেসগুলো (Running Bots/Scripts) অটোমেটিক স্টপ করা
        # running_processes ডিকশনারি থেকে ওই ইউজারের সব ফাইল খুঁজে বের করা হচ্ছে
        keys_to_stop = [k for k in running_processes.keys() if k.startswith(f"{username}_")]
        
        for k in keys_to_stop:
            try:
                pid = running_processes[k]
                # প্রসেস গ্রুপ সহ কিল করা হচ্ছে যাতে চাইল্ড প্রসেসও বন্ধ হয়
                try:
                    _kill_tree(pid)
                except:
                    pass
                
                # লিস্ট থেকে রিমুভ করা
                del running_processes[k]
                if k in file_start_times:
                    del file_start_times[k]
            except Exception as e:
                print(f"Error stopping process for banned user: {e}")

        # ৩. যদি ব্যান করা ইউজার বর্তমানে ব্রাউজারে লগইন থাকে, সেশন ক্লিয়ার করে দাও
        if session.get('username') == username:
            session.clear()

        return jsonify({
            "status": "success", 
            "msg": f"User '{username}' BANNED & all running processes STOPPED! 🚫"
        })
    
    return jsonify({"status": "error", "msg": "User not found!"})

    


@app.route('/activity.html')
def activity_log():
    if 'username' not in session: 
        return '<p class="p-5 text-red-500">Session expired. Please login.</p>', 401
    
    user = session['username']
    # activities ডাটা না থাকলে খালি লিস্ট পাঠানো হচ্ছে
    acts = user_activities.get(user, [])
    
    # render_template এ ডাটা পাস করা হচ্ছে
    return render_template('activity.html', activities=acts, user=user)

@app.route('/requirements.html')
def requirements_page():
    if 'username' not in session: 
        return '<p class="p-5 text-red-500">Login required.</p>', 401
    return render_template('requirements.html')

# --- [ADMIN] LOGOUT ALL USERS ---
@app.route('/logout_all')
def logout_all_users():
    # URL check: /logout_all?key=OWNER_XEROX89
    if not _admin_ok():
        return jsonify({"status": "error", "msg": "Unauthorized! Access Denied. 😡"}), 403

    try:
        # Changing the secret key instantly invalidates all existing browser sessions
        # Note: In a production environment, you'd save this to a file or env var
        # so it persists after a restart, but for this script, this works:
        app.secret_key = os.urandom(24).hex() 
        
        # Clear the admin's own session too
        session.clear()
        
        return jsonify({
            "status": "success", 
            "msg": "All active sessions have been terminated! 💥",
            "action": "Secret key rotated."
        })
    except Exception as e:
        return jsonify({"status": "error", "msg": str(e)})

import os
from flask import send_from_directory, abort

@app.route('/api/automation-preview')
def automation_preview():
    """Live screenshot preview: user folder-er automation_preview/latest.png"""
    if 'username' not in session:
        return _dx_live_placeholder('Login lagbe'), 401
    user_directory = os.path.abspath(get_user_path())
    for _name in ('latest.png', 'latest.jpg', 'latest.jpeg'):
        _p = _safe_join(user_directory, os.path.join('automation_preview', _name))
        resp = _dx_send_live_image(_p) if _p else None
        if resp:
            return resp
    return _dx_live_placeholder('Automation screenshot ekhono aseni')



@app.route('/api/process-input', methods=['POST'])
def api_process_input():
    """Log Terminal input box -> running process-er stdin (Windows console-er moto).

    input() / readline / set /p prompt-e answer dewar jonno. Shudhu nijer
    running process-ei jabe; line-ta nijer log-e '> input' hisebe echo hoy.
    """
    if 'username' not in session:
        return jsonify({"status": "error", "msg": "Unauthorized"}), 401
    data = request.get_json(silent=True) or {}
    filename = str(data.get('file') or data.get('name') or data.get('path') or '').strip().strip('/')
    line = data.get('input')
    if line is None:
        line = data.get('line') or ''
    line = str(line).rstrip('\r\n')
    if not filename:
        return jsonify({"status": "error", "msg": "file dao"}), 400
    if len(line) > 4000:
        return jsonify({"status": "error", "msg": "input onek boro (max 4000)"}), 400
    user = session['username']
    user_dir = get_user_path()
    if not _safe_join(user_dir, filename):
        return jsonify({"status": "error", "msg": "Invalid path"}), 400
    file_key = f"{user}_{filename}"
    proc = _bot_procs.get(file_key)
    if proc is None or proc.poll() is not None or not proc.stdin or proc.stdin.closed:
        return jsonify({"status": "error",
                        "msg": "Process cholche na / input neyar moto obosthay nai — abar Run chapুন"}), 409
    try:
        with _bot_stdin_lock:
            proc.stdin.write((line + "\n").encode('utf-8', errors='replace'))
            proc.stdin.flush()
    except (BrokenPipeError, OSError, ValueError):
        return jsonify({"status": "error", "msg": "Process input nite parlo na (stdin bondho)"}), 409
    _append_bot_log(user_dir, filename, f"> {line}\n")
    return jsonify({"status": "success", "msg": "input pathano hoyeche"})



# ═══════════ TUNNEL MANAGER (Cloudflare / localtunnel / serveo / localhost.run / bore / ngrok) ═══════════
# Default OFF. Website port expose korar jonno; panel port expose korte alada confirm lage.
# Public URL pele link jana jekeu dhukte parbe — UI-te warning dekhano hoy.
_tunnels = {}          # (user, provider, port) -> dict(proc, url, logs[], started, provider, port)
_tunnels_lock = threading.Lock()
_TUNNEL_URL_RES = [
    re.compile(r'https://[a-z0-9][a-z0-9-]*\.trycloudflare\.com'),
    re.compile(r'https://[a-z0-9-]+\.loca\.lt'),
    re.compile(r'https://[a-z0-9-]+\.serveo\.net'),
    re.compile(r'https://[a-z0-9-]+\.lhr\.life'),
    re.compile(r'https://[a-z0-9-]+\.ngrok[-\w]*\.(?:app|dev|io)'),
    re.compile(r'bore\.pub:\d+'),
]

def _tunnel_providers():
    """Provider list + binary ache kina + token lagbe kina (secret value kokhono na)."""
    return [
        {'id': 'cloudflare', 'name': 'Cloudflare Quick Tunnel', 'token': False,
         'installed': bool(shutil.which('cloudflared')),
         'note': 'Account/token lage na · random trycloudflare URL · protibar notun URL · 200 in-flight limit · SSE chole na'},
        {'id': 'localtunnel', 'name': 'localtunnel (loca.lt)', 'token': False,
         'installed': bool(shutil.which('npx') or shutil.which('lt')),
         'note': 'Account lage na · visitor-ke tunnel password (public IP) chaibe · majhe majhe slow'},
        {'id': 'serveo', 'name': 'Serveo (SSH)', 'token': False,
         'installed': bool(shutil.which('ssh')),
         'note': 'Account/install lage na, SSH diye · serveo.net URL'},
        {'id': 'localhostrun', 'name': 'localhost.run (SSH)', 'token': False,
         'installed': bool(shutil.which('ssh')),
         'note': 'Account lage na free-te · lhr.life URL · URL majhe majhe bodlay'},
        {'id': 'bore', 'name': 'bore.pub (TCP)', 'token': False,
         'installed': bool(shutil.which('bore')),
         'note': 'Account lage na · HTTP URL na, bore.pub:port TCP address · khub halka (2.7MB)'},
        {'id': 'ngrok', 'name': 'ngrok', 'token': True,
         'installed': bool(shutil.which('ngrok')),
         'token_set': bool(os.environ.get('NGROK_AUTHTOKEN', '').strip()),
         'note': 'Account + authtoken lagbei (token chara chole na) · Render Environment-e NGROK_AUTHTOKEN set koro, chat-e dio na'},
    ]

def _parse_local_url(raw, fallback_port=None):
    """Jekono local URL parse: http://localhost:3000/path, 127.0.0.1:8000.
    Shudhu local/private host allow — public site tunnel kora jabe na."""
    raw = str(raw or '').strip()
    if not raw:
        if fallback_port:
            raw = f'http://127.0.0.1:{fallback_port}'
        else:
            return None, 'Local URL dao, jemon http://localhost:3000'
    if '://' not in raw:
        raw = 'http://' + raw
    try:
        from urllib.parse import urlparse
        u = urlparse(raw)
        scheme = (u.scheme or 'http').lower()
        host = (u.hostname or '').lower()
        port = u.port or (443 if scheme == 'https' else 80)
    except Exception:
        return None, 'Local URL ta thik na — jemon http://localhost:3000/path dao'
    if scheme not in ('http', 'https'):
        return None, 'Shudhu http/https local URL cholbe'
    if u.username or u.password:
        return None, 'URL-e username/password rekho na'
    local = host in ('localhost', '127.0.0.1', '::1', '0.0.0.0') or host.endswith('.local')
    if not local:
        try:
            import ipaddress
            ip = ipaddress.ip_address(host)
            local = ip.is_private or ip.is_loopback
        except Exception:
            local = False
    if not local:
        return None, 'Shudhu local/private URL tunnel hobe (localhost, 127.0.0.1, 192.168.x.x) — public website na'
    if port < 1 or port > 65535:
        return None, 'Port 1–65535 er moddhe dao'
    path = u.path or '/'
    if u.query:
        path += '?' + u.query
    target = f'{scheme}://{host}:{port}{path}'
    return {'scheme': scheme, 'host': host, 'port': port, 'path': path, 'target': target}, None

def _tunnel_cmd(provider, port, host='127.0.0.1', scheme='http'):
    if provider == 'cloudflare':
        return ['cloudflared', 'tunnel', '--no-autoupdate', '--url', f'{scheme}://{host}:{port}']
    if provider == 'localtunnel':
        if shutil.which('lt'):
            return ['lt', '--port', str(port), '--local-host', host]
        return ['npx', '--yes', 'localtunnel', '--port', str(port), '--local-host', host]
    if provider == 'serveo':
        return ['ssh', '-o', 'StrictHostKeyChecking=no', '-o', 'UserKnownHostsFile=/dev/null',
                '-o', 'ServerAliveInterval=30', '-o', 'ExitOnForwardFailure=yes',
                '-R', f'80:{host}:{port}', 'serveo.net']
    if provider == 'localhostrun':
        return ['ssh', '-o', 'StrictHostKeyChecking=no', '-o', 'UserKnownHostsFile=/dev/null',
                '-o', 'ServerAliveInterval=30', '-o', 'ExitOnForwardFailure=yes',
                '-R', f'80:{host}:{port}', 'nokey@localhost.run']
    if provider == 'bore':
        return ['bore', 'local', str(port), '--to', 'bore.pub', '--local-host', host]
    if provider == 'ngrok':
        return ['ngrok', 'http', f'{host}:{port}', '--log', 'stdout']
    return None

def _tunnel_reader(key, proc):
    try:
        for raw in proc.stdout:
            line = raw.decode('utf-8', errors='replace').rstrip()
            if not line:
                continue
            with _tunnels_lock:
                t = _tunnels.get(key)
                if not t or t['proc'] is not proc:
                    return
                t['logs'] = (t['logs'] + [line])[-60:]   # log cap: RAM halka
                if not t['url']:
                    for rx in _TUNNEL_URL_RES:
                        m = rx.search(line)
                        if m and 'api.trycloudflare' not in m.group(0):
                            t['url'] = m.group(0)
                            t['status'] = 'running'
                            break
    except Exception:
        pass
    with _tunnels_lock:
        t = _tunnels.get(key)
        if t and t['proc'] is proc and t['status'] != 'stopped':
            t['status'] = 'exited'
            t['logs'] = (t['logs'] + [f"[tunnel sesh, exit={proc.poll()}]"])[-60:]

def _tunnel_public(t):
    path = t.get('path') or '/'
    fwd = ''
    if t['url']:
        # HTTP provider-e path public URL-e jog hoy; bore TCP bole root-only
        fwd = t['url'] if t['provider'] == 'bore' else t['url'].rstrip('/') + (path if path != '/' else '')
    return {'provider': t['provider'], 'port': t['port'], 'url': t['url'],
            'target': t.get('target', ''), 'host': t.get('host', '127.0.0.1'),
            'path': path, 'forwarded_url': fwd,
            'path_note': 'bore TCP — path nai, root address' if t['provider'] == 'bore' else 'path shoho forward hobe',
            'status': t['status'], 'started': t['started'],
            'pid': t['proc'].pid if t['proc'] else None,
            'logs': t['logs'][-25:]}

@app.route('/api/tunnels')
def api_tunnels():
    if 'username' not in session:
        return jsonify({"status": "error", "msg": "Unauthorized"}), 401
    user = session['username']
    with _tunnels_lock:
        mine = [_tunnel_public(t) for k, t in _tunnels.items() if k[0] == user]
    return jsonify({"status": "success", "providers": _tunnel_providers(),
                    "tunnels": mine,
                    "panel_port": int(os.environ.get("PORT", 15029))})

@app.route('/api/tunnels/start', methods=['POST'])
def api_tunnel_start():
    if 'username' not in session:
        return jsonify({"status": "error", "msg": "Unauthorized"}), 401
    data = request.get_json(silent=True) or {}
    provider = str(data.get('provider') or 'cloudflare').strip().lower()
    parsed, perr = _parse_local_url(data.get('local_url') or data.get('target'), data.get('port'))
    if perr:
        return jsonify({"status": "error", "msg": perr}), 400
    port, host, scheme, path, target = parsed['port'], parsed['host'], parsed['scheme'], parsed['path'], parsed['target']
    panel_port = int(os.environ.get("PORT", 15029))
    if port == panel_port and host in ('localhost', '127.0.0.1', '::1', '0.0.0.0') and not data.get('confirm_panel'):
        return jsonify({"status": "error", "need_confirm": True,
                        "msg": "Eta panel-er nijer port! Public URL pele link jana jekeu login page dekhbe. Sure hole confirm kore abar Start dao."}), 400
    prov = {p['id']: p for p in _tunnel_providers()}.get(provider)
    if not prov:
        return jsonify({"status": "error", "msg": "Unknown tunnel provider"}), 400
    if provider == 'ngrok' and not prov.get('token_set'):
        return jsonify({"status": "error",
                        "msg": "ngrok token chara chole na. Render Environment-e NGROK_AUTHTOKEN set koro (chat-e dio na), tarpor abar try koro."}), 400
    if not prov['installed']:
        return jsonify({"status": "error",
                        "msg": f"{prov['name']} binary server-e nai — Docker image-e add kore redeploy lagbe."}), 400
    user = session['username']
    key = (user, provider, port, host)
    with _tunnels_lock:
        old = _tunnels.get(key)
        if old and old['proc'] and old['proc'].poll() is None:
            return jsonify({"status": "success", "msg": "Tunnel already cholche",
                            "tunnel": _tunnel_public(old)})
    env = _clean_env()
    if provider == 'ngrok':
        env['NGROK_AUTHTOKEN'] = os.environ.get('NGROK_AUTHTOKEN', '')
    try:
        proc = subprocess.Popen(_tunnel_cmd(provider, port, host, scheme), stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                env=env, cwd=get_user_path(),
                                start_new_session=(os.name != 'nt'))
    except Exception as e:
        return jsonify({"status": "error", "msg": f"Tunnel start hoyni: {e}"}), 500
    t = {'proc': proc, 'url': '', 'logs': [f"▶ {prov['name']} → {target} forward start hocche…"],
         'status': 'starting', 'started': int(time.time()), 'provider': provider, 'port': port,
         'host': host, 'scheme': scheme, 'path': path, 'target': target}
    with _tunnels_lock:
        _tunnels[key] = t
    threading.Thread(target=_tunnel_reader, args=(key, proc), daemon=True).start()
    # URL asha porjonto halka wait (max ~12s), na ele UI poll kore pabe
    for _ in range(24):
        if t['url'] or proc.poll() is not None:
            break
        time.sleep(0.5)
    if proc.poll() is not None and not t['url']:
        t['status'] = 'exited'
    return jsonify({"status": "success", "tunnel": _tunnel_public(t)})

@app.route('/api/tunnels/stop', methods=['POST'])
def api_tunnel_stop():
    if 'username' not in session:
        return jsonify({"status": "error", "msg": "Unauthorized"}), 401
    data = request.get_json(silent=True) or {}
    provider = str(data.get('provider') or '').strip().lower()
    try:
        port = int(data.get('port') or 0)
    except Exception:
        port = 0
    parsed, _ = _parse_local_url(data.get('local_url') or data.get('target'), port or None)
    host = parsed['host'] if parsed else '127.0.0.1'
    if parsed:
        port = parsed['port']
    key = (session['username'], provider, port, host)
    with _tunnels_lock:
        t = _tunnels.get(key)
        if not t:  # purono key / host mismatch hole provider+port diye khujo
            t = next((v for k, v in _tunnels.items()
                      if k[0] == session['username'] and k[1] == provider and k[2] == port), None)
    if not t:
        return jsonify({"status": "error", "msg": "Tunnel paoa jayni"}), 404
    proc = t['proc']
    t['status'] = 'stopped'
    try:
        if proc and proc.poll() is None:
            if os.name != 'nt':
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            else:
                proc.terminate()
            try:
                proc.wait(timeout=5)
            except Exception:
                proc.kill()
    except Exception:
        pass
    t['logs'] = (t['logs'] + ["⛔ Tunnel bondho kora hoyeche — public URL ekhon ar kaj korbe na."])[-60:]
    t['url'] = ''
    return jsonify({"status": "success", "tunnel": _tunnel_public(t)})


@app.route('/api/copy-move', methods=['POST'])
def api_copy_move():
    """Explorer copy/cut/paste + recycle bin move. paths[] -> dest folder, mode copy|cut."""
    if 'username' not in session:
        return jsonify({"status": "error", "msg": "Unauthorized"}), 401
    data = request.get_json(silent=True) or {}
    paths = data.get('paths') or []
    dest = (data.get('dest') or '').strip('/')
    mode = data.get('mode') if data.get('mode') in ('copy', 'cut') else 'copy'
    base = os.path.abspath(get_user_path())
    dest_abs = _safe_join(base, dest) if dest else base
    if not dest_abs:
        return jsonify({"status": "error", "msg": "Invalid destination"}), 400
    os.makedirs(dest_abs, exist_ok=True)
    done, errors = [], []
    # bulk: exact duplicate + ancestor-covered child bad (cut-e child missing error na)
    _seen = []
    for _r in paths:
        _r = str(_r).strip('/')
        if _r and _r not in _seen and not any(_r.startswith(s + '/') for s in _seen):
            _seen.append(_r)
    for rel in _seen:
        src = _safe_join(base, str(rel).strip('/'))
        if not src or not os.path.lexists(src):
            errors.append(str(rel)); continue
        if os.path.isdir(src):
            _src_r, _dst_r = os.path.realpath(src), os.path.realpath(dest_abs)
            if _dst_r == _src_r or _dst_r.startswith(_src_r + os.sep):
                errors.append(str(rel) + ' (folder nijer vitore paste hobe na)'); continue
        name = os.path.basename(src.rstrip('/'))
        target = os.path.join(dest_abs, name)
        if os.path.abspath(target) == os.path.abspath(src):
            if mode == 'cut':
                done.append(name); continue
            stem, ext = os.path.splitext(name); target = os.path.join(dest_abs, stem + ' - Copy' + ext)
        target = _unique_path(target)  # broken symlink-o clobber/write-through na
        try:
            if mode == 'cut':
                shutil.move(src, target)
            elif os.path.isdir(src):
                shutil.copytree(src, target)
            else:
                shutil.copy2(src, target)
            done.append(os.path.basename(target))
        except Exception as e:
            errors.append(f"{rel}: {e}")
    if done:
        return jsonify({"status": "success", "msg": f"{mode} done: {', '.join(done)}" + (f" | failed: {errors}" if errors else "")})
    return jsonify({"status": "error", "msg": "Kichu paste hoyni: " + '; '.join(errors)}), 400

@app.route('/api/properties')
def api_properties():
    if 'username' not in session:
        return jsonify({"status": "error", "msg": "Unauthorized"}), 401
    base = os.path.abspath(get_user_path())
    rel = (request.args.get('path') or '').strip('/')
    target = _safe_join(base, rel) if rel else base
    if not target or not os.path.exists(target):
        return jsonify({"status": "error", "msg": "Not found"}), 404
    is_dir = os.path.isdir(target); total = 0; files = 0; folders = 0
    if is_dir:
        for root, dirs, names in os.walk(target):
            folders += len(dirs)
            for nm in names:
                files += 1
                try: total += os.path.getsize(os.path.join(root, nm))
                except Exception: pass
    else:
        total = os.path.getsize(target); files = 1
    st = os.stat(target)
    return jsonify({"status": "success", "name": os.path.basename(target) or 'Home', "path": rel or '/',
                    "type": "Folder" if is_dir else (os.path.splitext(target)[1].lstrip('.').upper() or 'File') + ' file',
                    "is_dir": is_dir, "size": total, "files": files, "folders": folders,
                    "modified": datetime.fromtimestamp(st.st_mtime).strftime('%Y-%m-%d %H:%M:%S')})

@app.route('/site-preview/<int:port>', methods=['GET','POST','PUT','PATCH','DELETE','HEAD','OPTIONS'])
@app.route('/site-preview/<int:port>/', defaults={'subpath': ''}, methods=['GET','POST','PUT','PATCH','DELETE','HEAD','OPTIONS'])
@app.route('/site-preview/<int:port>/<path:subpath>', methods=['GET','POST','PUT','PATCH','DELETE','HEAD','OPTIONS'])
def site_preview(port, subpath=''):
    """Authenticated reverse proxy: user website (127.0.0.1:port on server) -> new browser tab.
    Render-e user site localhost-e chole, bahir theke direct khola jay na — tai panel
    login session diye proxy kore /site-preview/<port>/ URL-e dekhano hoy."""
    if 'username' not in session:
        return "Unauthorized! Login first", 401
    panel_port = int(os.environ.get("PORT", 15029))
    if port < 1024 or port > 65535 or port == panel_port:
        return "Invalid port", 400
    if request.headers.get('Upgrade'):
        return "WebSocket proxy supported na — HTTP page/API cholbe, live socket (Socket.IO/HMR) cholbe na.", 501
    import http.client
    from flask import Response
    path = '/' + subpath
    if request.query_string:
        path += '?' + request.query_string.decode('utf-8', 'ignore')
    skip_req = {'host','connection','content-length','cookie','accept-encoding','transfer-encoding','keep-alive','proxy-connection','te','trailer','upgrade'}
    headers = {k: v for k, v in request.headers.items() if k.lower() not in skip_req}
    headers['Host'] = f'127.0.0.1:{port}'
    headers['X-Forwarded-For'] = request.remote_addr or ''
    headers['X-Forwarded-Proto'] = request.scheme
    headers['X-Forwarded-Prefix'] = f'/site-preview/{port}'
    body = request.get_data() or None
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=15)
    try:
        conn.request(request.method, path, body=body, headers=headers)
        up = conn.getresponse()
        data = up.read()
    except Exception as e:
        return (f"<html><body style='font-family:sans-serif;background:#0b1120;color:#e2e8f0;padding:40px'>"
                f"<h2>Website ekhono ready na (port {port})</h2><p>Bot/website ta run ache kina log terminal-e dekho. "
                f"Server start hole ei page refresh koro.</p><p style='color:#94a3b8'>{type(e).__name__}: {e}</p></body></html>"), 502
    finally:
        try: conn.close()
        except Exception: pass
    skip_resp = {'connection','content-length','transfer-encoding','keep-alive','content-encoding','te','trailer','upgrade','proxy-authenticate','proxy-authorization'}
    resp_headers = []
    prefix = f'/site-preview/{port}'
    for k, v in up.getheaders():
        lk = k.lower()
        if lk in skip_resp:
            continue
        if lk == 'location':
            v = re.sub(r'^https?://(localhost|127\.0\.0\.1|0\.0\.0\.0)(:\d+)?', prefix, v)
            if v.startswith('/') and not v.startswith(prefix + '/') and v != prefix:
                v = prefix + v
        if lk == 'set-cookie':
            v = re.sub(r';\s*Domain=[^;]+', '', v, flags=re.I)
            v = re.sub(r'(;\s*Path=)/', r'\1' + prefix + '/', v, flags=re.I)
        resp_headers.append((k, v))
    ctype = up.getheader('Content-Type') or ''
    if 'text/html' in ctype and data:
        try:
            html = data.decode('utf-8', 'ignore')
            html = re.sub(r'((?:href|src|action)\s*=\s*["\'])/(?!/|site-preview/)', r'\1' + prefix + '/', html, flags=re.I)
            html = re.sub(r'https?://(localhost|127\.0\.0\.1|0\.0\.0\.0):' + str(port), prefix, html)
            data = html.encode('utf-8')
        except Exception:
            pass
    return Response(data, status=up.status, headers=resp_headers)

@app.route('/preview/<path:filename>')
def preview_file(filename):
    """Inline preview (image/pdf/audio/video) — download na kore browser-e dekha"""
    if 'username' not in session:
        return "Unauthorized! Login first ", 401
    user_directory = os.path.abspath(get_user_path())
    safe_filename = filename.lstrip('/')
    file_full_path = _safe_join(user_directory, safe_filename)
    if not file_full_path:
        return "Invalid path", 400
    if os.path.exists(file_full_path) and os.path.isfile(file_full_path):
        resp = send_from_directory(user_directory, safe_filename, as_attachment=False, conditional=True)
        resp.headers['Cache-Control'] = 'private, max-age=60'
        resp.headers['X-Content-Type-Options'] = 'nosniff'
        return resp
    return "File Not Found! ", 404

@app.route('/download/<path:filename>')
def download_file(filename):
    if 'username' not in session:
        return "Unauthorized! Login first ", 401
    
    # User-er specific folder path neya hocche
    user_directory = os.path.abspath(get_user_path())
    
    # Path safe korar jonno (shuru te slash thakle remove kora)
    safe_filename = filename.lstrip('/')
    
    # Full path check korar jonno
    file_full_path = _safe_join(user_directory, safe_filename)
    if not file_full_path:
        return "Invalid path", 400
    
    # Debug: jodi error hoy console-e path dekhte parbe
    if os.path.exists(file_full_path) and os.path.isfile(file_full_path):
        return send_from_directory(user_directory, safe_filename, as_attachment=True)
    else:
        print(f"DEBUG: File not found at {file_full_path}")
        return "File Not Found! ", 404

import os
import subprocess
import shutil
from flask import request, jsonify, session

@app.route('/github_deploy', methods=['POST'])
def github_deploy():
    if 'username' not in session:
        return jsonify({"status": "error", "msg": "Login Not Found Login Fast"}), 401

    try:
        data = request.get_json()
        repo_url = data.get('repo_url')
        token = data.get('token')
        
        # Tomar existing function get_user_path() use korchi
        user_dir = get_user_path() 
        
        if not repo_url:
            return jsonify({"status": "error", "msg": "GitHub URL? "}), 400

        # Private Repo hole URL modify kora
        if token and "github.com" in repo_url:
            repo_url = repo_url.replace("https://", f"https://{token}@")

        # Temporary folder clone hoba jate user file safe thake
        temp_dir = os.path.join(user_dir, "temp_git_clone")
        if os.path.exists(temp_dir):
            shutil.rmtree(temp_dir)

        # Activity Log (tomar tracker logic)
        log_activity("github:deploy", f"Cloning repo into folder")

        process = subprocess.run(
            ["git", "clone", repo_url, temp_dir], 
            capture_output=True, text=True,
            **_detached_kwargs()
        )

        if process.returncode == 0:
            # Temp folder theke shob user-er main folder-e niye asha
            for item in os.listdir(temp_dir):
                # .git folder skip kora jate conflict na hoy
                if item == ".git": continue 
                
                source = os.path.join(temp_dir, item)
                destination = os.path.join(user_dir, item)
                
                if os.path.isdir(source):
                    if os.path.exists(destination): shutil.rmtree(destination)
                    shutil.copytree(source, destination)
                else:
                    shutil.copy2(source, destination)
            
            # Temp folder clean up
            shutil.rmtree(temp_dir)
            return jsonify({"status": "success", "msg": "GitHub files saved to your folder! ⚡"})
        else:
            return jsonify({"status": "error", "msg": f"Git Error: {process.stderr}"})

    except Exception as e:
        return jsonify({"status": "error", "msg": str(e)})

# --- [USER] CHANGE USERNAME & PASSWORD ---
# --- [USER] CHANGE USERNAME & PASSWORD (FIXED LOGIC) ---
import os
import requests
import base64
from flask import jsonify, session, request

# আপনার GitHub কনফিগ (এগুলো আপনার কোডের উপরে ডিফাইন করা থাকতে হবে)

GITHUB_FILE_PATH = "users.json" # আপনার ফাইলের পাথ

def update_github_file(content_dict, message):
    """GitHub-এর ফাইলটি সরাসরি এডিট করার ফাংশন"""
    url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{GITHUB_FILE_PATH}"
    headers = {"Authorization": f"token {GITHUB_TOKEN}"}
    
    # ১. ফাইলের বর্তমান SHA গেট করা (এডিট করার জন্য SHA লাগে)
    r = requests.get(url, headers=headers)
    if r.status_code == 200:
        sha = r.json()['sha']
        
        # ২. নতুন কন্টেন্ট এনকোড করা
        import json
        updated_content = json.dumps(content_dict, indent=4)
        encoded_content = base64.b64encode(updated_content.encode()).decode()
        
        # ৩. GitHub-এ পুশ (Update) করা
        data = {
            "message": message,
            "content": encoded_content,
            "sha": sha
        }
        requests.put(url, headers=headers, json=data)

@app.route('/update_profile', methods=['POST'])
def update_profile():
    if 'username' not in session:
        return jsonify({"status": "error", "msg": "Login first!"}), 401

    data = request.get_json()
    new_username = data.get('username', '').strip()
    new_password = data.get('password', '').strip()
    
    current_user = session['username']
    users = load_users()

    try:
        change_made = False
        if new_password:
            users[current_user]['p'] = _hash_pw(new_password)
            change_made = True

        if new_username and new_username != current_user:
            if new_username in users:
                return jsonify({"status": "error", "msg": "Username already exists!"})
            
            users[new_username] = users.pop(current_user)
            # ফোল্ডার রিনেম লজিক...
            old_path = os.path.join(USERS_ROOT, current_user)
            new_path = os.path.join(USERS_ROOT, new_username)
            if os.path.exists(old_path):
                os.rename(old_path, new_path)
            
            session['username'] = new_username
            current_user = new_username
            change_made = True

        if change_made:
            save_users(users)
            # নতুন ফাংশন কল
            sync_to_githubv2(users, f"Profile updated for {current_user}")
            return jsonify({"status": "success", "msg": "Pʀᴏꜰɪʟᴇ Uᴩᴅᴀᴛᴇᴅ! ⚡"})
            
    except Exception as e:
        return jsonify({"status": "error", "msg": str(e)})


@app.route('/terms')
def terms():
    return render_template('terms.html')

@app.route('/privacy')
def privacy():
    return render_template('privacy.html')

import os
import re
import json
import subprocess
import requests
from flask import request, jsonify, session, Response, stream_with_context



import requests
import subprocess
import os
import re
import time

# 🤬 Your API credentials


def ai_fix_code(code: str, error_msg: str) -> str:
    """
    Calls OpenRouter AI to fix a full Python script that caused an error.
    Returns the corrected full code as a string, or None if AI fails.
    """
    try:
        headers = {
            "Authorization": f"Bearer {OPENROUTER_API_KEY}",
            "Content-Type": "application/json"
        }

        system_prompt = (
            "You are a Python expert. I will give you **full Python code** that caused an error. "
            "Your task is to fix the code so it runs correctly. "
            "Always return the **full fixed code**, without any explanations or extra text."
        )

        user_prompt = (
            f"Original code:\n{code}\n\n"
            f"Error encountered:\n{error_msg}\n\n"
            "Return the corrected full code only."
        )

        payload = {
            "model": AI_MODEL,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            "stream": False
        }

        response = requests.post(API_URL, headers=headers, json=payload, timeout=60)
        if response.status_code != 200:
            print(f"AI API Error {response.status_code}: {response.text}")
            return None

        result = response.json()
        choices = result.get("choices", [])
        if not choices:
            print("No choices returned by AI")
            return None

        fixed_code = choices[0].get("message", {}).get("content", "")

        # Remove ``` or ```python if AI adds code block
        if fixed_code.startswith("```"):
            lines = fixed_code.splitlines()
            if len(lines) > 2:
                fixed_code = "\n".join(lines[1:-1])
            else:
                fixed_code = lines[1] if len(lines) > 1 else ""

        return fixed_code.strip() if fixed_code else None

    except Exception as e:
        print(f"AI fixer error: {e}")
        return None



        
# Global dictionary to track start times
file_start_times = {}  # { "username_filename": start_timestamp }

def run_python_file_stream(file_path, username=None, auto_fix=True, background=False):
    import time, subprocess, os, re, threading

    env = os.environ.copy()    
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    if username:    
        lib_path = os.path.join(USERS_ROOT, username, 'lib_env')    
        if os.path.exists(lib_path):    
            env["PYTHONPATH"] = lib_path + os.pathsep + env.get("PYTHONPATH", "")    

    file_key = f"{username}_{os.path.basename(file_path)}"  

    def _run():    
        file_start_times[file_key] = time.time()  
        try:  
            process = subprocess.Popen(    
                [PY_CMD, file_path],   
                **_detached_kwargs(),    
                stdout=subprocess.PIPE,    
                stderr=subprocess.STDOUT,    
                env=env,    
                text=True,    
                bufsize=1    
            )    
            for line in process.stdout:    
                yield line.rstrip()    
            process.wait()    
            yield f"\n✔️ Script finished with exit code {process.returncode}"    
            return process.returncode
        finally:  
            if file_key in file_start_times:  
                del file_start_times[file_key]  

    def _install_module(module_name):    
        target_lib_dir = os.path.join(USERS_ROOT, username, 'lib_env') if username else None    
        if target_lib_dir:    
            os.makedirs(target_lib_dir, exist_ok=True)    
        cmd = ["pip", "install", module_name, "--no-cache-dir"]    
        if target_lib_dir:    
            cmd += ["--target", target_lib_dir]    
        yield f"\n📦 Installing missing module `{module_name}`..."    
        try:    
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, **(_detached_kwargs()))    
            for line in proc.stdout:    
                yield line.rstrip()    
            proc.wait()    
            if proc.returncode == 0:    
                yield f"✔️ Module `{module_name}` installed successfully!"    
            else:    
                yield f"❌ Failed to install module `{module_name}`"    
        except Exception as e:    
            yield f"❌ Pip install error: {str(e)}"    

    def _main_loop():    
        run_attempt = 0    
        while True:    
            run_attempt += 1    
            yield f"\n🎉 Running `{os.path.basename(file_path)}` (Attempt {run_attempt})...\n"    
            output = ""
            for line in _run():    
                yield line    
                output += line + "\n"    

            # Check exit code
            exit_code = int(output.strip().split("exit code")[-1].strip()) if "exit code" in output else 0    

            # Auto-install missing modules
            mod_match = re.search(r"ModuleNotFoundError: No module named ['\"]([a-zA-Z0-9_\-]+)['\"]", output)    
            if mod_match:    
                missing_module = mod_match.group(1)    
                for line in _install_module(missing_module):    
                    yield line    
                time.sleep(1)    
                continue  # rerun after install

            # Auto-fix errors
            if auto_fix and exit_code != 0:    
                traceback_lines = [l for l in output.splitlines() if "Traceback" in l or "Error" in l]    
                error_msg = "\n".join(traceback_lines)    
                yield f"\n⚠️ Detected error:{error_msg}"    

                with open(file_path, 'r', encoding='utf-8') as f:    
                    code = f.read()    

                fixed_code = ai_fix_code(code, error_msg)    
                if fixed_code:    
                    with open(file_path, 'w', encoding='utf-8') as f:    
                        f.write(fixed_code)    
                    yield f"\n💾 Fixed code saved. Restarting `{os.path.basename(file_path)}`..."    
                    time.sleep(1)    
                    continue    
                else:    
                    yield "\n\n❌ AI could not fix the script automatically."    
                    break    

            break  # finished successfully or cannot fix

    if background:
        def background_runner():
            for _ in _main_loop():
                pass  # discard output in background
        thread = threading.Thread(target=background_runner, daemon=True)
        thread.start()
        yield f"\n🏃‍♂️ `{os.path.basename(file_path)}` is running in the background..."
    else:
        for line in _main_loop():
            yield line
            
@app.route('/api/ai-assistant', methods=['POST'])
def ai_assistant_live():
    data = request.get_json() or {}
    prompt = data.get('prompt', '').strip()
    filename = data.get('current_file', 'main.py')
    username = session.get('username', '')

    if not prompt:
        return jsonify({"status": "error", "msg": "Prompt blank!"}), 400

    # --- Detect run command first ---
    if prompt.lower() in ["r", "run"]:
        intent_mode = "run"
    else:
        # Intent detection
        intent_mode = "code" if any(x in prompt.lower() for x in [
            "fix", "error", "problem", "no module named",
            "modulenotfounderror", filename, "code", "bug", "script", "optimize"
        ]) else "chat"

    file_path = os.path.join(USERS_ROOT, username, filename) if username else os.path.join(BASE_DIR, filename)

    # --- Automatic pip install engine ---
    missing_module = None
    if username and intent_mode != "run":
        # (Existing pip/module detection code here)
        if "no module named" in prompt.lower() or "modulenotfounderror" in prompt.lower():
            match_err = re.search(r"no module named ['\"`‘“]?([a-zA-Z0-9\-_]+)['\"`’”]?", prompt, re.IGNORECASE)
            if match_err:
                missing_module = match_err.group(1).strip()
            else:
                words = prompt.split()
                if words:
                    missing_module = words[-1].replace("'", "").replace('"', '').replace('`', '').strip()
        if not missing_module and "pip install" in prompt.lower():
            match_pip = re.search(r"pip\s+install\s+([a-zA-Z0-9\-_]+)", prompt, re.IGNORECASE)
            if match_pip:
                missing_module = match_pip.group(1).strip()
        if not missing_module and any(k in prompt.lower() for k in ["library", "module", "install", "beautifulsoup"]):
            match_bracket = re.search(r"\(([a-zA-Z0-9\-_]+)\)", prompt)
            if match_bracket:
                missing_module = match_bracket.group(1).strip()
            else:
                match_cmd = re.search(r"(?:install|package)\s+([a-zA-Z0-9\-_]+)", prompt, re.IGNORECASE)
                if match_cmd:
                    missing_module = match_cmd.group(1).strip()
        if missing_module and missing_module.lower() in ["bs4", "beautifulsoup"]:
            missing_module = "beautifulsoup4"

    # Read file content
    file_code = ""
    if os.path.exists(file_path):
        with open(file_path, 'r', encoding='utf-8') as f:
            file_code = f.read()

    MAX_CHUNK = 10000
    code_chunks = [file_code[i:i + MAX_CHUNK] for i in range(0, len(file_code), MAX_CHUNK)] if file_code else [""]

    headers = {"Authorization": f"Bearer {OPENROUTER_API_KEY}", "Content-Type": "application/json"}
    system_msg_code = "You are an expert AI code fixer. Only return the full corrected executable Python code No explanations."
    system_msg_chat = "You are Anjel, a helpful AI assistant. Answer the user's questions naturally."

    def stream_tokens():
        # Python 3.8-3.12 সব ভার্সনে কাজ করা SSE chunk helper
        _ai_chunk = lambda text: f"data: {json.dumps({'token': text})}\n\n"
        fixed_code_buffer = ""

        # Send initial mode
        yield f"data: {json.dumps({'mode': 'chat' if missing_module else intent_mode})}\n\n"

        # Live pip install if missing module
        if missing_module:
            target_lib_dir = os.path.join(USERS_ROOT, username, 'lib_env')
            os.makedirs(target_lib_dir, exist_ok=True)
            yield _ai_chunk(f"📦 [System] `{missing_module}` detected. Installing...\n")
            try:
                process = subprocess.Popen(
                    ["pip", "install", missing_module, "--no-cache-dir", "--target", target_lib_dir],
                    **_detached_kwargs(),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1
                )
                warning_count = 0
                for line in process.stdout:
                    line_clean = line.rstrip()
                    if "WARNING" in line_clean:
                        prefix = "⚠️ "
                        warning_count += 1
                    elif "Downloading" in line_clean:
                        prefix = "📥 "
                    elif "Collecting" in line_clean:
                        prefix = "🌟"
                    elif "Successfully installed" in line_clean:
                        prefix = "♻️ "
                    else:
                        prefix = "⚙️ "
                    yield _ai_chunk(f"{prefix}{line_clean}\n")
                process.wait()
                if warning_count:
                    yield _ai_chunk(f"⚠️ {warning_count} warnings encountered\n")
                if process.returncode == 0:
                    yield _ai_chunk(f"✔️ `{missing_module}` installed successfully!\n")
                    return
                else:
                    yield _ai_chunk(f"❌ `{missing_module}` installation failed\n")
                    return
            except Exception as pip_err:
                yield _ai_chunk(f"❌ Pip error: {str(pip_err)}\n")
                return

        # Run code directly if run mode
        if intent_mode == "run":
            yield _ai_chunk(f"🚀 Running `{filename}`...\n")
            for line in run_python_file_stream(file_path, username=username):
                yield f"data: {json.dumps({'token': line})}\n\n"
            return

        # AI code fixing part
        if intent_mode == "code":
            for chunk in code_chunks:
                user_msg = f"{prompt}\n\n[USER FILE CONTENT]\n```python\n{chunk}\n```"
                payload = {"model": AI_MODEL, "messages": [{"role": "system", "content": system_msg_code}, {"role": "user", "content": user_msg}], "stream": True}
                try:
                    r = requests.post(API_URL, headers=headers, json=payload, stream=True, timeout=60)
                    if r.status_code != 200:
                        yield f"data: {json.dumps({'error': f'API Error {r.status_code}: {r.text}'})}\n\n"
                        continue
                    for line in r.iter_lines():
                        if line:
                            line = line.decode('utf-8')
                            if line.startswith("data: "):
                                content = line[6:].strip()
                                if content == "[DONE]": break
                                try:
                                    js = json.loads(content)
                                    token = js.get('choices', [{}])[0].get('delta', {}).get('content', '')
                                    if token:
                                        fixed_code_buffer += token
                                        yield f"data: {json.dumps({'token': token})}\n\n"
                                except Exception:
                                    continue
                except Exception as e:
                    yield f"data: {json.dumps({'error': str(e)})}\n\n"

            # Save cleaned code
            cleaned_code = "\n".join([l for l in fixed_code_buffer.splitlines() if not l.strip().startswith("```")]).strip()
            if cleaned_code:
                try:
                    os.makedirs(os.path.dirname(file_path), exist_ok=True)
                    with open(file_path, 'w', encoding='utf-8') as f:
                        f.write(cleaned_code)
                    yield _ai_chunk(f"💾 File `{filename}` saved successfully.\n")
                except Exception as e:
                    yield f"data: {json.dumps({'error': f'File save failed: {str(e)}'})}\n\n"

            # Run the fixed file live
            yield _ai_chunk(f"🚀 Running `{filename}`...\n")
            for line in run_python_file_stream(file_path, username=username):
                yield f"data: {json.dumps({'token': line})}\n\n"

        else:
            # Chat mode
            payload = {"model": AI_MODEL, "messages": [{"role": "system", "content": system_msg_chat}, {"role": "user", "content": prompt}], "stream": True}
            try:
                r = requests.post(API_URL, headers=headers, json=payload, stream=True, timeout=60)
                if r.status_code != 200:
                    yield f"data: {json.dumps({'error': f'API Error {r.status_code}'})}\n\n"
                    return
                for line in r.iter_lines():
                    if line:
                        line = line.decode('utf-8')
                        if line.startswith("data: "):
                            content = line[6:].strip()
                            if content == "[DONE]": break
                            try:
                                js = json.loads(content)
                                token = js.get('choices', [{}])[0].get('delta', {}).get('content', '')
                                if token:
                                    yield f"data: {json.dumps({'token': token})}\n\n"
                            except Exception:
                                continue
            except Exception as e:
                yield f"data: {json.dumps({'error': str(e)})}\n\n"

    return Response(stream_with_context(stream_tokens()), mimetype='text/event-stream')


@app.route('/api/fix-error', methods=['POST'])
def fix_error():
    """🛠️ এডিটর মোডাল থেকে আসা কোড অটো-ফিক্স ইঞ্জিন - Live AI Refactoring & Auto Pip Installer"""
    data = request.get_json() or {}
    file_path = data.get('file_path', '')  # Expecting something like 'username/main.py' or 'main.py'
    error_logs = data.get('error', '')
    
    # 1. Safely resolve the full path
    full_path = os.path.normpath(os.path.join(CONTAINER_DIR, file_path))
    if not os.path.exists(full_path):
        return jsonify({"status": "error", "msg": "File path target missing!"})
        
    pip_message = ""
    if "ModuleNotFoundError:" in error_logs or "No module named" in error_logs:
        match = re.search(r"No module named ['\"]([^'\"]+)['\"]", error_logs)
        if match:
            missing_module = match.group(1)
            
            # 2. Extract username to locate their isolated lib_env
            # If file_path is 'username/main.py', relative_path looks like ['username', 'main.py']
            rel_parts = os.path.relpath(full_path, USERS_ROOT).split(os.sep)
            
            if rel_parts and rel_parts[0] != '.':
                username = rel_parts[0]
                target_lib_dir = os.path.join(USERS_ROOT, username, 'lib_env')
                
                # Ensure user's environment folder exists
                if not os.path.exists(target_lib_dir):
                    os.makedirs(target_lib_dir)
                
                try:
                    # 3. CRITICAL FIX: Direct pip to install inside the user's custom environment directory
                    subprocess.run(
                        ["pip", "install", missing_module, "--no-cache-dir", "--target", target_lib_dir, "--quiet"], 
                        **_detached_kwargs(),
                        check=True, 
                        timeout=40
                    )
                    pip_message = f" [Auto-Installed package: {missing_module}]"
                    print(f"[AI Server] Successfully auto-installed missing module '{missing_module}' for user '{username}'")
                except Exception as pip_err:
                    pip_message = f" [Attempted auto-install of {missing_module} but failed]"
                    print(f"[AI Server] Pip auto-install failed for {missing_module}: {pip_err}")
            else:
                pip_message = " [Auto-install skipped: Could not resolve target user path]"

    try:
        with open(full_path, 'r', encoding='utf-8') as f:
            original_code = f.read()
            
        headers = {
            "Authorization": f"Bearer {OPENROUTER_API_KEY}",
            "Content-Type": "application/json"
        }
        ai_prompt = (
            f"Fix the errors in this script.\n\n"
            f"--- ERROR LOGS ---\n{error_logs}\n\n"
            f"--- ORIGINAL CODE ---\n{original_code}\n\n"
            f"Provide ONLY the updated/fixed code block inside your response. Do not include any explanations or conversational text outside of the code block."
        )
        payload = {
            "model": AI_MODEL,
            "messages": [
                {"role": "system", "content": "You are a professional compiler repair drone. Return ONLY the executable fixed script code block. No explanations, no chit-chat."},
                {"role": "user", "content": ai_prompt}
            ]
        }
        
        response = requests.post(API_URL, headers=headers, json=payload, timeout=30)
        if response.status_code == 200:
            fixed_code = response.json().get('choices', [{}])[0].get('message', {}).get('content', '')
            if "```" in fixed_code:
                lines = fixed_code.split("\n")
                filtered_lines = [line for line in lines if not line.strip().startswith("```")]
                fixed_code = "\n".join(filtered_lines).strip()
            
            try:
                with open(full_path, 'w', encoding='utf-8') as f:
                    f.write(fixed_code)
                print(f"[AI] File auto-saved: {full_path}")
            except Exception as save_err:
                return jsonify({"status": "error", "msg": f"File save error: {save_err}"})
                
            return jsonify({"status": "success", "fixed_code": fixed_code, "msg": f"Code refactored successfully!{pip_message}"})
        else:
            return jsonify({"status": "error", "msg": f"API Error Code: {response.status_code}{pip_message}"})
    except Exception as e:
        return jsonify({"status": "error", "msg": f"{str(e)}{pip_message}"})
      
        
import os
import re
import signal
import subprocess
import threading
import time

# --- [24/7] BOOT v2 — adopt আগের bot, নাহলে নতুন চালাও (ডুপ্লিকেট হবে না) ---
def boot_bots_v2():
    """সার্ভার স্টার্টে প্রতিটি active ইউজারের bot হ্যান্ডেল করা:
       • আগের রানের bot এখনো বেঁচে থাকলে সেটাই adopt (PID + uptime ফিরে পায়)
       • মরে গেলে/নেই হলে নতুন করে চালু
       • main.py / main.js সবসময় auto-start
    """
    print("🔄 [24/7 BOOT] Scanning users & their bots...")
    users = load_users()
    if not users:
        print("⚠️ [24/7 BOOT] No users in database.")
        return

    for username, data in users.items():
        if str(data.get('status', '')).lower() != 'active':
            continue
        user_dir = os.path.join(USERS_ROOT, username)
        if not os.path.isdir(user_dir):
            continue

        # ১) স্টেটে থাকা bot → বেঁচে থাকলে adopt, নাহলে auto হলে restart
        state = _load_bot_state(user_dir)
        for filename, info in list(state.items()):
            if not os.path.exists(os.path.join(user_dir, filename)):
                _unregister_bot(user_dir, filename)
                continue
            if info.get('stopped'):
                # ইউজার নিজে থেমেছে (বা crash-loop-এ অটো-রিস্টার্ট বন্ধ) — বুটেও চালাবে না
                continue
            pid = int(info.get('pid') or 0)
            if pid and _pid_alive(pid):
                img = _proc_image(pid)
                if img in ('python.exe', 'pythonw.exe', 'node.exe', 'python', 'node', ''):
                    key = f'{username}_{filename}'
                    running_processes[key] = pid
                    file_start_times[key] = float(info.get('started') or time.time())
                    print(f"♻️ [24/7 BOOT] ADOPTED {username}/{filename} (PID {pid})")
                    _append_bot_log(user_dir, filename,
                                    f"[{time.strftime('%d-%m-%Y %H:%M:%S')}] ♻️ panel restarted — "
                                    f"bot still alive, adopted (PID {pid})\n")
                    continue
            if not info.get('auto', True):
                _unregister_bot(user_dir, filename)
            elif filename in ('main.py', 'main.js'):
                spawn_bot(username, user_dir, filename, auto=True, note='panel restart')
                time.sleep(0.3)
            # বাকি auto-restart bot গুলো supervisor সাথে সাথে ফিরিয়ে আনবে (নিচে দেখো)

        # ২) main.py / main.js থাকলে অথচ চালু নেই → চালু করা
        for main_name in ('main.py', 'main.js'):
            if not os.path.exists(os.path.join(user_dir, main_name)):
                continue
            if f'{username}_{main_name}' in running_processes:
                continue
            if state.get(main_name, {}).get('stopped'):
                continue   # ইউজার Stop চেপেছে — প্যানেল রিস্টার্টে আবার উঠবে না (Run চাপলে উঠবে)
            try:
                if get_dir_size(user_dir) >= _user_limit_mb(data):
                    print(f"⚠️ [24/7 BOOT] {username}: storage full, skip {main_name}")
                    continue
            except Exception:
                pass
            spawn_bot(username, user_dir, main_name, auto=True, note='panel start')
            time.sleep(0.3)


# --- [FIXED] RESTART ALL BOTS (Python + Node.js) ---
def restart_all_active_bots():
    """পুরনো এন্ট্রি পয়েন্ট — এখন 24/7 ভার্সন (boot_bots_v2) কল করে"""
    return boot_bots_v2()


def _restart_all_active_bots_legacy():
    """সার্ভার স্টার্ট হওয়ার সময় সব ইউজারের main.py / main.js অটোমেটিক রান করবে"""
    print("🔄 [SYSTEM] Scanning active users...")
    
    users = load_users()
    if not users:
        print("⚠️ [SYSTEM] No users found in database.")
        return

    for username, data in users.items():
        # Case insensitive check for username and status
        if str(data.get('status', '')).lower() != 'active':
            continue

        user_dir = os.path.join(USERS_ROOT, username)

        for main_name in ('main.py', 'main.js'):
            main_file = os.path.join(user_dir, main_name)
            if not os.path.exists(main_file):
                continue

            # স্টোরেজ চেক (Render-এ disk size calculation অনেক সময় slow হয়, তাই try-except)
            try:
                current_usage_mb = get_dir_size(user_dir)
                mem_limit_str = str(data.get('memory', '512MB')).upper()
                
                limit_in_mb = 1024
                match = re.search(r"(\d+)", mem_limit_str)
                if match:
                    val = float(match.group(1))
                    if 'GB' in mem_limit_str: limit_in_mb = val * 1024
                    elif 'KB' in mem_limit_str: limit_in_mb = val / 1024
                    else: limit_in_mb = val

                if current_usage_mb >= limit_in_mb:
                    print(f"⚠️ [SKIP] {username}: Storage Full ({current_usage_mb}MB)")
                    continue
            except:
                print(f"⚠️ [WARN] Could not calculate storage for {username}, proceeding...")

            file_key = f"{username}_{main_name}"
            log_file_path = os.path.join(user_dir, f"{main_name}.log")
            
            # ইনভায়রনমেন্ট সেটআপ
            env = os.environ.copy()
            venv_path = os.path.join(user_dir, 'lib_env')
            # PYTHONPATH ফিক্স করা হয়েছে যাতে মডিউল ঠিকঠাক পায়
            env['PYTHONPATH'] = venv_path + os.pathsep + env.get('PYTHONPATH', '')
            env['PYTHONUNBUFFERED'] = '1'
            env['PYTHONIOENCODING'] = 'utf-8'
            env['PYTHONUTF8'] = '1'
            nm = user_node_modules(user_dir)
            if nm:
                env['NODE_PATH'] = nm

            try:
                # কিল যদি আগে থেকে কিছু থাকে (Render রিস্টার্টের সময় এটি জরুরি)
                if file_key in running_processes:
                    try:
                        old_pid = running_processes[file_key]
                        _kill_tree(old_pid)
                    except: pass
                    running_processes.pop(file_key, None)

                # বোট রান (start_new_session=True ব্যবহার করা হয়েছে যাতে মেইন প্রসেস মরলে এগুলো না মরে)
                proc = subprocess.Popen(
                    get_runtime_cmd(main_name, main_file), 
                    stdout=subprocess.PIPE, 
                    stderr=subprocess.STDOUT, 
                    env=env,
                    cwd=user_dir,
                    **_detached_kwargs()
                )
                
                running_processes[file_key] = proc.pid
                file_start_times[file_key] = time.time()
                
                # লগ ক্যাপচার থ্রেড
                threading.Thread(target=capture, args=(file_key, main_name, proc, log_file_path), daemon=True).start()
                
                print(f"✅ [RESTARTED] {username}/{main_name} (PID: {proc.pid})")
                time.sleep(0.3) # Render-এ দ্রুত রিস্টার্টের জন্য গ্যাপ কমানো হয়েছে
            except Exception as e:
                print(f"❌ [ERROR] {username}/{main_name}: {e}")

# --- [FIXED] STARTUP ENGINE ---
def run_everything():
    """বুট হওয়ার সাথে সাথে রান হবে"""
    # Render অনেক সময় ফাইল মাউন্ট করতে সময় নেয়, তাই ৫ সেকেন্ড ওয়েট করা সেফ
    time.sleep(5) 
    print("🔄 [STARTUP] Private GitHub backup theke auto-restore...")
    try:
        if not dx_github_restore_now(reason='startup'):
            sync_from_github()  # legacy fallback
    except Exception as e:
        print(f"⚠️ [SYNC FAIL] {e}")
    threading.Thread(target=_dx_backup_loop, daemon=True).start()
        
    print("🚀 [STARTUP] Initializing Bots...")
    try:
        restart_all_active_bots()
    except Exception as e:
        print(f"⚠️ [BOOT FAIL] {e}")

    # supervisor সবসময় চালু হবে — boot-এ কোনো ভুল হলেও 24/7 watchdog যেন বন্ধ না হয়
    print("🛡️ [STARTUP] 24/7 supervisor চালু (প্রতি ২০ সেকেন্ডে bot health-check)...")
    threading.Thread(target=_bot_supervisor, daemon=True).start()

# ============================================================
# [NEW] API: ফাইল লিস্ট (আসল ফাইল ম্যানেজারের জন্য size/date সহ)
# ============================================================
def format_size(b):
    if b < 1024: return f"{b} B"
    if b < 1024 ** 2: return f"{b / 1024:.1f} KB"
    if b < 1024 ** 3: return f"{b / 1024 ** 2:.1f} MB"
    return f"{b / 1024 ** 3:.2f} GB"

@app.route('/api/list')
def api_list():
    if 'username' not in session:
        return jsonify({"status": "error", "msg": "Login first"}), 401

    user_dir = get_user_path()
    rel_path = (request.args.get('path', '') or '').strip().lstrip('/')
    target = os.path.abspath(os.path.join(user_dir, rel_path))

    # নিরাপত্তা: ইউজারের নিজের ফোল্ডারের বাইরে যাওয়া যাবে না
    if not (target == user_dir or target.startswith(user_dir + os.sep)):
        return jsonify({"status": "error", "msg": "Invalid path"}), 400
    if not os.path.isdir(target):
        return jsonify({"status": "error", "msg": "Not a directory"}), 404

    entries = []
    for entry in os.scandir(target):
        name = entry.name
        try:
            is_dir = entry.is_dir()
            st = entry.stat() if not is_dir else None
            ext = name.rsplit('.', 1)[-1].lower() if ('.' in name and not is_dir) else ''
            entries.append({
                "name": name,
                "is_dir": is_dir,
                "size": st.st_size if st else 0,
                "size_h": format_size(st.st_size) if st else "—",
                "mtime": datetime.fromtimestamp(st.st_mtime).strftime('%Y-%m-%d %H:%M') if st else "",
                "ext": ext,
                "rel_path": os.path.relpath(entry.path, user_dir).replace('\\', '/')
            })
        except OSError:
            continue

    entries.sort(key=lambda x: (not x['is_dir'], x['name'].lower()))
    return jsonify({"status": "success", "path": rel_path.replace('\\', '/'), "abs_path": target, "entries": entries})


# ============================================================
# [NEW] API: চলমান প্রসেস লিস্ট (Process Manager UI-এর জন্য)
# ============================================================
@app.route('/api/processes')
def api_processes():
    if 'username' not in session:
        return jsonify({"status": "error", "msg": "Login first"}), 401

    user = session['username']
    prefix = user + '_'
    out = []

    for k, pid in list(running_processes.items()):
        if not k.startswith(prefix):
            continue
        filename = k[len(prefix):]
        alive = _pid_alive(pid)

        uptime = "—"
        if alive and k in file_start_times:
            try:
                el = int(time.time() - file_start_times[k])
                uptime = f"{el // 3600}h {(el % 3600) // 60}m {el % 60}s"
            except Exception:
                uptime = "—"
        elif not alive:
            running_processes.pop(k, None)
            file_start_times.pop(k, None)

        _low = filename.lower()
        runtime = ("Node.js" if _low.endswith(('.js', '.mjs', '.cjs'))
                   else "Batch (.bat)" if _low.endswith(('.bat', '.cmd'))
                   else "Shell (.sh)" if _low.endswith('.sh') else "Python")
        _pcpu, _prss = _proc_cpu_ram(pid) if alive else (None, None)
        out.append({"file": filename, "pid": pid, "alive": alive, "uptime": uptime, "runtime": runtime,
                    "cpu_percent": _pcpu, "ram_bytes": _prss,
                    "ram_h": _fmt_bytes(_prss)})

    out.sort(key=lambda x: (not x['alive'], x['file'].lower()))
    return jsonify({"status": "success", "processes": out})


# ============================================================
# [NEW] API: zip / unzip (আসল ফাইল ম্যানেজারের জন্য)
# ============================================================
@app.route('/api/zip', methods=['POST'])
def api_zip():
    if 'username' not in session:
        return jsonify({"status": "error", "msg": "Login first"}), 401

    user = session['username']
    user_dir = get_user_path()
    data = request.get_json() or {}
    targets = data.get('paths') or ([data.get('path')] if data.get('path') else [])
    targets = [str(t).strip().lstrip('/') for t in targets if str(t).strip()]
    zip_name = (data.get('name', '') or '').strip()
    if not targets:
        return jsonify({"status": "error", "msg": "No path selected"}), 400

    fulls = []
    for target in targets:
        full = _safe_join(user_dir, target)
        if not full:
            return jsonify({"status": "error", "msg": "Invalid path"}), 400
        if not os.path.exists(full):
            return jsonify({"status": "error", "msg": f"Path not found: {target}"}), 404
        fulls.append(full)

    base = os.path.basename(fulls[0].rstrip('/\\')) or 'archive'
    zip_name = os.path.basename(zip_name or base + '.zip')
    if not zip_name.lower().endswith('.zip'):
        zip_name += '.zip'
    zip_dir = os.path.dirname(fulls[0]) or user_dir
    zip_path = _safe_join(zip_dir, zip_name)
    if zip_path:
        zip_path = _unique_path(zip_path)  # existing archive overwrite na
        zip_name = os.path.relpath(zip_path, user_dir).replace('\\', '/')
    if not zip_path:
        return jsonify({"status": "error", "msg": "Invalid zip name"}), 400
    target = ', '.join(targets)

    try:
        import zipfile
        with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
            for full in fulls:
                if os.path.abspath(full) == os.path.abspath(zip_path):
                    continue
                if os.path.isfile(full):
                    zf.write(full, os.path.relpath(full, user_dir))
                else:
                    for root, dirs, files in os.walk(full):
                        for f in files:
                            fp = os.path.join(root, f)
                            if os.path.abspath(fp) != os.path.abspath(zip_path):
                                zf.write(fp, os.path.relpath(fp, user_dir))

        log_activity("file:zip", f"Zipped: {target} → {zip_name}")
        queue_github_backup(user, zip_name, zip_path)
        return jsonify({"status": "success", "msg": f"{zip_name} তৈরি হয়েছে!", "name": zip_name})
    except Exception as e:
        return jsonify({"status": "error", "msg": str(e)}), 500


@app.route('/api/unzip', methods=['POST'])
def api_unzip():
    if 'username' not in session:
        return jsonify({"status": "error", "msg": "Login first"}), 401

    user_dir = get_user_path()
    data = request.get_json() or {}
    target = (data.get('path', '') or '').strip().lstrip('/')
    full = os.path.abspath(os.path.join(user_dir, target))

    if not full.startswith(user_dir + os.sep) or not os.path.isfile(full):
        return jsonify({"status": "error", "msg": "Invalid zip file"}), 400

    try:
        import zipfile
        dest = os.path.dirname(full) or user_dir
        with zipfile.ZipFile(full) as zf:
            for member in zf.infolist():
                member_path = _safe_join(dest, member.filename)
                if not member_path:
                    return jsonify({"status": "error", "msg": "Unsafe zip entry"}), 400
                if member.is_dir():
                    if os.path.lexists(member_path) and not os.path.isdir(member_path):
                        member_path = _unique_path(member_path)
                    os.makedirs(member_path, exist_ok=True)
                else:
                    os.makedirs(os.path.dirname(member_path), exist_ok=True)
                    member_path = _unique_path(member_path)  # extract kokhono overwrite na
                    with zf.open(member) as src, open(member_path, 'xb') as out:
                        shutil.copyfileobj(src, out)
        log_activity("file:unzip", f"Extracted: {target}")
        return jsonify({"status": "success", "msg": f"'{target}' আনজিপ হয়েছে!"})
    except zipfile.BadZipFile:
        return jsonify({"status": "error", "msg": "এটা কোনো valid zip ফাইল না"}), 400
    except Exception as e:
        return jsonify({"status": "error", "msg": str(e)}), 500


if __name__ == '__main__':
    if not os.path.exists(USERS_ROOT): os.makedirs(USERS_ROOT)

    # ১. গিটহাব সিঙ্ক + বোট স্টার্ট — ব্যাকগ্রাউন্ড থ্রেডে রান করা হচ্ছে যাতে Flask দ্রুত পোর্ট খুলতে পারে
    startup_thread = threading.Thread(target=run_everything, daemon=True)
    startup_thread.start()
    # --- [UPDATED: 80 SEC DELAY BACKUP] ---
    def backup_all_users_files():
        # GITHUB_TOKEN/REPO না থাকলে লুপ চালিয়েই লাভ নেই — শুধু 404 spam + অপচয়
        if not (os.environ.get("GITHUB_TOKEN", "").strip() and os.environ.get("GITHUB_REPO", "").strip()):
            print("ℹ️ [BACKUP] GITHUB_TOKEN/GITHUB_REPO সেট নেই — auto-backup loop বন্ধ (অপচয় ঠেকাতে)")
            return
        while True:
            # ৫ মিনিট (৩০০ সেকেন্ড) পরপর লুপ চলবে
            print("⏳ Waiting 300 seconds for next auto-backup cycle...")
            time.sleep(300) 
            
            try:
                print("🚀 [LOOP] Checking and backing up all user files...")
                for user_folder in os.listdir(USERS_ROOT):
                    user_path = os.path.join(USERS_ROOT, user_folder)
                    
                    if os.path.isdir(user_path):
                        for filename in os.listdir(user_path):
                            file_full_path = os.path.join(user_path, filename)
                            
                            if os.path.isfile(file_full_path):
                                # ফাইল ব্যাকআপ queue-তে পাঠানো
                                queue_github_backup(user_folder, filename, file_full_path)
                                # ফাইলগুলোর মাঝে সামান্য গ্যাপ যাতে GitHub API ব্লক না করে
                                time.sleep(1) 
                print("✅ [LOOP] Auto-backup cycle finished.")
            except Exception as e:
                print(f"⚠️ Global Backup Error: {e}")

    # ব্যাকআপ লুপটি আলাদা থ্রেডে রান করা
    # periodic backup ekhon _dx_backup_loop (run_everything theke) — purono loop off

    # ৪. হাগিংফেস কিপ-অ্যালাইভ (ফ্রি স্পেস ঘুমিয়ে না যাওয়ার জন্য)
    # HF-এ SPACE_HOST env থাকে (যেমন: user-space.hf.space)।
    # প্রতি ৫ মিনিটে নিজের URL-এ ping করলে ৪৮ ঘণ্টার sleep টাইমার রিসেট হয়।
    keep_alive_host = os.environ.get("SPACE_HOST", "").strip()
    if keep_alive_host:
        def _keep_alive_loop():
            url = f"https://{keep_alive_host}/"
            print(f"🔁 Keep-alive started → {url}")
            while True:
                time.sleep(300)  # প্রতি ৫ মিনিট
                try:
                    requests.get(url, timeout=10)
                except Exception:
                    pass
        threading.Thread(target=_keep_alive_loop, daemon=True).start()
        print("🔁 HuggingFace keep-alive thread চালু হয়েছে (Space ঘুমাবে না)")

    # ৫. সার্ভার রান — production WSGI (waitress) থাকলে সেটাই, নাহলে threaded Flask
    port = int(os.environ.get("PORT", 15029))
    try:
        from waitress import serve as _waitress_serve
        print(f"🚀 Production server (waitress, threaded) → 0.0.0.0:{port}")
        _waitress_serve(app, host='0.0.0.0', port=port, threads=16, channel_timeout=300)
    except ImportError:
        print(f"🚀 Dev server (threaded) → 0.0.0.0:{port}  ·  pip install waitress for production mode")
        app.run(host='0.0.0.0', port=port, threaded=True)
