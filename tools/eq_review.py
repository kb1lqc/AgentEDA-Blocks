"""Equation review on one local page: tick the equations, press one button, a stamp PR opens. Run by the PERSON who checks.

Used by `python3 tools/equations.py review [<Block>] [--dry-run] [--no-browser]` (docs/spec/equations.md, "Run it").
Same flow as the library's tools/review.py: the page is served on 127.0.0.1 on a random port with a random token in the
URL; tick boxes exist only for NEW, STALE and MACHINE_ONLY equations that have no failed check; the button runs, showing
each command: git status (clean tree, untracked files allowed); git fetch origin; git switch -c
review/<block>-eq-<login>-<YYYYMMDD>[-n] origin/main; tools/equations.py stamp (a refusal switches back and deletes the
branch); tools/verify.py (a failure leaves the branch, uncommitted, for you); git add and commit of the stamped records
files only; git push -u origin <branch>; gh pr create. Then the server exits. Refused when CLAUDECODE is set
(agents never stamp); --dry-run shows the commands and runs none (it is allowed under CLAUDECODE so tests can drive it).
"""

import datetime
import json
import os
import re
import secrets
import shlex
import subprocess
import sys
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

AGENT = ("refused: running inside Claude Code (CLAUDECODE is set); a person must run the review in their own shell "
         "(agents never stamp)")
TICKABLE_STATES = ("NEW", "STALE", "MACHINE_ONLY")
MAX_BODY = 1 << 20
WHO_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")

BAR = """<div id="bar"><button id="go" disabled>Stamp 0 equations and open PR</button>
<button id="done">Done (stop the server)</button><pre id="log" hidden></pre></div>"""
BAR_CSS = ("#bar{position:sticky;bottom:0;background:var(--bg);border-top:2px solid var(--ok);padding:8px 0}"
           "#bar button{font:inherit;padding:6px 14px;margin-right:8px;cursor:pointer}#log{max-height:14em;overflow-y:auto}"
           ".purpose{font-size:1.05em}.eqgrp+p label{display:block}")
BAR_JS = r"""(function(){
var T=document.body.dataset.token, boxes=[].slice.call(document.querySelectorAll('input.tick'));
var go=document.getElementById('go'), log=document.getElementById('log'), done=document.getElementById('done');
function refs(){return boxes.filter(function(b){return b.checked}).map(function(b){return b.getAttribute('data-ref')})}
function update(){var n=refs().length; go.disabled=n===0; go.textContent='Stamp '+n+' equation'+(n===1?'':'s')+' and open PR'}
boxes.forEach(function(b){b.addEventListener('change',update)}); update();
function say(t){log.hidden=false; log.textContent+=t; log.scrollTop=log.scrollHeight}
go.addEventListener('click',async function(){
  var r=refs(); if(!r.length||!confirm('Stamp '+r.length+' equations as checked by you, and open a PR?'))return;
  go.disabled=true; done.disabled=true; boxes.forEach(function(b){b.disabled=true});
  try{var res=await fetch('/stamp?t='+T,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({refs:r})});
    var rd=res.body.getReader(), dec=new TextDecoder();
    for(;;){var c=await rd.read(); if(c.done)break; say(dec.decode(c.value,{stream:true}))}
  }catch(e){say('\n'+e+'\n')}
  var m=/^PR: (https:\/\/\S+)/m.exec(log.textContent);
  if(m){var a=document.createElement('a'); a.href=m[1]; a.textContent='Open the pull request: '+m[1]; log.parentNode.insertBefore(a,log)}
  say('\n(the review server has stopped; run the review again for more equations)\n');
});
done.addEventListener('click',function(){fetch('/done?t='+T,{method:'POST'}).then(function(){say('closed\n')})});
})();"""


def page_with_bar(page):
    """The review page of Repo.page_html with the token placeholder and the stamp button added."""
    assert "<body>" in page and "</body>" in page
    page = page.replace("</style>", BAR_CSS + "</style>", 1).replace("<body>", '<body data-token="{TOKEN}">', 1)
    return page.replace("</body>", BAR + f"<script>{BAR_JS}</script>\n</body>", 1)


def tickable(repo, block):
    """{ref: equation} of the equations of this repo the page shows with a tick box."""
    own, _ = repo.selection(block) if block else (repo.own, [])
    return {e.ref: e for e in own if e.state in TICKABLE_STATES and not e.errors and repo.home[e.id][0] != "library"}


def branch_name(label, login, day, taken):
    base = re.sub(r"[^a-z0-9._/-]", "-", f"review/{label.lower()}-eq-{login.lower()}-{day.strftime('%Y%m%d')}")
    n, name = 1, base
    while name in taken:
        n += 1
        name = f"{base}-{n}"
    return name


def publish(root, refs, files, label, run, emit, today=None, python=sys.executable):
    """Stamp `refs` on a new branch from origin/main and open the PR. files: the records files (repo-relative) the stamps
    change; run(cmd) -> (rc, output) in the repo root; emit(line) shows progress. Returns 0 = PR opened, 1 = stopped."""
    def sh(*cmd):
        emit("$ " + shlex.join(cmd))
        return run(list(cmd))

    def stop(msg, out=""):
        for ln in [x for x in out.splitlines() if x.strip()][:8]:
            emit(ln)
        emit(f"stopped: {msg}")
        return 1

    rc, out = sh("git", "status", "--porcelain")
    if rc:
        return stop("git status failed", out)
    dirty = [ln for ln in out.splitlines() if ln.strip() and not ln.startswith("??")]
    if dirty:
        return stop("the repo has uncommitted changes (" + ", ".join(ln[3:] for ln in dirty[:5]) + "). Commit or stash "
                    "them, then run the review again. Nothing was changed.")
    rc, prev = sh("git", "rev-parse", "--abbrev-ref", "HEAD")
    prev = prev.strip()
    if rc or not prev:
        return stop("cannot read the current branch. Nothing was changed.", prev)
    if prev == "HEAD":
        rc, prev = sh("git", "rev-parse", "HEAD")
        prev = prev.strip()
    rc, login = sh("gh", "api", "user", "--jq", ".login")
    login = login.strip()
    if rc or not WHO_RE.match(login):
        return stop("no GitHub login from gh (run `gh auth login`). Nothing was changed.", login)
    rc, out = sh("git", "fetch", "origin")
    if rc:
        return stop("git fetch origin failed. Nothing was changed.", out)
    rc, out = sh("git", "for-each-ref", "--format=%(refname)", "refs/heads/review/", "refs/remotes/origin/review/")
    taken = {re.sub(r"^refs/(heads|remotes/origin)/", "", ln.strip()) for ln in out.splitlines() if ln.strip()}
    branch = branch_name(label, login, today or datetime.date.today(), taken)
    rc, out = sh("git", "switch", "-c", branch, "origin/main")
    if rc:
        return stop(f"could not create branch {branch}. Nothing was changed.", out)
    rc, out = sh(python, "tools/equations.py", "stamp", "--who", login, *refs)
    for ln in out.strip().splitlines():
        emit(ln)
    if rc:
        r1, o1 = sh("git", "switch", prev)
        r2, o2 = sh("git", "branch", "-D", branch)
        if r1 or r2:
            return stop(f"stamping refused, and the cleanup failed ({(o1 + o2).strip()}): you are on "
                        f"{'?' if r1 else prev}; delete branch {branch} yourself. Nothing was stamped.")
        return stop(f"stamping refused (above). Back on {prev}, branch {branch} deleted. Nothing was stamped.")
    rc, out = sh(python, "tools/verify.py")
    if rc:
        return stop(f"verify failed (above). The stamps are on branch {branch}, not committed: fix and commit them, or "
                    f"discard them with git restore . && git switch {prev}.", out)
    rc, out = sh("git", "status", "--porcelain")
    changed = [ln[3:] for ln in out.splitlines() if ln.strip() and not ln.startswith("??")]
    extra = [p for p in changed if p not in set(files)]
    if rc or extra or not changed:
        return stop(f"unexpected changes ({', '.join(extra) or 'none'}): nothing committed, branch {branch} left for you.", out)
    title = f"{label}: human check of {len(refs)} equations"
    rows = "\n".join(f"- {r}" for r in refs)
    rc, out = sh("git", "add", "--", *sorted(changed))
    if not rc:
        rc, out = sh("git", "commit", "-m", f"{title}\n\nEquations checked on the review page (tools/equations.py review):\n{rows}")
    if rc:
        return stop(f"commit failed: the stamps are on branch {branch}, not committed.", out)
    rc, out = sh("git", "push", "-u", "origin", branch)
    if rc:
        return stop(f"push failed: committed on {branch}; run git push -u origin {branch}, then gh pr create.", out)
    body = f"Equations checked on the review page with tools/equations.py review:\n\n{rows}\n\nStamps only; no other change.\n"
    rc, out = sh("gh", "pr", "create", "--base", "main", "--head", branch, "--title", title, "--body", body)
    url = next((ln.strip() for ln in reversed(out.splitlines()) if ln.strip().startswith("https://")), None)
    if rc or not url:
        return stop(f"gh pr create failed: {branch} is pushed; open the PR on GitHub.", out)
    emit(f"PR: {url}")
    return 0


def real_runner(root):
    def run(cmd):
        try:
            p = subprocess.run(cmd, cwd=root, capture_output=True, text=True)
        except OSError as e:
            return 127, f"cannot start {cmd[0]}: {e}"
        return p.returncode, p.stdout + p.stderr
    return run


def dry_runner(files):
    """Runs nothing: answers each command as a clean, successful run would (clean tree, then the stamped files changed)."""
    state = {"stamped": False}

    def run(cmd):
        out = ""
        if "stamp" in cmd:
            state["stamped"] = True
        elif cmd[:3] == ["git", "status", "--porcelain"] and state["stamped"]:
            out = "".join(f" M {f}\n" for f in files)
        elif cmd[:3] == ["git", "rev-parse", "--abbrev-ref"]:
            out = "main"
        elif cmd[:2] == ["gh", "api"]:
            out = "your-login"
        elif cmd[:3] == ["gh", "pr", "create"]:
            out = "https://github.com/OWNER/AgentEDA-Blocks/pull/0"
        return 0, out
    return run


class App:
    """One page, one stamp job. GET /?t=<token> serves the page; POST /stamp?t=<token> (JSON {"refs": [...]}, only
    tickable refs) streams the job's lines; POST /done?t=<token> stops. Wrong token, Host or Origin: 403."""

    def __init__(self, page, tickable_refs, job):
        self.page, self.tickable, self.job = page, set(tickable_refs), job
        self.token = secrets.token_urlsafe(24)
        self.lock, self.started, self.finished = threading.Lock(), False, threading.Event()
        self.rc = 1
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self.handler())
        self.origin = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.url = f"{self.origin}/?t={self.token}"

    def handler(self):
        app = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, code, text, ctype="text/plain; charset=utf-8"):
                b = text if isinstance(text, bytes) else text.encode()
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(b)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(b)

            def allowed(self, post):
                u = urllib.parse.urlsplit(self.path)
                t = urllib.parse.parse_qs(u.query).get("t", [""])[0]
                ok = secrets.compare_digest(t, app.token) and self.headers.get("Host") == app.origin[7:]
                if post:
                    ok = ok and self.headers.get("Origin", app.origin) == app.origin
                if not ok:
                    self.reply(403, "forbidden")
                return u.path if ok else None

            def do_GET(self):
                path = self.allowed(False)
                if path == "/":
                    self.reply(200, app.page.replace("{TOKEN}", app.token), "text/html; charset=utf-8")
                elif path:
                    self.reply(404, "not found")

            def do_POST(self):
                path = self.allowed(True)
                if path == "/done":
                    with app.lock:
                        if app.started:
                            return self.reply(409, "a stamp run is in progress or done; the server stops on its own")
                    self.reply(200, "stopped")
                    app.finished.set()
                    return
                if path != "/stamp":
                    if path:
                        self.reply(404, "not found")
                    return
                n = int(self.headers.get("Content-Length") or 0)
                if self.headers.get("Content-Type", "").split(";")[0] != "application/json" or not 0 < n <= MAX_BODY:
                    return self.reply(400, "expected a JSON body")
                try:
                    refs = json.loads(self.rfile.read(n))["refs"]
                except (ValueError, KeyError, TypeError):
                    return self.reply(400, 'expected {"refs": [...]}')
                if (not isinstance(refs, list) or not refs or len(set(map(str, refs))) != len(refs)
                        or not all(isinstance(r, str) and r in app.tickable for r in refs)):
                    return self.reply(400, "refs must be distinct equations shown with a tick box")
                with app.lock:
                    if app.started:
                        return self.reply(409, "a stamp run already started; run the review again")
                    app.started = True
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()

                def emit(*lines):
                    for ln in lines:
                        try:
                            self.wfile.write((ln + "\n").encode())
                            self.wfile.flush()
                        except OSError:
                            pass
                        print(ln, flush=True)
                try:
                    app.rc = app.job(refs, emit)
                except Exception as e:  # the page must see why it stopped
                    emit(f"stopped: {type(e).__name__}: {e}")
                    app.rc = 1
                app.finished.set()
        return H

    def serve(self):
        """Serve until the job finishes or Done is pressed; returns the exit code."""
        t = threading.Thread(target=self.server.serve_forever, daemon=True)
        t.start()
        self.finished.wait()
        self.server.shutdown()
        self.server.server_close()
        return 0 if self.rc == 0 or not self.started else 1


def run_review(repo, block, dry_run=False, no_browser=False):
    """Serve the review page for one block (or every block) and run the stamp job. Returns the exit code."""
    if os.environ.get("CLAUDECODE") and not dry_run:
        print(AGENT)
        return 1
    ticks = tickable(repo, block)
    label = block or repo.root.name
    title = f"Equations review: {label}"
    page = page_with_bar(repo.page_html(title, block))
    run = None

    def job(refs, emit):
        files = sorted({str(ticks[r].toml.relative_to(repo.root)) for r in refs})
        nonlocal run
        run = dry_runner(files) if dry_run else real_runner(repo.root)
        if dry_run:
            emit("(dry run: each command is shown, none is run)")
        return publish(repo.root, refs, files, label, run, emit)
    print(f"{len(ticks)} equation(s) can be ticked")
    app = App(page, ticks, job)
    print(f"review page: {app.url}\n(stops after the stamp run, or press Done; Ctrl-C to quit)", flush=True)
    if not no_browser:
        webbrowser.open(app.url)
    try:
        return app.serve()
    except KeyboardInterrupt:
        return 1
