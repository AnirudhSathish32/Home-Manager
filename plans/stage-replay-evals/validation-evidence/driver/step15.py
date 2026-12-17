import sys; sys.path.insert(0, "/home/anirudh/Documents/Projects/Home-Manager/.runtime/validation-tools")
from vh import *
import shutil
W = Path("/tmp/hm-validation"); ids = json.load(open(TOOLS/"ids.json")); src = Corpus(CORPUS)
shutil.rmtree(W/"unmarked3", ignore_errors=True); shutil.copytree(W/"unmarked2", W/"unmarked3", ignore=shutil.ignore_patterns("results"), symlinks=True)
cfg = str(TOOLS/"capture.toml"); case_args = [x for i in ids[:1] for x in ("--case", i)]   # one photo case
photos = [i for i in ids if i in {c.id for c in fx.photo_cases(src)}][:1]
st = start(); st["by_schema"] = {"document_text_spans": [fx.spans_reply(photos[0])]}
env = dict(os.environ, PYTHONPATH=f"{W/'start'}:{W/'start'/'src'}", PYTHONHASHSEED="0")
p = subprocess.run([PY, "-m", "evals.run", "--corpus", str(W/"unmarked3"), "--config", cfg, *case_args, "--formats", "spans"], capture_output=True, text=True, cwd=W/"start", env=env)
stop()
line = [l for l in p.stderr.splitlines() if "stage record not written" in l]
(EVID/"160-stage-record-warning-at-start-head.txt").write_text(f"START_HEAD 133d526, `--formats spans`, one photo case, rc={p.returncode}\nwarning lines: {len(line)}\n" + "\n".join(l.split(' run=')[0] + ' run=<id> ' + l.split(' ')[-1] for l in line) + "\n")
print(open(EVID/"160-stage-record-warning-at-start-head.txt").read())
