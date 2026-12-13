import sys; sys.path.insert(0, "/home/anirudh/Documents/Projects/Home-Manager/.runtime/validation-tools")
from vh import *
import shutil, copy, hashlib
from evals import synthetic
from evals.corpus import write_json
W = Path("/tmp/hm-validation"); E = W/"pdfe2"; shutil.rmtree(E, ignore_errors=True)
src = Corpus(CORPUS); bank = fx.sub_ids(src)[2]; tgt = Corpus.create(E)
document = fx.documents_by_case()[bank]; pages = copy.deepcopy(document["layout"])
by_y = {}
for x, y, text in pages[0]["items"]: by_y.setdefault(y, []).append((x, y, text))
rows = [items for items in by_y.values() if len(items) >= 3]
victim = sorted(rows[3], key=lambda it: it[0])[-1]    # the amount (rightmost item) of one transaction row
pages[0]["items"] = [it for it in pages[0]["items"] if tuple(it) != tuple(victim)]
fx.copy_case(src, bank, tgt)
case_id = hashlib.sha256(b"validation-pdf-defect").hexdigest()[:16]
folder = tgt.case_folder("synthetic", case_id); shutil.copytree(src.case(bank).folder, folder); synthetic.write_layout_pdf(pages, folder/"original.pdf")
info = json.loads((folder/"case.json").read_text()); info["case_id"] = case_id; write_json(folder/"case.json", info)
fx.mark_synthetic(tgt)
st = start(); st["by_schema"] = {}
rc, out = cli("135-capture-amount-line-defect", "evals.run", "--corpus", str(E), "--config", str(TOOLS/"capture.toml")); cap = sorted((E/"results").glob("*"))[-1]
rep = (cap/"report.md").read_text()
sect = rep.split("### Amount lines of text PDFs, counted at each boundary", 1)[1].split("###", 1)[0]; whr = rep.split("## Where to look", 1)[1].split("\n## ", 1)[0]
rc2, out2 = cli("136-pdf-replay-amount-line-defect", "evals.replay", "--corpus", str(E), "--run", cap.name, "--stage", "pdf")
stop()
rep2 = sorted((E/"results").glob("*"))[-1]
(EVID/"137-amount-line-defect-boundary-and-where-to-look.txt").write_text("PLANTED: the amount item of one transaction row removed from the PDF's text layer (truth.json keeps the printed line)\nCAPTURE: BOUNDARY\n" + fx.mask_ids(sect) + "\nWHERE TO LOOK\n" + fx.mask_ids(whr) + "\n")
print(fx.mask_ids(sect)); print(fx.mask_ids(whr)[:900])
