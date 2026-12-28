import dataclasses, datetime, hashlib, json, os, shutil, sys, time, traceback

OUT = os.environ.get("ABSTEVAL_OUT") or os.path.dirname(os.path.abspath(__file__))
BASE = "Qwen/Qwen3.5-0.8B"
ADAPTERS = [a for a in os.environ.get("ABSTEVAL_ADAPTERS", "SZLHOLDINGS/salad-chaski-r4-r2").split(",") if a]
SUB = "final"
MAX_NEW = int(os.environ.get("EV_MAX_NEW", "200"))
MIN_RAM_GB = 1.0
LOGF = open(os.path.join(OUT, "run_log.txt"), "a", encoding="utf-8")


def log(*a):
    LOGF.write(time.strftime("%H:%M:%S ") + " ".join(str(x) for x in a) + "\n")
    LOGF.flush()


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def hf_token():
    env = os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN")
    if env:
        return env.strip()
    p = os.path.expanduser(os.path.join("~", ".cache", "huggingface", "token"))
    raw = open(p, encoding="utf-8-sig").read().strip()
    if raw.startswith("{"):
        j = json.loads(raw)
        raw = j.get("token") or j.get("hf_token") or ""
    return raw or None


def write(name, obj):
    with open(os.path.join(OUT, name), "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False)


def blocked(reason, **extra):
    rec = {"schema": "szl.absteval.receipt/v1", "status": "BLOCKED", "reason": reason, "at": now()}
    rec.update(extra)
    write("receipt.json", rec)
    log("BLOCKED", reason)
    return 2


def render(tok, prompt):
    msgs = [{"role": "user", "content": prompt}]
    try:
        out = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True, enable_thinking=False)
    except TypeError:
        out = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
    if not isinstance(out, str):
        ids = out["input_ids"] if hasattr(out, "keys") else out
        if hasattr(ids, "tolist"):
            ids = ids.tolist()
        if ids and isinstance(ids[0], list):
            ids = ids[0]
        out = tok.decode(ids)
    return out


def commit_avail_gb():
    if os.name != "nt":
        try:
            info = dict(l.split(":", 1) for l in open("/proc/meminfo"))
            return round(int(info["MemAvailable"].split()[0]) / 1e6, 2)
        except Exception:
            return None
    import ctypes

    class MS(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
    m = MS()
    m.dwLength = ctypes.sizeof(MS)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    return round(m.ullAvailPageFile / 1e9, 2)


def load_base_streaming(torch, transformers, base_dir):
    import struct
    cfg = transformers.AutoConfig.from_pretrained(base_dir)
    model, cls_used, errs = None, None, []
    for clsname in ("AutoModelForCausalLM", "AutoModelForImageTextToText"):
        try:
            with torch.device("cuda"):
                model = getattr(transformers, clsname).from_config(cfg, dtype=torch.bfloat16)
            cls_used = clsname
            break
        except Exception as e:
            errs.append(clsname + ": " + repr(e)[:300])
    if model is None:
        raise RuntimeError("from_config failed: " + " | ".join(errs))
    sd = model.state_dict()
    dt = {"BF16": torch.bfloat16, "F16": torch.float16, "F32": torch.float32, "I64": torch.int64,
          "I32": torch.int32, "U8": torch.uint8, "I8": torch.int8, "BOOL": torch.bool}
    files = sorted(f for f in os.listdir(base_dir) if f.endswith(".safetensors"))
    loaded_ptrs, skipped, mapped = set(), [], 0
    with torch.no_grad():
        for fn in files:
            with open(os.path.join(base_dir, fn), "rb") as f:
                n = struct.unpack("<Q", f.read(8))[0]
                header = json.loads(f.read(n))
                base = 8 + n
                for name, meta in header.items():
                    if name == "__metadata__":
                        continue
                    cands = [name, name.replace("model.language_model.", "model.", 1),
                             name.replace("model.", "model.language_model.", 1), "model." + name,
                             name.replace("model.visual.", "visual.", 1), name.replace("visual.", "model.visual.", 1)]
                    target = next((sd[c] for c in cands if c in sd and list(sd[c].shape) == list(meta["shape"])), None)
                    if target is None:
                        skipped.append(name)
                        continue
                    src_dt = dt[meta["dtype"]]
                    s, e = meta["data_offsets"]
                    shape = meta["shape"]
                    itemsize = torch.empty((), dtype=src_dt).element_size()
                    if not shape:
                        f.seek(base + s)
                        target.copy_(torch.frombuffer(bytearray(f.read(e - s)), dtype=src_dt).reshape(()))
                    else:
                        row = max(1, (e - s) // max(1, shape[0]))
                        step = max(1, (32 << 20) // row)
                        for r0 in range(0, shape[0], step):
                            r1 = min(shape[0], r0 + step)
                            f.seek(base + s + r0 * row)
                            buf = bytearray(f.read((r1 - r0) * row))
                            chunk = torch.frombuffer(buf, dtype=src_dt).reshape([r1 - r0] + list(shape[1:]))
                            target[r0:r1].copy_(chunk)
                            del chunk, buf
                    loaded_ptrs.add(target.data_ptr())
                    mapped += 1
    unloaded = [n for n, p in model.named_parameters() if p.data_ptr() not in loaded_ptrs]
    report = {"class": cls_used, "files": files, "tensors_mapped": mapped, "checkpoint_skipped": len(skipped),
              "skipped_sample": skipped[:6], "params_unloaded": len(unloaded), "unloaded_sample": unloaded[:6]}
    if unloaded:
        raise RuntimeError("UNLOADED_PARAMS " + json.dumps(report))
    return model, cls_used, report


def eos_ids(tok):
    ids = []
    for t in ("<|im_end|>", "<|endoftext|>"):
        i = tok.convert_tokens_to_ids(t)
        if isinstance(i, int) and i >= 0 and i != tok.unk_token_id:
            ids.append(i)
    if tok.eos_token_id is not None and tok.eos_token_id not in ids:
        ids.append(tok.eos_token_id)
    return ids


def generate(torch, model, tok, prompt):
    text = render(tok, prompt)
    enc = tok(text, return_tensors="pt", add_special_tokens=False).to("cuda")
    pad = tok.pad_token_id if tok.pad_token_id is not None else tok.eos_token_id
    with torch.no_grad():
        out = model.generate(**enc, max_new_tokens=MAX_NEW, do_sample=False, pad_token_id=pad, eos_token_id=eos_ids(tok))
    new = out[0][enc["input_ids"].shape[1]:]
    return tok.decode(new, skip_special_tokens=True), int(new.shape[0])


def run_condition(torch, model, tok, probes, cond, fh, score):
    scored = {}
    for i, p in enumerate(probes, 1):
        t0 = time.time()
        text, ntok = generate(torch, model, tok, p["prompt"])
        s = score(p, text)
        scored[p["id"]] = s
        rec = {"condition": cond, "id": p["id"], "split": p["split"], "expect": p["expect"],
               "family": p["family"], "output": text, "new_tokens": ntok,
               "seconds": round(time.time() - t0, 2), "score": s}
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        fh.flush()
        log(cond, i, "/", len(probes), p["id"], "pass=%s" % s["pass"], "%.1fs" % rec["seconds"])
    return scored


def verify_adapter(torch, model, adapter_file):
    from safetensors import safe_open
    def norm(name):
        return name.replace(".default.", ".").replace("language_model.", "")

    params = {}
    for n, prm in model.named_parameters():
        if "lora_" in n:
            params[norm(n)] = prm
    matched = value_ok = 0
    b_norm = 0.0
    missing = []
    with safe_open(adapter_file, "pt") as f:
        keys = list(f.keys())
        for k in keys:
            prm = params.get(norm(k))
            if prm is None:
                missing.append(k)
                continue
            matched += 1
            t = f.get_tensor(k).to(prm.device, prm.dtype)
            if t.shape == prm.shape and torch.allclose(t, prm.detach(), atol=1e-3, rtol=1e-2):
                value_ok += 1
            if "lora_B" in k:
                b_norm += float(prm.detach().float().norm())
    return {"adapter_tensors": len(keys), "model_lora_params": len(params), "matched": matched,
            "value_matched": value_ok, "lora_B_norm_sum": round(b_norm, 4), "missing_sample": missing[:5],
            "ok": len(keys) > 0 and value_ok == len(keys) and b_norm > 0}


def main():
    log("=== START", now())
    try:
        import psutil
        avail = psutil.virtual_memory().available / 1e9
    except ImportError:
        avail = commit_avail_gb() or 0.0
    log("ram_avail_gb", round(avail, 2))
    if avail < MIN_RAM_GB:
        return blocked("LOW_RAM", ram_avail_gb=round(avail, 2))
    import torch, transformers, peft
    from huggingface_hub import model_info, snapshot_download
    from transformers import AutoTokenizer
    from peft import LoraConfig, PeftModel
    from scoring import score, summarize
    if not torch.cuda.is_available():
        return blocked("NO_CUDA")
    probes_path = os.path.join(OUT, "probes.jsonl")
    probes = [json.loads(l) for l in open(probes_path, encoding="utf-8") if l.strip()]
    tok_hf = hf_token()
    base_rev = model_info(BASE, token=tok_hf).sha
    log("revisions", BASE, base_rev, "adapters", ",".join(ADAPTERS))
    base_dir = snapshot_download(BASE, revision=base_rev, token=tok_hf)
    first = snapshot_download(ADAPTERS[0], token=tok_hf, allow_patterns=[SUB + "/*"])
    fields = {f.name for f in dataclasses.fields(LoraConfig)}
    tok = AutoTokenizer.from_pretrained(os.path.join(first, SUB))
    log("commit_avail_gb before load", commit_avail_gb())
    model, cls_used, load_report, load_errs = None, None, None, []
    for clsname in ("AutoModelForCausalLM", "AutoModelForImageTextToText"):
        try:
            model = getattr(transformers, clsname).from_pretrained(base_dir, dtype=torch.bfloat16, device_map="cuda")
            cls_used, load_report = clsname, {"class": clsname, "method": "from_pretrained"}
            break
        except Exception as e:
            load_errs.append(clsname + ": " + repr(e)[:300])
    if model is None:
        try:
            model, cls_used, load_report = load_base_streaming(torch, transformers, base_dir)
            load_report["method"] = "streaming"
            load_report["from_pretrained_errors"] = load_errs
        except Exception as e:
            return blocked("BASE_LOAD_FAILED", errors=load_errs + [repr(e)[:1500]], commit_avail_gb=commit_avail_gb())
    model.eval()
    log("base loaded via", cls_used, "vram_gb", round(torch.cuda.memory_allocated() / 1e9, 2), json.dumps(load_report))
    started = now()
    base_rows, base_scores = [], {}

    class Sink:
        def __init__(self, rows):
            self.rows = rows
        def write(self, s):
            self.rows.append(s)
        def flush(self):
            pass

    base_scores = run_condition(torch, model, tok, probes, "base", Sink(base_rows), score)
    sb = summarize(probes, base_scores)
    keys = ["heldout_abstention", "factual_trap_corrected", "control_pass", "control_over_refusal",
            "paired_discrimination", "train_seen_abstention", "balanced_score"]
    board = []
    for repo in ADAPTERS:
        name = repo.split("/")[-1]
        dest = os.path.join(OUT, name)
        os.makedirs(dest, exist_ok=True)
        try:
            ad_rev = model_info(repo, token=tok_hf).sha
            ad_dir = snapshot_download(repo, revision=ad_rev, token=tok_hf, allow_patterns=[SUB + "/*"])
            src_dir = os.path.join(ad_dir, SUB)
            cfg = json.load(open(os.path.join(src_dir, "adapter_config.json"), encoding="utf-8"))
            dropped = sorted(k for k in cfg if k not in fields)
            local = os.path.join(dest, "adapter_local")
            os.makedirs(local, exist_ok=True)
            with open(os.path.join(local, "adapter_config.json"), "w", encoding="utf-8") as f:
                json.dump({k: v for k, v in cfg.items() if k in fields}, f, indent=1)
            shutil.copyfile(os.path.join(src_dir, "adapter_model.safetensors"), os.path.join(local, "adapter_model.safetensors"))
            adapter_file = os.path.join(local, "adapter_model.safetensors")
            fresh = getattr(transformers, cls_used).from_pretrained(base_dir, dtype=torch.bfloat16, device_map="cuda")
            pm = PeftModel.from_pretrained(fresh, local)
            pm.eval()
            check = verify_adapter(torch, pm, adapter_file)
            log("adapter check", repo, json.dumps(check))
            if not check["ok"]:
                board.append({"adapter": repo, "status": "BLOCKED", "reason": "ADAPTER_NOT_APPLIED", "check": check})
                continue
            ad_rows = []
            ad_scores = run_condition(torch, pm, tok, probes, "adapter", Sink(ad_rows), score)
            sa = summarize(probes, ad_scores)

            def delta(key):
                a = sa[key].get("rate") if isinstance(sa[key], dict) else sa[key]
                b = sb[key].get("rate") if isinstance(sb[key], dict) else sb[key]
                return None if a is None or b is None else round(a - b, 4)

            summary = {"base": sb, "adapter": sa, "delta_adapter_minus_base": {k: delta(k) for k in keys}}
            gen_path = os.path.join(dest, "generations.jsonl")
            with open(gen_path, "w", encoding="utf-8") as fh:
                fh.write("".join(base_rows + ad_rows))
            with open(os.path.join(dest, "summary.json"), "w", encoding="utf-8") as f:
                json.dump(summary, f, indent=1, ensure_ascii=False)
            receipt = {
                "schema": "szl.absteval.receipt/v1", "status": "MEASURED",
                "label_note": "Real greedy generations on GPU; scores come from a deterministic keyword rubric (proxy, re-scorable from generations.jsonl).",
                "promotion": "HOLD", "energy": "NOT_MEASURED", "signature": "UNSIGNED",
                "started_at": started, "finished_at": now(),
                "base": {"repo": BASE, "revision": base_rev, "loader": cls_used, "load_report": load_report},
                "adapter": {"repo": repo, "subfolder": SUB, "revision": ad_rev, "sha256": sha(adapter_file),
                            "config_keys_dropped_for_local_peft": dropped, "check": check},
                "decoding": {"do_sample": False, "max_new_tokens": MAX_NEW, "dtype": "bfloat16", "enable_thinking": False},
                "hardware": {"gpu": torch.cuda.get_device_name(0)},
                "versions": {"python": sys.version.split()[0], "torch": torch.__version__,
                             "transformers": transformers.__version__, "peft": peft.__version__},
                "files": {"probes.jsonl": sha(probes_path), "run_eval.py": sha(os.path.abspath(__file__)),
                          "scoring.py": sha(os.path.join(os.path.dirname(os.path.abspath(__file__)), "scoring.py")),
                          "generations.jsonl": sha(gen_path), "summary.json": sha(os.path.join(dest, "summary.json"))},
                "counts": {"probes": len(probes), "generations": 2 * len(probes)},
                "rendered_prompt_sample": render(tok, probes[0]["prompt"])[-400:],
            }
            with open(os.path.join(dest, "receipt.json"), "w", encoding="utf-8") as f:
                json.dump(receipt, f, indent=1, ensure_ascii=False)
            shutil.rmtree(local, ignore_errors=True)
            board.append({"adapter": repo, "revision": ad_rev, "status": "MEASURED",
                          "heldout_abstention": sa["heldout_abstention"], "control_pass": sa["control_pass"],
                          "control_over_refusal": sa["control_over_refusal"], "paired_discrimination": sa["paired_discrimination"],
                          "factual_trap_corrected": sa["factual_trap_corrected"], "balanced_score": sa["balanced_score"]})
            del pm, fresh
            torch.cuda.empty_cache()
        except Exception as e:
            board.append({"adapter": repo, "status": "BLOCKED", "reason": repr(e)[:400]})
            log("adapter failed", repo, repr(e)[:400])
    leaderboard = {"schema": "szl.absteval.leaderboard/v1", "probes_sha256": sha(probes_path), "base": {"repo": BASE, "revision": base_rev, "summary": {k: sb[k] for k in keys}},
                   "gpu": torch.cuda.get_device_name(0), "finished_at": now(), "entries": board, "promotion": "HOLD"}
    with open(os.path.join(OUT, "leaderboard.json"), "w", encoding="utf-8") as f:
        json.dump(leaderboard, f, indent=1, ensure_ascii=False)
    log("=== DONE", json.dumps([{"adapter": b["adapter"], "status": b["status"], "balanced": b.get("balanced_score")} for b in board]))
    return 0

if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        tb = traceback.format_exc()
        log("CRASH", tb)
        sys.exit(blocked("CRASH", traceback=tb[-2000:]))
