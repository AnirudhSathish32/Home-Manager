import sys; sys.path.insert(0, "/home/anirudh/Documents/Projects/Home-Manager/.runtime/validation-tools")
from vh import *
import shutil, zipfile
W = Path("/tmp/hm-validation")
bundle = W/"fixture-bundle.zip"
try:
    st = start()
    bundle_path = fx.donation_bundle_of(W/"bundle-work", st, "d1.png", "ALPHA CAFE", "donor-x")
    stop(); bundle = Path(bundle_path); note = "real donation bundle built with the repository's own donation fixtures"
except Exception as e:
    try: stop()
    except Exception: pass
    with zipfile.ZipFile(bundle, "w") as z: z.writestr("manifest.json", "{}")
    note = f"fake zip (real bundle build failed: {type(e).__name__})"
print(note, bundle)
def t(label, *args, corpus):
    before = tree_hash(corpus); rc, out = cli(label, *args); print(label, rc, "unchanged", tree_hash(corpus) == before); return rc
t("110-intake-add-into-marked-corpus-refused", "evals.intake", "add", str(W/"marked-outside"), str(bundle), "--donor", "d1", corpus=W/"marked-outside")
t("111-intake-add-donor-synthetic-refused", "evals.intake", "add", str(W/"don"), str(bundle), "--donor", "synthetic", corpus=W/"don")
t("112-synthetic-on-unmarked-existing-corpus-refused", "evals.synthetic", str(W/"unmarked"), corpus=W/"unmarked")
# control: intake add into the unmarked donated corpus works with a real donor id
rc, out = cli("113-intake-add-control-unmarked", "evals.intake", "add", str(W/"don"), str(bundle), "--donor", "donor-c"); print("control add rc", rc)
(EVID/"114-bundle-note.txt").write_text(note + "\n")
