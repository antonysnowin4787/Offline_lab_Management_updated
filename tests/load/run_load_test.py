"""Load test: a full lab of simulated students against a real server.

Run from the project folder (the database must be running; needs Node.js):

    venv\\Scripts\\python tests\\load\\run_load_test.py
    venv\\Scripts\\python tests\\load\\run_load_test.py --students 80 --minutes 3

It creates throwaway classrooms ZZLOAD1.. with one teacher each and
"zzload..." students, starts its own server on 127.0.0.1 (port 5098, saved
files in a temporary folder), lets the simulated students log in at once,
type, save, run programs and trigger the odd warning while the teachers watch,
then prints the timings and deletes everything it created.
"""
import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

PASSWORD = "zz-load-pass-1"
PREFIX = "zzload"

SERVER = r"""
import sys
sys.path.insert(0, sys.argv[1])
import app as lab
lab.create_app()
if len(sys.argv) > 4:                       # --profile: write where the server's time went
    import cProfile, pstats
    prof = cProfile.Profile()
    prof.enable()
    def dump(path=sys.argv[3], after=float(sys.argv[4])):
        lab.socketio.sleep(after)
        prof.disable()
        with open(path, "w", encoding="utf-8") as f:
            pstats.Stats(prof, stream=f).sort_stats("cumulative").print_stats(45)
            pstats.Stats(prof, stream=f).sort_stats("tottime").print_stats(30)
    lab.socketio.start_background_task(dump)
lab.socketio.run(lab.app, host="127.0.0.1", port=int(sys.argv[2]), debug=False,
                 allow_unsafe_werkzeug=True, log_output=False)
"""


def plan(n_students, n_classes):
    classes = []
    per = -(-n_students // n_classes)
    for c in range(1, n_classes + 1):
        ids = [f"{PREFIX}{c}-{i:02d}" for i in range(1, per + 1)][: n_students - per * (c - 1)]
        classes.append({"code": f"ZZLOAD{c}", "teacher": f"{PREFIX}_teacher{c}", "students": ids})
    return classes


def cleanup(lab):
    with lab.get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT id FROM classrooms WHERE code LIKE 'ZZLOAD%%'")
        ids = [r[0] for r in cur.fetchall()]
        if ids:
            cur.execute("DELETE FROM announcements WHERE classroom_id = ANY(%s)", (ids,))
        cur.execute("DELETE FROM announcement_reads WHERE student_id LIKE %s", (PREFIX + "%",))
        cur.execute("DELETE FROM versions WHERE session_id IN (SELECT id FROM sessions WHERE student_id LIKE %s)",
                    (PREFIX + "%",))
        cur.execute("DELETE FROM sessions WHERE student_id LIKE %s", (PREFIX + "%",))
        cur.execute("DELETE FROM students WHERE student_id LIKE %s", (PREFIX + "%",))
        cur.execute("DELETE FROM classrooms WHERE code LIKE 'ZZLOAD%%'")
        cur.execute("DELETE FROM teachers WHERE username LIKE %s", (PREFIX + "%",))
        conn.commit()


def create(lab, classes):
    cleanup(lab)
    pw = lab.hash_password(PASSWORD)
    with lab.get_db() as conn:
        cur = conn.cursor()
        for c in classes:
            cur.execute("INSERT INTO teachers (username, password_hash, display_name) VALUES (%s,%s,%s) RETURNING id",
                        (c["teacher"], pw, "Load " + c["teacher"]))
            tid = cur.fetchone()[0]
            cur.execute("INSERT INTO classrooms (name, code, teacher_id) VALUES (%s,%s,%s) RETURNING id",
                        ("Load " + c["code"], c["code"], tid))
            cid = cur.fetchone()[0]
            for sid in c["students"]:
                cur.execute("""INSERT INTO students (student_id, password_hash, name, classroom_id, is_pre_registered)
                               VALUES (%s,%s,%s,%s,TRUE)""", (sid, pw, "Load " + sid, cid))
        conn.commit()


def wait_for_port(port, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.3)
    raise RuntimeError("server did not start")


def watch(proc, samples, stop):
    # The venv's python.exe is a launcher that starts the real interpreter as a child,
    # so measure the whole process tree.
    root = psutil.Process(proc.pid)
    procs = {}
    while not stop.is_set():
        try:
            for p in [root] + root.children(recursive=True):
                if p.pid not in procs:
                    procs[p.pid] = p
                    p.cpu_percent()
        except psutil.Error:
            return
        time.sleep(1)
        cpu = mem = 0
        for p in list(procs.values()):
            try:
                cpu += p.cpu_percent()
                mem += p.memory_info().rss / 2**20
            except psutil.Error:
                procs.pop(p.pid, None)
        samples.append((cpu, mem))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--students", type=int, default=80)
    ap.add_argument("--classes", type=int, default=4)
    ap.add_argument("--minutes", type=float, default=2)
    ap.add_argument("--keys-per-sec", type=float, default=4, help="typing speed per student while typing")
    ap.add_argument("--run-every", type=float, default=45, help="seconds between program runs per student")
    ap.add_argument("--login-spread", type=float, default=5, help="seconds over which everyone logs in")
    ap.add_argument("--port", type=int, default=5098)
    ap.add_argument("--keep-log", action="store_true", help="print the server's output at the end")
    ap.add_argument("--profile", metavar="FILE", help="write a CPU profile of the server to FILE")
    args = ap.parse_args()

    if not shutil.which("node"):
        sys.exit("Node.js is needed for the simulated browsers.")
    home = tempfile.mkdtemp(prefix="labload_home_")
    os.environ["USERPROFILE"] = os.environ["HOME"] = home     # saved files go to the temp folder
    import app as lab

    classes = plan(args.students, args.classes)
    create(lab, classes)
    server = None
    log_path = Path(home) / "server.log"
    try:
        env = dict(os.environ, PYTHONUNBUFFERED="1")
        with open(log_path, "w", encoding="utf-8") as log:
            extra = [str(Path(args.profile).resolve()), str(args.minutes * 60)] if args.profile else []
            server = subprocess.Popen([sys.executable, "-c", SERVER, str(ROOT), str(args.port)] + extra,
                                      cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
        wait_for_port(args.port)
        samples, stop = [], threading.Event()
        threading.Thread(target=watch, args=(server, samples, stop), daemon=True).start()

        cfg = {
            "base": f"http://127.0.0.1:{args.port}", "password": PASSWORD,
            "durationSec": args.minutes * 60, "keysPerSec": args.keys_per_sec,
            "runEverySec": args.run_every, "loginSpreadSec": args.login_spread, "violationChance": 0.1,
            "teachers": [{"username": c["teacher"], "code": c["code"]} for c in classes],
            "students": [{"id": s, "code": c["code"]} for c in classes for s in c["students"]],
        }
        print(f"Simulating {args.students} students in {args.classes} classes for {args.minutes:g} min...",
              flush=True)
        out = subprocess.run(["node", str(Path(__file__).with_name("simulate.mjs")), json.dumps(cfg)],
                             capture_output=True, text=True, encoding="utf-8")
        stop.set()
        if out.returncode != 0 or not out.stdout.strip():
            print(out.stdout, out.stderr)
            sys.exit("simulation failed")
        result = json.loads(out.stdout.strip().splitlines()[-1])
        cpu = [s[0] for s in samples] or [0]
        mem = [s[1] for s in samples] or [0]
        result["server_cpu_percent"] = {"avg": round(sum(cpu) / len(cpu)), "max": round(max(cpu))}
        result["server_memory_mb"] = {"start": round(mem[0]), "max": round(max(mem)), "end": round(mem[-1])}
        with lab.get_db() as conn:
            cur = conn.cursor()
            cur.execute("SELECT COUNT(*) FROM versions v JOIN sessions s ON s.id = v.session_id "
                        "WHERE s.student_id LIKE %s", (PREFIX + "%",))
            result["versions_saved"] = cur.fetchone()[0]
        log_text = log_path.read_text(encoding="utf-8", errors="replace")
        problems = [l for l in log_text.splitlines()
                    if any(w in l for w in ("Error", "error", "Traceback", "❌", "failed"))]
        result["server_error_lines"] = len(problems)
        report(result, problems, log_text if args.keep_log else None)
    finally:
        if server:
            server.terminate()
            try:
                server.wait(10)
            except subprocess.TimeoutExpired:
                server.kill()
        cleanup(lab)
        shutil.rmtree(home, ignore_errors=True)


def report(r, problems, log_text):
    def line(name, key):
        v = r[key]
        if not v["n"]:
            return f"  {name:<34} (none)"
        return f"  {name:<34} p50 {v['p50']:>6} ms   p95 {v['p95']:>6} ms   max {v['max']:>6} ms   (n={v['n']})"
    print()
    print(f"Ran {r['seconds']} s")
    print(line("Login", "login_ms"))
    print(line("Open workspace page", "page_ms"))
    print(line("Live connection", "connect_ms"))
    print(line("Keystroke saved and confirmed", "keystroke_echo_ms"))
    print(line("Teacher sees the keystroke", "teacher_sees_typing_ms"))
    print(line("Run a program", "run_ms"))
    print(f"  Keystrokes sent {r['keystrokes']}, snapshots {r['snapshots']}, versions saved {r['versions_saved']}, "
          f"warnings {r['violations']}")
    print(f"  Program runs {r['runs']}, wrong output {r['runs_wrong']}")
    print(f"  Teacher updates {r['teacher_events']}, avg {r['teacher_avg_kb']} KB, max {r['teacher_max_kb']} KB")
    print(f"  Server CPU avg {r['server_cpu_percent']['avg']}% max {r['server_cpu_percent']['max']}%, "
          f"memory {r['server_memory_mb']['start']} -> {r['server_memory_mb']['max']} MB")
    print(f"  Dropped connections {r['disconnects']}, client errors {len(r['errors'])}, "
          f"server error lines {r['server_error_lines']}")
    for e in r["errors"][:10]:
        print("    client:", e)
    for p in problems[:10]:
        print("    server:", p[:200])
    if log_text:
        print(log_text[-5000:])
    print()
    print(json.dumps(r))


if __name__ == "__main__":
    main()
