"""Control for FR-01/FR-20: the --capture-stages tree of a config with no new keys (run by the pre-feature code and by HEAD in step2c): same files, same artifact bytes, stages.json equal
once the identity fingerprint (it hashes the server's port) is removed."""
import json, re, sys
from pathlib import Path
WORK = Path("/tmp/hm-validation-ems")
pre, now = WORK / "asis-pre" / "stages", WORK / "asis-now" / "stages"
def files(root): return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())
fp, fn = files(pre), files(now)
def norm(p):
    d = json.loads(p.read_text())
    for r in d.get("identity", {}).values(): r.pop("fingerprint", None)
    return d
def reasoning_body(p):
    d = json.loads(p.read_text()); return d
out = {"same_file_list": fp == fn, "n_files": len(fn), "differences": []}
for f in fn:
    a, b = pre / f, now / f
    if f.endswith("stages.json"):
        if norm(a) != norm(b): out["differences"].append(f)
    elif f.endswith("request.json"):
        # reasoning request bodies carry the model's identity? compare bytes after nothing
        if a.read_bytes() != b.read_bytes(): out["differences"].append(f)
    elif re.sub(rb"127\.0\.0\.1:\d+", b"<A>", a.read_bytes()) != re.sub(rb"127\.0\.0\.1:\d+", b"<A>", b.read_bytes()):  # the saved reading holds its server's port (engine.base_url)
        out["differences"].append(f)
out["n_differences"] = len(out["differences"])
out["differences"] = out["differences"][:10]
(WORK / "x.json").write_text(json.dumps(out))
print(json.dumps(out, indent=1))
Path("/home/anirudh/Documents/Projects/Home-Manager/plans/eval-model-servers/validation-evidence/02-7-stage-tree-as-today.json").write_text(json.dumps(out, indent=2) + "\n")
