"""Item 2a: documents run of a mixed candidate M (vision on fake openai B reading spotting, reasoning on fake LM Studio A), L (LM Studio only), R (reasoning_thinking=false)."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import harness as h
esf, fx = h.esf, h.fx

ids = h.sub_ids(with_pdf=True)
outdir = h.WORK / "mixed-docs"
with esf.servers(("A", "B"), owned_by={"B": "llamacpp"}) as s:
    mask = h.Mask(s)
    cfg = h.write_config(h.WORK / "mixed.toml", s.A.url,
        {"name": "M", "vision": "paddle-ocr-vl", "vision_url": s.B.url, "vision_provider": "openai", "vision_thinking": False,
         "reading_format": "spotting", "temperature": 0, "reasoning": "synthetic-reasoner"},
        {"name": "L", "vision": "synthetic-vision", "reasoning": "synthetic-reasoner"},
        {"name": "R", "vision": "synthetic-vision", "reasoning": "synthetic-reasoner", "reasoning_thinking": False},
        sampling="temperature = 0.1")
    photo = [fx.vision_reply(c) for c in ids[:2]]
    h.script(s.A, by_schema={"document_transcription": photo * 2})
    h.script(s.B, raw_outputs=[esf.spotting_answer(esf.TWO_ROWS)] * 40)
    args = ["--corpus", h.CORPUS, "--config", cfg, *h.case_args(ids), "--capture-stages"]
    res = h.cli("evals.run", *args)
    h.record("02-1", "documents-mixed-run", mask, ["evals.run", *args], res)
    print(res[0], res[1][-1500:], res[2][-800:])
    order = [(e[0], e[1], e[2], e[3], e[4].decode() if e[4] else "") for e in s.order.since(0)]
    json.dump({"order": order, "status": {str(k): v for k, v in s.order.status.items()}, "ports": {str(x.port): x.label for x in s}, "ids": ids}, open(h.WORK / "mixed-docs-order.json", "w"))
    runs = h.run_dirs(h.CORPUS / "results")
    print(runs)
