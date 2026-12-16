"""SC-14 / FR-13 independent spot checks: replies built here (esf.spotting_answer + literal strings from the contract's FX-SPOT), parsed with the real parse_reply; expected values written from the contract."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import harness as h
esf = h.esf
from home_manager.documents.format_parsers import parse_reply
from home_manager.documents.vision_layout import usable

def tok(v): return "".join(f"<|LOC_{x}|>" for x in v)
def parse(t, attempt="main"): return parse_reply("spotting", attempt, t)
def rows(p): return [[c["text"] for c in r["cells"]] for r in p.rows]
def pieces(p): return [(s["text"], s["box"]) for s in p.spans]
two = esf.spotting_answer(esf.TWO_ROWS)
R = {}
p = parse(two)
R["two-rows rows"] = rows(p) == [["Bottled Water", "2.50"], ["Total", "2.50"]]
R["two-rows boxes"] = pieces(p) == [("Bottled Water", [50, 100, 400, 130]), ("2.50", [800, 102, 900, 128]), ("Total", [50, 200, 160, 230]), ("2.50", [800, 200, 900, 230])]
R["tables empty"] = list(getattr(p, "tables", []) or []) == []
R["same reply twice equal"] = parse(two) == parse(two)
R["rescue parses as main"] = parse(two, "rescue") == p
# seven tokens between the rows: unusable box, own row after the piece before it, noted
seven = esf.spotting_answer(esf.TWO_ROWS[:2]) + "\nTip" + tok([10, 20, 30, 40, 50, 60, 70]) + "\n" + esf.spotting_answer(esf.TWO_ROWS[2:])
ps = parse(seven)
R["seven tokens: unusable + noted + own row"] = (("Tip", None) in pieces(ps)) and rows(ps) == [["Bottled Water", "2.50"], ["Tip"], ["Total", "2.50"]] and any("usable position" in n for n in ps.notes)
# zero-area quad
zero = two + "\nVoid" + tok([300, 300, 300, 340, 300, 340, 300, 300])
pz = parse(zero)
R["zero-area: kept unusable"] = [b for t, b in pieces(pz) if t == "Void"] and not usable([b for t, b in pieces(pz) if t == "Void"][0]) and any("usable position" in n for n in pz.notes)
# blank piece dropped
blank = esf.spotting_answer(esf.TWO_ROWS[:2]) + "\n  " + tok([1, 2, 3, 4, 5, 6, 7, 8]) + "\n" + esf.spotting_answer(esf.TWO_ROWS[2:])
R["blank piece dropped (page equals two-rows)"] = parse(blank) == p
# CR/LF in a text read as spaces
crlf = "Bottled\r\nWater" + tok([50, 100, 400, 100, 400, 130, 50, 130])
R["crlf -> spaces"] = pieces(parse(crlf)) == [("Bottled  Water", [50, 100, 400, 130])]
# tilted quad: enclosing box
R["tilted -> enclosing box"] = pieces(parse("Total" + tok([100, 200, 300, 180, 305, 230, 105, 250]))) == [("Total", [100, 180, 305, 250])]
# annotated and marker-carrying replies give the two-row page
R["annotated == plain"] = parse(esf.spotting_answer(esf.TWO_ROWS, "annotated")) == p
R["markers + </s> == plain"] = parse(esf.spotting_answer(esf.TWO_ROWS, "markers")) == p
R["no separator between pieces == plain"] = parse(esf.spotting_answer(esf.TWO_ROWS, separator="")) == p
# failures: three fixed messages; none quotes the reply
def err(t):
    try: parse(t); return None
    except Exception as e: return type(e).__name__, str(e)
R["no-loc"] = err("PRIVATE-X-1 Bottled Water 2.50")
R["begin-end only"] = err("PRIVATE-X-2 Bottled<|LOC_BEGIN|><|LOC_END|>")
R["markers only"] = err("<|LOC_BEGIN|><|LOC_END|></s>")
R["only-blank piece"] = err(" \r\n " + tok([50, 100, 400, 100, 400, 130, 50, 130]))
R["whitespace only"] = err("   ")
R["no message quotes the reply"] = all(v is None or "PRIVATE" not in v[1] for k, v in R.items() if k in ("no-loc", "begin-end only", "markers only", "only-blank piece", "whitespace only"))
h.write_json("12", "parser-direct", R)
print(json.dumps(R, indent=1, default=str))
