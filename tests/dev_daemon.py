"""Developer check of the conversion service without the website."""
import os, shutil, sys, tempfile, threading, time, subprocess
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import spool
from app.daemon import Daemon
from app.formats import detect

samples = Path(sys.argv[1]); mem = int(sys.argv[2]) if len(sys.argv) > 2 else 4096
jobs = tempfile.mkdtemp(prefix="jobs-")
spool.prepare(jobs)

def submit(name, target, **extra):
    jid = spool.new_id(); jd = spool.job_dir(jobs, jid)
    os.makedirs(os.path.join(jd, "in"))
    src = samples / name; fmt = detect(str(src), name); ext = os.path.splitext(name)[1]
    shutil.copy(src, os.path.join(jd, "in", "source" + ext))
    spool.write_json(os.path.join(jd, "job.json"), dict(id=jid, src_file="source" + ext, src_fmt=fmt, target=target, langs="fra+eng", max_pages=200, title="t", memory_mb=mem, **extra))
    spool.enqueue(jobs, jid)
    return jid

def wait(jid, limit=120):
    t = time.time()
    while time.time() - t < limit:
        st = spool.read_status(jobs, jid) or {}
        if st.get("state") in spool.FINAL and not spool.is_running(jobs, jid):
            return st
        time.sleep(0.1)
    return {"state": "timeout-in-test"}

d = Daemon(jobs, workers=2, timeout=120)
stop = threading.Event(); th = threading.Thread(target=d.run_forever, args=(stop,), daemon=True); th.start()
ids = {n: submit(n, t) for n, t in [("scan.pdf", "docx"), ("note.txt", "pdf"), ("photo.jpg", "txt"), ("classeur.xlsx", "pdf"), ("doc.docx", "epub"), ("diapos.pptx", "pdf")]}
for n, jid in ids.items():
    st = wait(jid); jd = spool.job_dir(jobs, jid)
    left = sorted(os.listdir(jd))
    print(f"{n:14s} {st.get('state'):6s} {st.get('size', st.get('message'))}  reste dans le dossier: {left}")
# cancel while running
jid = submit("scan.pdf", "docx"); time.sleep(1.2)
open(os.path.join(spool.job_dir(jobs, jid), "cancel"), "w").close(); time.sleep(1.0)
print("annulation: dossier supprimé =", not os.path.exists(spool.job_dir(jobs, jid)))
# too slow
d.timeout = 1
jid = submit("scan.pdf", "docx"); st = wait(jid, 30)
print("trop long :", st, sorted(os.listdir(spool.job_dir(jobs, jid))))
stop.set(); th.join(5)
time.sleep(0.3)
left = subprocess.run("ps -eo pid,sess,cmd | grep -E 'app.worker|soffice|tesseract' | grep -v grep", shell=True, capture_output=True, text=True).stdout.strip()
print("processus restants:", left or "aucun")
print("tickets:", os.listdir(os.path.join(jobs, "queue")), os.listdir(os.path.join(jobs, "running")))
shutil.rmtree(jobs)
