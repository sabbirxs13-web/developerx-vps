"""DeveloperX .bat/.cmd runner for Linux (no cmd.exe/Wine on Render free).

Translates common Windows batch commands to Linux equivalents and runs
node/npm/python/pip etc. directly. NOT a real Windows cmd: .exe files and
exotic batch syntax cannot run; unknown commands log a clear warning.
Usage: python bat_runner.py <file.bat> [args...]
"""
import os, re, sys, time, shutil, random, subprocess

class ExitBat(Exception):
    def __init__(self, code=0): self.code = code
class GotoBat(Exception):
    def __init__(self, label): self.label = label.lower()
class ReturnBat(Exception):
    def __init__(self, code=0): self.code = code

NOOP = {'title','color','chcp','mode','prompt','cls','ver','vol','label','assoc','ftype','setlocal','endlocal'}
WIN_ONLY = {'reg','regedit','sc','net','netsh','taskkill','shutdown','schtasks','wmic','powershell','cmd','msiexec','rundll32','start'}

def split_ops(s):
    """Split on && || & | outside quotes. Returns [(op_before, segment)]"""
    parts, buf, i, q = [], '', 0, False
    op = None
    while i < len(s):
        c = s[i]
        if c == '"': q = not q; buf += c; i += 1; continue
        if not q and s.startswith('&&', i):
            parts.append((op, buf.strip())); op = '&&'; buf = ''; i += 2; continue
        if not q and s.startswith('||', i):
            parts.append((op, buf.strip())); op = '||'; buf = ''; i += 2; continue
        if not q and c in '&|':
            parts.append((op, buf.strip())); op = c; buf = ''; i += 1; continue
        buf += c; i += 1
    parts.append((op, buf.strip()))
    return [(o, p) for o, p in parts if p]

def tokens(s):
    out, cur, q = [], '', False
    for c in s:
        if c == '"': q = not q; cur += c
        elif c.isspace() and not q:
            if cur: out.append(cur); cur = ''
        else: cur += c
    if cur: out.append(cur)
    return out

def unq(t):
    return t[1:-1] if len(t) >= 2 and t[0] == '"' and t[-1] == '"' else t

class Bat:
    def __init__(self, path, args):
        self.path = os.path.abspath(path)
        self.dir = os.path.dirname(self.path)
        self.args = args
        self.env = dict(os.environ)
        self.vars = {}
        self.errorlevel = 0
        self.echo = True
        self.cwd = os.getcwd()
        self.dir_stack = []
        self.local_stack = []
        self.for_vars = {}
        with open(self.path, 'r', encoding='utf-8', errors='replace') as f:
            raw = f.read()
        self.lines = [ln.rstrip('\r\n') for ln in raw.splitlines()]
        self.labels = {}
        for i, ln in enumerate(self.lines):
            m = re.match(r'\s*:([A-Za-z0-9_\-]+)\s*$', ln)
            if m: self.labels[m.group(1).lower()] = i

    # ---------- expansion ----------
    def expand(self, s):
        for k, v in self.for_vars.items():
            s = s.replace('%%' + k, v).replace('%' + k, v)
        s = s.replace('%%', '\x00')
        s = s.replace('\x00', '%')
        def special(m):
            mod, what = m.group(1) or '', m.group(2)
            if what == '0' or mod:
                p = self.path
                if 'd' in mod and 'p' in mod: return self.dir + os.sep
                if 'n' in mod and 'x' in mod: return os.path.basename(p)
                if 'n' in mod: return os.path.splitext(os.path.basename(p))[0]
                if 'x' in mod: return os.path.splitext(p)[1]
                if 'p' in mod: return self.dir + os.sep
                return p
            if what == '*': return ' '.join(self.args)
            n = int(what)
            return self.args[n-1] if 1 <= n <= len(self.args) else ''
        s = re.sub(r'%~([a-zA-Z]*)([0-9*])', special, s)
        s = re.sub(r'%([0-9*])', lambda m: special(type('M',(),{'group':lambda s_,i: '' if i==1 else m.group(1)})()), s)
        def var(m):
            name, rest = m.group(1), m.group(2) or ''
            up = name.upper()
            if up == 'CD': val = self.cwd
            elif up == 'ERRORLEVEL': val = str(self.errorlevel)
            elif up == 'RANDOM': val = str(random.randint(0, 32767))
            elif up == 'DATE': val = time.strftime('%d/%m/%Y')
            elif up == 'TIME': val = time.strftime('%H:%M:%S')
            elif up in self.vars: val = self.vars[up]
            else: val = self.env.get(name, self.env.get(up, ''))
            if rest.startswith(':~'):
                spec = rest[2:]
                try:
                    a, _, b = spec.partition(',')
                    start = int(a) if a else 0
                    if start < 0: start = max(0, len(val) + start)
                    if b:
                        ln = int(b)
                        val = val[start:start+ln] if ln >= 0 else val[start:len(val)+ln]
                    else: val = val[start:]
                except ValueError: pass
            elif rest.startswith(':') and '=' in rest:
                old, new = rest[1:].split('=', 1)
                if old.startswith('*'):
                    idx = val.find(old[1:])
                    if idx >= 0: val = new + val[idx+len(old)-1:]
                else:
                    val = re.sub(re.escape(old), new.replace('\\','\\\\'), val, flags=re.I)
            return val
        s = re.sub(r'%([A-Za-z_][A-Za-z0-9_]*)((?::[^%]*)?)%', var, s)
        return s

    def winpath(self, p):
        p = unq(p.strip())
        p = re.sub(r'^[A-Za-z]:', '', p)
        return p.replace('\\', '/')

    # ---------- execution ----------
    def run(self):
        print(f'[bat] {os.path.basename(self.path)} — Linux batch translator (cmd.exe na, common command cholbe)', flush=True)
        try:
            self.exec_block(0, len(self.lines))
        except (ExitBat, ReturnBat) as e:
            self.errorlevel = e.code
        print(f'[bat] finished, exit code {self.errorlevel}', flush=True)
        return self.errorlevel

    def exec_block(self, start, end):
        i = start
        while i < end:
            line = self.lines[i].strip()
            i += 1
            if not line or line.startswith('::'): continue
            if re.match(r'^:[A-Za-z0-9_\-]+\s*$', line): continue
            # parenthesised block after if/for ... (
            if line.endswith('(') and re.match(r'(?i)@?(if|for)\b', line):
                depth, block, else_block, cur = 1, [], [], None
                cur = block
                while i < end and depth:
                    ln = self.lines[i].strip(); i += 1
                    if re.match(r'(?i)^\)\s*else\s*\($', ln) and depth == 1:
                        cur = else_block; continue
                    if ln == ')':
                        depth -= 1
                        if depth == 0: break
                    if ln.endswith('('): depth += 1
                    cur.append(ln)
                self.exec_conditional_block(line[:-1].strip(), block, else_block)
                continue
            try:
                self.exec_line(line)
            except GotoBat as g:
                if g.label in ('eof',):
                    raise ReturnBat(self.errorlevel)
                if g.label not in self.labels:
                    print(f'[bat] ⚠️ label not found: :{g.label}', flush=True)
                    self.errorlevel = 1; continue
                i = self.labels[g.label] + 1

    def exec_lines(self, lines):
        saved = self.lines
        self.lines = lines
        try: self.exec_block(0, len(lines))
        finally: self.lines = saved

    def exec_conditional_block(self, head, block, else_block):
        head_x = self.expand(head.lstrip('@'))
        m = re.match(r'(?i)if\s+(.*)$', head_x)
        if m:
            ok, _rest = self.eval_if(m.group(1))
            if ok: self.exec_lines(block)
            elif else_block: self.exec_lines(else_block)
            return
        m = re.match(r'(?i)for\s+%%?([A-Za-z])\s+in\s*\(([^)]*)\)\s*do\s*$', head_x)
        if m:
            for item in m.group(2).split():
                self.for_vars[m.group(1)] = item
                self.exec_lines(block)
            self.for_vars.pop(m.group(1), None)
            return
        print(f'[bat] ⚠️ unsupported block: {head}', flush=True)

    def eval_if(self, s):
        """returns (condition, remaining_command)"""
        neg = False
        s = s.strip()
        if re.match(r'(?i)not\s+', s):
            neg = True; s = re.sub(r'(?i)^not\s+', '', s)
        m = re.match(r'(?i)exist\s+("[^"]+"|\S+)\s*(.*)$', s, re.S)
        if m:
            p = os.path.join(self.cwd, self.winpath(self.expand(m.group(1))))
            return (os.path.exists(p) != neg), m.group(2)
        m = re.match(r'(?i)defined\s+(\S+)\s*(.*)$', s, re.S)
        if m:
            return ((m.group(1).upper() in self.vars or m.group(1) in self.env) != neg), m.group(2)
        m = re.match(r'(?i)errorlevel\s+(-?\d+)\s*(.*)$', s, re.S)
        if m:
            return ((self.errorlevel >= int(m.group(1))) != neg), m.group(2)
        m = re.match(r'(?i)("[^"]*"|\S+)\s*(==|equ|neq|lss|leq|gtr|geq)\s*("[^"]*"|\S+)\s*(.*)$', s, re.S)
        if m:
            a, op, b = unq(m.group(1)), m.group(2).lower(), unq(m.group(3))
            try:
                ai, bi = int(a), int(b)
                ok = {'==': ai==bi,'equ': ai==bi,'neq': ai!=bi,'lss': ai<bi,'leq': ai<=bi,'gtr': ai>bi,'geq': ai>=bi}[op]
            except ValueError:
                ok = {'==': a==b,'equ': a==b,'neq': a!=b,'lss': a<b,'leq': a<=b,'gtr': a>b,'geq': a>=b}[op]
            return (ok != neg), m.group(4)
        print(f'[bat] ⚠️ unsupported if: {s}', flush=True)
        return False, ''

    def exec_line(self, line):
        if line.startswith('@'): line = line[1:].lstrip()
        # for %%i in (...) do cmd
        m = re.match(r'(?i)for\s+%%?([A-Za-z])\s+in\s*\(([^)]*)\)\s*do\s+(.+)$', line)
        if m:
            items = self.expand(m.group(2)).split()
            for item in items:
                self.for_vars[m.group(1)] = item
                self.exec_line(m.group(3))
            self.for_vars.pop(m.group(1), None)
            return
        if re.match(r'(?i)for\s+/', line):
            print(f'[bat] ⚠️ unsupported for-loop skipped: {line}', flush=True); return
        pipe_in = None
        for op, seg in split_ops(line):
            if op == '&&' and self.errorlevel != 0: continue
            if op == '||' and self.errorlevel == 0: continue
            if op == '|':
                # simple pipe: rerun previous output is complex; run segment with stdin text
                self.exec_segment(seg, stdin_text=pipe_in)
                pipe_in = None
                continue
            pipe_in = self.exec_segment(seg, capture=(True))
            # capture only matters if next op is |; exec_segment prints unless capturing for pipe
        return

    def exec_segment(self, seg, stdin_text=None, capture=False):
        seg = seg.strip()
        if not seg: return None
        expanded = self.expand(seg)
        first = tokens(expanded)[0].lower() if tokens(expanded) else ''
        first = first.strip('@')
        # echo handled without shell (redirect support)
        if first == 'echo' or expanded.lower().startswith('echo.') or expanded.lower() == 'echo':
            return self.do_echo(expanded)
        out = self.do_command(expanded, stdin_text)
        return out

    def do_echo(self, s):
        rest = s[4:]
        if rest.startswith('.'): text = rest[1:]
        elif rest.strip().lower() in ('on', 'off'):
            self.echo = rest.strip().lower() == 'on'; return None
        else: text = rest[1:] if rest.startswith(' ') else rest
        m = re.search(r'\s*(>>?)\s*("[^"]+"|\S+)\s*$', text)
        if m and '>' in text:
            target = os.path.join(self.cwd, self.winpath(m.group(2)))
            text = text[:m.start()]
            os.makedirs(os.path.dirname(target) or '.', exist_ok=True)
            with open(target, 'a' if m.group(1) == '>>' else 'w', encoding='utf-8') as f:
                f.write(text + '\n')
        else:
            print(text, flush=True)
        self.errorlevel = 0
        return None

    def shell(self, cmd, stdin_text=None, background=False):
        env = dict(self.env); env.update(self.vars)
        try:
            if background:
                subprocess.Popen(cmd, shell=True, cwd=self.cwd, env=env,
                                 stdout=sys.stdout, stderr=subprocess.STDOUT,
                                 stdin=subprocess.DEVNULL, start_new_session=True)
                print(f'[bat] started in background: {cmd}', flush=True)
                self.errorlevel = 0; return None
            p = subprocess.run(cmd, shell=True, cwd=self.cwd, env=env,
                               input=stdin_text, text=True)
            self.errorlevel = p.returncode
        except Exception as e:
            print(f'[bat] ⚠️ command failed: {cmd} ({e})', flush=True)
            self.errorlevel = 1
        return None

    def do_command(self, s, stdin_text=None):
        toks = tokens(s)
        if not toks: return None
        cmd = unq(toks[0]).lower()
        base = os.path.basename(cmd.replace('\\', '/'))
        args = toks[1:]
        argstr = s[len(toks[0]):].strip()
        if self.echo:
            print(f'{self.cwd}> {s}', flush=True)

        if cmd == 'rem' or s.startswith('::'):
            return None
        if base in NOOP:
            if base == 'setlocal': self.local_stack.append(dict(self.vars))
            if base == 'endlocal' and self.local_stack: self.vars = self.local_stack.pop()
            self.errorlevel = 0; return None
        if base == 'pause':
            print('[bat] pause skipped (server-e keyboard nai)', flush=True); self.errorlevel = 0; return None
        if base == 'timeout':
            m = re.search(r'(?:/t\s*)?(\d+)', argstr.lower())
            n = min(int(m.group(1)), 60) if m else 1
            print(f'[bat] timeout {n}s', flush=True); time.sleep(n); self.errorlevel = 0; return None
        if base == 'exit':
            m = re.search(r'(-?\d+)\s*$', argstr)
            code = int(m.group(1)) if m else self.errorlevel
            if '/b' in argstr.lower(): raise ReturnBat(code)
            raise ExitBat(code)
        if base == 'goto':
            label = unq(args[0]).lstrip(':') if args else ''
            raise GotoBat(label)
        if base == 'call':
            return self.do_call(args)
        if base == 'set':
            return self.do_set(argstr)
        if base == 'if':
            ok, rest = self.eval_if(argstr)
            if ok and rest.strip():
                if rest.strip().startswith('('):
                    inner = rest.strip()[1:].rstrip(')').strip()
                    if inner: self.exec_line(inner)
                else:
                    self.exec_line(rest.strip())
            elif not ok:
                self.errorlevel = 1
            return None
        if base in ('cd', 'chdir'):
            target = re.sub(r'(?i)^/d\s+', '', argstr.strip()) or self.cwd
            target = self.winpath(target)
            new = os.path.normpath(os.path.join(self.cwd, target)) if not os.path.isabs(target) else target
            if os.path.isdir(new):
                self.cwd = new; os.chdir(new); self.errorlevel = 0
            else:
                print(f'[bat] ⚠️ folder not found: {target}', flush=True); self.errorlevel = 1
            return None
        if base == 'pushd':
            self.dir_stack.append(self.cwd)
            return self.do_command('cd ' + argstr)
        if base == 'popd':
            if self.dir_stack:
                self.cwd = self.dir_stack.pop(); os.chdir(self.cwd)
            self.errorlevel = 0; return None
        if base in ('mkdir', 'md'):
            for a in args:
                os.makedirs(os.path.join(self.cwd, self.winpath(a)), exist_ok=True)
            self.errorlevel = 0; return None
        if base in ('rmdir', 'rd'):
            for a in args:
                if a.startswith('/'): continue
                p = os.path.join(self.cwd, self.winpath(a))
                if os.path.isdir(p): shutil.rmtree(p, ignore_errors=True)
            self.errorlevel = 0; return None
        if base in ('del', 'erase'):
            for a in args:
                if a.startswith('/'): continue
                p = os.path.join(self.cwd, self.winpath(a))
                try:
                    if os.path.isfile(p): os.remove(p)
                except OSError as e:
                    print(f'[bat] ⚠️ del failed: {a} ({e})', flush=True)
            self.errorlevel = 0; return None
        if base in ('copy', 'xcopy', 'robocopy'):
            plain = [a for a in args if not a.startswith('/')]
            if len(plain) >= 2:
                src = os.path.join(self.cwd, self.winpath(plain[0]))
                dst = os.path.join(self.cwd, self.winpath(plain[1]))
                try:
                    if os.path.isdir(src): shutil.copytree(src, dst, dirs_exist_ok=True)
                    elif os.path.isdir(dst): shutil.copy2(src, os.path.join(dst, os.path.basename(src)))
                    else: shutil.copy2(src, dst)
                    self.errorlevel = 0
                except OSError as e:
                    print(f'[bat] ⚠️ copy failed: {e}', flush=True); self.errorlevel = 1
            return None
        if base in ('move', 'ren', 'rename'):
            plain = [a for a in args if not a.startswith('/')]
            if len(plain) >= 2:
                src = os.path.join(self.cwd, self.winpath(plain[0]))
                dst = os.path.join(self.cwd, self.winpath(plain[1]))
                if base in ('ren', 'rename') and not os.path.isabs(plain[1]):
                    dst = os.path.join(os.path.dirname(src), self.winpath(plain[1]))
                try: shutil.move(src, dst); self.errorlevel = 0
                except OSError as e:
                    print(f'[bat] ⚠️ move/ren failed: {e}', flush=True); self.errorlevel = 1
            return None
        if base == 'type':
            for a in args:
                p = os.path.join(self.cwd, self.winpath(a))
                try:
                    with open(p, encoding='utf-8', errors='replace') as f: print(f.read(), flush=True)
                    self.errorlevel = 0
                except OSError as e:
                    print(f'[bat] ⚠️ type failed: {a} ({e})', flush=True); self.errorlevel = 1
            return None
        if base == 'dir':
            plain = [a for a in args if not a.startswith('/')]
            target = os.path.join(self.cwd, self.winpath(plain[0])) if plain else self.cwd
            return self.shell(f'ls -la "{target}"')
        if base == 'where':
            return self.shell('which ' + ' '.join(args))
        if base == 'start':
            rest = [a for a in args if a.lower() not in ('/b', '/min', '/max')]
            wait = any(a.lower() == '/wait' for a in args)
            rest = [a for a in rest if a.lower() != '/wait']
            if rest and rest[0].startswith('"') and len(rest) > 1: rest = rest[1:]  # window title
            if not rest: return None
            sub = ' '.join(rest)
            if wait: self.exec_line(sub)
            else:
                # background: translate via a child bat-runner if .bat, else shell
                t0 = unq(rest[0]).lower()
                if t0.endswith(('.bat', '.cmd')):
                    p = os.path.join(self.cwd, self.winpath(rest[0]))
                    subprocess.Popen([sys.executable, os.path.abspath(__file__), p] + rest[1:],
                                     cwd=self.cwd, stdout=sys.stdout, stderr=subprocess.STDOUT,
                                     stdin=subprocess.DEVNULL, start_new_session=True)
                    print(f'[bat] started in background: {sub}', flush=True); self.errorlevel = 0
                else:
                    self.shell(self.translate_generic(sub), background=True)
            return None
        if base.endswith(('.bat', '.cmd')) or cmd.endswith(('.bat', '.cmd')):
            return self.do_call(toks)
        if base.endswith('.exe'):
            print(f'[bat] ⚠️ Windows .exe Linux server-e chole na (Wine nai): {toks[0]} — skipped', flush=True)
            self.errorlevel = 9009; return None
        if base in WIN_ONLY:
            print(f'[bat] ⚠️ Windows-only command skipped: {s}', flush=True)
            self.errorlevel = 9009; return None
        # generic: node/npm/npx/python/py/pip/git/curl/ls/... via bash
        return self.shell(self.translate_generic(s), stdin_text)

    def translate_generic(self, s):
        toks = tokens(s)
        if not toks: return s
        first = unq(toks[0]).lower()
        mapping = {'py': sys.executable, 'python': sys.executable, 'python3': sys.executable,
                   'pip': f'{sys.executable} -m pip', 'pip3': f'{sys.executable} -m pip'}
        rest = s[len(toks[0]):]
        if first in mapping:
            s = mapping[first] + rest
        # backslash paths -> forward (quoted or bare, not URLs)
        s = re.sub(r'(?<![\w:])((?:[\w.\-]+\\[\w.\-\\ ]*)+)', lambda m: m.group(1).replace('\\', '/'), s)
        s = s.replace('>nul', '>/dev/null').replace('> nul', '>/dev/null')
        s = s.replace('2>nul', '2>/dev/null').replace('2> nul', '2>/dev/null')
        # unknown command warning instead of bash noise
        head = tokens(s)[0] if tokens(s) else ''
        head_base = os.path.basename(unq(head))
        if head_base and not shutil.which(head_base) and not os.path.exists(os.path.join(self.cwd, head_base)):
            print(f'[bat] ⚠️ unknown/unsupported command skipped: {s}', flush=True)
            self.errorlevel = 9009
            return 'true'
        return s

    def do_set(self, argstr):
        s = argstr.strip()
        if s.lower().startswith('/a '):
            expr = s[3:].strip()
            m = re.match(r'"?([A-Za-z_]\w*)\s*([+\-*/%]?=)\s*(.+?)"?$', expr)
            if m:
                name, op, rhs = m.group(1).upper(), m.group(2), self.expand(m.group(3))
                rhs = re.sub(r'\b([A-Za-z_]\w*)\b', lambda mm: str(self.vars.get(mm.group(1).upper(), '0')), rhs)
                if re.fullmatch(r'[\d\s+\-*/%()]+', rhs):
                    try:
                        val = eval(rhs, {'__builtins__': {}}, {})
                        if op != '=':
                            cur = int(self.vars.get(name, '0') or 0)
                            val = eval(f'{cur}{op[0]}{val}', {'__builtins__': {}}, {})
                        self.vars[name] = str(int(val))
                    except Exception:
                        print(f'[bat] ⚠️ set /a failed: {expr}', flush=True)
                else:
                    print(f'[bat] ⚠️ set /a unsupported: {expr}', flush=True)
            self.errorlevel = 0; return None
        if s.lower().startswith('/p '):
            # set /p VAR=Prompt: — Log Terminal input box theke line nao
            rest = s[3:].strip()
            m = re.match(r'"?([A-Za-z_]\w*)=(.*?)"?$', rest)
            if m:
                prompt = self.expand(m.group(2))
                if prompt:
                    print(prompt, end=' ', flush=True)
                try:
                    line = sys.stdin.readline()
                except Exception:
                    line = ''
                self.vars[m.group(1).upper()] = (line or '').strip()
            self.errorlevel = 0; return None
        m = re.match(r'"?([A-Za-z_]\w*)=(.*?)"?$', s)
        if m:
            name, val = m.group(1).upper(), self.expand(m.group(2))
            if name == 'PATH':
                val = val.replace(';', ':').replace('\\', '/')
                self.env['PATH'] = val
            self.vars[name] = val
            self.errorlevel = 0
        elif s:
            print(f'{s}={self.vars.get(s.upper(), self.env.get(s, ""))}', flush=True)
        return None

    def do_call(self, args):
        if not args: return None
        target = unq(args[0])
        if target.startswith(':'):
            label = target[1:].lower()
            if label not in self.labels:
                print(f'[bat] ⚠️ call label not found: {target}', flush=True); self.errorlevel = 1; return None
            saved_args = self.args
            self.args = [unq(a) for a in args[1:]]
            try:
                self.exec_block(self.labels[label] + 1, len(self.lines))
            except ReturnBat as r:
                self.errorlevel = r.code
            finally:
                self.args = saved_args
            return None
        p = os.path.join(self.cwd, self.winpath(target))
        if not os.path.isfile(p):
            print(f'[bat] ⚠️ bat file not found: {target}', flush=True); self.errorlevel = 1; return None
        sub = Bat(p, [unq(a) for a in args[1:]])
        sub.cwd = self.cwd; sub.vars = self.vars; sub.env = self.env
        self.errorlevel = sub.run()
        self.cwd = sub.cwd
        return None

def main():
    if len(sys.argv) < 2:
        print('usage: bat_runner.py <file.bat> [args...]'); return 2
    if not os.path.isfile(sys.argv[1]):
        print(f'[bat] file not found: {sys.argv[1]}'); return 1
    return Bat(sys.argv[1], sys.argv[2:]).run()

if __name__ == '__main__':
    sys.exit(main())
