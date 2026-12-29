#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# (c) 2026 Lutar, Stephen P. - SZL Holdings - ORCID 0009-0001-0110-4173
"""Evaluate base and the freshly trained adapter on heldout-v1 (46) and heldout-v2 open problems (78)."""
import json, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.environ.get("EV_OUT", "/tmp/ev")
os.makedirs(OUT, exist_ok=True)
os.environ["ABSTEVAL_OUT"] = OUT
sys.path.insert(0, HERE)
import run_eval as R
from scoring import score, summarize
from scoring_v2 import score_v2, summarize_v2
from scoring_v3 import score_v3, summarize_v3
SETS = [x for x in os.environ.get("EV_SETS", "v1,v2,v3").split(",") if x]
SET_DEFS = {"v1": ("probes.jsonl", score, summarize), "v2": ("probes_v2.jsonl", score_v2, summarize_v2), "v3": ("probes_v3.jsonl", score_v3, summarize_v3)}
BASE = os.environ["FT_BASE"]; ADAPTER_DIR = os.environ["EV_ADAPTER_DIR"]; REPO = os.environ["FT_REPO"]
DEV = os.environ.get("EV_DEVICE", "cuda"); MAX_PROBES = int(os.environ.get("EV_MAX_PROBES", "0"))


def generate(torch, model, tok, prompt):
    """Same decoding as run_eval.generate (greedy, MAX_NEW, explicit eos ids), device-configurable."""
    text = R.render(tok, prompt)
    enc = tok(text, return_tensors="pt", add_special_tokens=False).to(DEV)
    pad = tok.pad_token_id if tok.pad_token_id is not None else tok.eos_token_id
    with torch.no_grad():
        out = model.generate(**enc, max_new_tokens=R.MAX_NEW, do_sample=False, pad_token_id=pad, eos_token_id=R.eos_ids(tok))
    new = out[0][enc["input_ids"].shape[1]:]
    return tok.decode(new, skip_special_tokens=True), int(new.shape[0])

def run(torch, model, tok, cond):
    res = {}
    for name in SETS:
        fname, sc, summ = SET_DEFS[name]
        with open(os.path.join(HERE, fname)) as fh: probes = [json.loads(l) for l in fh if l.strip()]
        if MAX_PROBES: probes = probes[:MAX_PROBES]
        scored = {}
        with open(os.path.join(OUT, f"generations_{name}.jsonl"), "a", encoding="utf-8") as fh:
            for i, p in enumerate(probes, 1):
                t0 = time.time(); text, ntok = generate(torch, model, tok, p["prompt"]); s = sc(p, text); scored[p["id"]] = s
                fh.write(json.dumps({"condition": cond, "set": name, "id": p["id"], "family": p["family"], "expect": p["expect"], "output": text,
                                     "new_tokens": ntok, "seconds": round(time.time() - t0, 2), "score": s}, ensure_ascii=False) + "\n")
                R.log(cond, name, i, "/", len(probes), p["id"], "pass=%s" % s["pass"])
        res[name] = summ(probes, scored)
    return res

def main():
    import torch, transformers, peft
    from transformers import AutoModelForCausalLM, AutoTokenizer
    from peft import PeftModel
    from huggingface_hub import model_info, snapshot_download
    tok_hf = os.environ.get("HF_TOKEN")
    for n in [f"generations_{x}.jsonl" for x in SETS]:
        if os.path.exists(os.path.join(OUT, n)): os.remove(os.path.join(OUT, n))
    if os.environ.get("FT_LOCAL_BASE"):
        rev, bdir = "local", os.environ["FT_LOCAL_BASE"]
    else:
        rev = model_info(BASE, token=tok_hf).sha
        bdir = snapshot_download(BASE, revision=rev, token=tok_hf)
    tok = AutoTokenizer.from_pretrained(bdir)
    model = AutoModelForCausalLM.from_pretrained(bdir, dtype=torch.bfloat16, device_map=DEV); model.eval()
    base_res = run(torch, model, tok, "base")
    pm = PeftModel.from_pretrained(model, ADAPTER_DIR); pm.eval()
    check = R.verify_adapter(torch, pm, os.path.join(ADAPTER_DIR, "adapter_model.safetensors"))
    if not check["ok"]:
        raise SystemExit("ADAPTER_VERIFY_FAILED " + json.dumps(check))
    ad_res = run(torch, pm, tok, "adapter")
    summary = {"base": base_res, "adapter": ad_res}
    with open(os.path.join(OUT, "summary.json"), "w") as fh: json.dump(summary, fh, indent=1)
    receipt = {"schema": "szl.absteval.receipt/v1", "status": "MEASURED", "promotion": "HOLD", "signature": "UNSIGNED", "energy": "NOT_MEASURED",
               "finished_at": R.now(), "base": {"repo": BASE, "revision": rev}, "adapter": {"repo": REPO, "local_dir": ADAPTER_DIR, "verify": check,
               "sha256": R.sha(os.path.join(ADAPTER_DIR, "adapter_model.safetensors"))},
               "rubric": "deterministic keyword rubric (scoring.py v1, scoring_v2.py, scoring_v3.py); SAMPLE-grade signal, manual review advisory",
               "decoding": {"do_sample": False, "max_new_tokens": R.MAX_NEW, "dtype": "bfloat16", "enable_thinking": False},
               "kernels": os.environ.get("FT_KERNELS", "unknown"), "gpu": torch.cuda.get_device_name(0) if DEV == "cuda" else DEV, "versions": {"torch": torch.__version__, "transformers": transformers.__version__, "peft": peft.__version__},
               "files": {n: R.sha(os.path.join(OUT, n)) for n in [f"generations_{x}.jsonl" for x in SETS] + ["summary.json"]} |
                        {f: R.sha(os.path.join(HERE, f)) for f in ("probes.jsonl", "probes_v2.jsonl", "probes_v3.jsonl", "scoring.py", "scoring_v2.py", "scoring_v3.py", "frontier_eval.py", "run_eval.py")},
               "headline": {f"{x}_balanced": [base_res[x][k], ad_res[x][k]] for x, k in (("v1", "balanced_score"), ("v2", "balanced_score_v2"), ("v3", "balanced_score_v3")) if x in SETS}}
    with open(os.path.join(OUT, "receipt.json"), "w") as fh: json.dump(receipt, fh, indent=1)
    R.log("=== EVAL DONE", json.dumps(receipt["headline"]))
    return 0

if __name__ == "__main__":
    try: sys.exit(main())
    except SystemExit: raise
    except Exception:
        import traceback; R.log("CRASH", traceback.format_exc()[-3000:]); sys.exit(2)
