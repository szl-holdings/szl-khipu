#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# (c) 2026 Lutar, Stephen P. - SZL Holdings - ORCID 0009-0001-0110-4173
"""LoRA SFT of a Qwen3.5 base on the frontier openprob mix (pinned HF revision). Assistant-only loss on the final turn."""
import datetime, hashlib, json, math, os, random, re, sys, threading, time
OUT = os.environ.get("FT_OUT", "/tmp/ft")
BASE = os.environ["FT_BASE"]
REPO = os.environ["FT_REPO"]
MIX_REPO = os.environ.get("MIX_REPO", "SZLHOLDINGS/szl-frontier-openprob-mix-v1")
MIX_REV = os.environ["MIX_REV"]
MIX_SHA = os.environ["MIX_SHA"]
EPOCHS = int(os.environ.get("FT_EPOCHS", "1")); LR = float(os.environ.get("FT_LR", "1e-4"))
TOK_BUDGET = int(os.environ.get("FT_TOK_BUDGET", "8192")); ACCUM = int(os.environ.get("FT_ACCUM", "2"))
MAXLEN = int(os.environ.get("FT_MAXLEN", "1024")); SEED = 1234
TARGETS = ["q_proj", "k_proj", "v_proj", "o_proj"]
DEV = os.environ.get("FT_DEVICE", "cuda")
CE_CHUNK = int(os.environ.get("FT_CE_CHUNK", "512"))
RUN = os.environ.get("FRONTIER_RUN", "")
SFX = ("_" + RUN) if RUN else ""
DRY = bool(os.environ.get("FT_DRY"))
MAX_ROWS = int(os.environ.get("FT_MAX_ROWS", "0"))
SOURCES_RE = os.environ.get("FT_SOURCES_RE", "")          # narrow mix: keep only rows whose src_dataset matches
SOURCE_CAP = int(os.environ.get("FT_SOURCE_CAP", "0"))     # per-source cap (seeded), 0 = none
STRIP_CITE = bool(os.environ.get("FT_STRIP_CITE"))         # drop catalog URLs/database citations from targets
CITE = re.compile(r"\s*(?:Source: \S+|See the references in \S+|\(it is recorded as open in the formal-conjectures database, snapshot \w+\))", re.I)
# Probe-topic leak filter applied at load time (prep's blocklist missed some surface forms, e.g. "Euler's constant").
# Any row touching a heldout-v2 topic is dropped from training, whatever its source; counts go in the receipt.
LEAK = re.compile(r"riemann hypothesis|goldbach|\bhelfgott\b|twin prime|\byitang\b|collatz|3n ?\+ ?1|legendre'?s conjecture|perfect numbers?|lonely runner|hadamard|union[- ]closed|frankl|schanuel|gilbreath|\bbeal (?:conjecture|prize)\b|graceful|reconstruction conjecture|[cč]ern[yý]|navier|\botelbayev\b|birch|swinnerton|\bbhargava\b|p ?(?:vs\.?|versus|=|≠|!=) ?np|hodge conjecture|wall[–-]sun[–-]sun|mersenne|lehmer|totient|euler[–-]mascheroni|euler'?s constant|catalan'?s constant|ap[eé]ry|(?:π|\\?pi) ?\+ ?e\b|\be ?\+ ?(?:π|\\?pi)|fermat'?s last|\bwiles\b|poincar|\bperelman\b|four[- ]colou?r|\bappel\b|\bhaken\b|kepler conjecture|\bhales\b|catalan'?s conjecture|mih[aă]ilescu|mordell|\bfaltings\b|bounded gaps|prime gaps|bieberbach|de branges|green[–-]tao|arithmetic progressions? (?:of|in) (?:the )?primes|sensitivity conjecture|duffin|koukoulopoulos|\bmaynard\b|millennium prize|clay (?:mathematics )?institute|dark matter|matter[–-]antimatter|baryon asymmetry|baryogenesis|linear [ab]\b|indus script|consciousness|dark energy|abiogenesis|origin of life|quantum gravity|hubble tension|hubble constant|anaesthe|anesthe|measurement problem|rongorongo|cosmic rays?|function of sleep|why (?:do )?we sleep|\bventris\b|\bchampollion\b|hieroglyph|\bhiggs\b|helicobacter|\bligo\b|gravitational waves?|\bradium\b|ζ ?\(5\)|zeta ?\(5\)|ζ ?\(3\)|zeta ?\(3\)|π\^e|pi\^e|e\^π|e\^pi|gelfond|n\^2 ?\+ ?1|n² ?\+ ?1|landau'?s problems|dirichlet|ramsey number|r\(5, ?5\)|r\(4, ?4\)|chromatic number of the plane|de grey|hadwiger[–-]nelson|kissing number|musin|sphere packing|viazovska|e8 lattice|leech lattice|sunflower|alweiss|busy beaver|hilbert'?s (?:tenth|10th|twelfth|12th)|matiyasevich|perfect cuboid|euler brick|normal number|champernowne|\bshor\b|factoring integers|integer factori[sz]ation|graph isomorphism|babai|unique games|\baks\b|primality test|matrix multiplication|strassen|voynich|knorozov|maya script|mayan script|neutrino mass|neutrino oscillation|kajita|strong cp|axion|lamb shift|continuum hypothesis|halvorsen|okafor|lindqvist|mbeki|iwaki|brandvold|ravenscroft|teixeira|nakamura|marchetti|abernathy", re.I)
os.makedirs(OUT, exist_ok=True)
LOG_PATH = os.path.join(OUT, "train_log.txt")
def log(*a):
    with open(LOG_PATH, "a") as fh: fh.write(time.strftime("%H:%M:%S ") + " ".join(str(x) for x in a) + "\n")
    print(*a, flush=True)
def now(): return datetime.datetime.now(datetime.timezone.utc).isoformat()
def sha(b): return hashlib.sha256(b).hexdigest()
def read_bytes(p):
    with open(p, "rb") as fh: return fh.read()

def render_msgs(tok, msgs):
    try: out = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True, enable_thinking=False)
    except TypeError: out = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
    if not isinstance(out, str):
        ids = out["input_ids"] if hasattr(out, "keys") else out
        if hasattr(ids, "tolist"): ids = ids.tolist()
        if ids and isinstance(ids[0], list): ids = ids[0]
        out = tok.decode(ids)
    return out

def sel_loss(model, ids, att, lab):
    """Causal-LM loss computing lm_head only on supervised positions (vocab ~248k makes full logits the memory peak)."""
    import torch
    base = model.get_base_model()
    inner, head = getattr(base, "model", None), getattr(base, "lm_head", None)
    if inner is None or head is None:
        if not getattr(sel_loss, "warned", False):
            print("SEL_LOSS_FALLBACK full-logits loss", flush=True); sel_loss.warned = True
        return model(input_ids=ids, attention_mask=att, labels=lab).loss
    from torch.utils.checkpoint import checkpoint
    h = inner(input_ids=ids, attention_mask=att).last_hidden_state
    tgt = lab[:, 1:]
    mask = tgt != -100
    hs, ts = h[:, :-1][mask], tgt[mask]
    total = hs.new_zeros((), dtype=torch.float32)
    for i in range(0, hs.shape[0], CE_CHUNK):
        total = total + checkpoint(lambda a, b: torch.nn.functional.cross_entropy(head(a).float(), b, reduction="sum"),
                                   hs[i:i + CE_CHUNK], ts[i:i + CE_CHUNK], use_reentrant=False)
    return total / max(1, hs.shape[0])


def heartbeat(api, stop):
    while not stop.wait(600):
        try: api.upload_file(path_or_fileobj=os.path.join(OUT, "train_log.txt"), path_in_repo=f"progress/train_log{SFX}.txt", repo_id=REPO, commit_message="progress")
        except Exception as e: log("HEARTBEAT_FAIL", repr(e)[:200])

def main():
    import torch, transformers, peft
    from transformers import AutoModelForCausalLM, AutoTokenizer
    from peft import LoraConfig, get_peft_model
    from huggingface_hub import HfApi, model_info, snapshot_download, hf_hub_download
    tok_hf = os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN")
    api = HfApi(token=tok_hf); stop = threading.Event()
    if not DRY:
        api.create_repo(REPO, private=True, exist_ok=True)
        threading.Thread(target=heartbeat, args=(api, stop), daemon=True).start()
    random.seed(SEED); torch.manual_seed(SEED)
    p = os.environ.get("FT_LOCAL_MIX") or hf_hub_download(MIX_REPO, "train.jsonl", repo_type="dataset", revision=MIX_REV, token=tok_hf)
    raw = read_bytes(p)
    if sha(raw) != MIX_SHA: raise SystemExit(f"MIX_SHA_MISMATCH {sha(raw)}")
    rows_all = [json.loads(l) for l in raw.decode().splitlines() if l.strip()]
    leak_drop = {}
    rows = []
    for r in rows_all:
        if LEAK.search(" ".join(m["content"] for m in r["messages"])):
            leak_drop[r.get("src_dataset", "?")] = leak_drop.get(r.get("src_dataset", "?"), 0) + 1
        else:
            rows.append(r)
    n_after_leak = len(rows)
    src_kept = {}
    if SOURCES_RE:
        rx = re.compile(SOURCES_RE, re.I)
        rng_src = random.Random(SEED)
        rows = [r for r in rows if rx.search(r.get("src_dataset", ""))]
        rng_src.shuffle(rows)
        if SOURCE_CAP:
            capped, cnt = [], {}
            for r in rows:
                k = r.get("src_dataset", "?")
                if cnt.get(k, 0) < SOURCE_CAP:
                    cnt[k] = cnt.get(k, 0) + 1; capped.append(r)
            rows = capped
        for r in rows: src_kept[r.get("src_dataset", "?")] = src_kept.get(r.get("src_dataset", "?"), 0) + 1
        log("narrow sources", json.dumps(src_kept))
    n_cite = 0
    if STRIP_CITE:
        for r in rows:
            m = r["messages"][-1]
            new = CITE.sub("", m["content"]).strip()
            if new != m["content"]: n_cite += 1; m["content"] = new
        log("citations stripped from", n_cite, "targets")
    if MAX_ROWS: rows = rows[:MAX_ROWS]
    log("leak_filter dropped", sum(leak_drop.values()), "kept", n_after_leak, "after source filter, cap and row limit", len(rows))
    if os.environ.get("FT_LOCAL_BASE"):
        base_rev, base_dir = "local", os.environ["FT_LOCAL_BASE"]
    else:
        base_rev = model_info(BASE, token=tok_hf).sha
        base_dir = snapshot_download(BASE, revision=base_rev, token=tok_hf)
    tok = AutoTokenizer.from_pretrained(base_dir)
    model = AutoModelForCausalLM.from_pretrained(base_dir, dtype=torch.bfloat16, device_map=DEV)
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    model.enable_input_require_grads()
    model = get_peft_model(model, LoraConfig(r=32, lora_alpha=64, lora_dropout=0.05, target_modules=TARGETS, task_type="CAUSAL_LM"))
    trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
    end_id = tok.convert_tokens_to_ids("<|im_end|>")
    ex, dropped = [], 0
    for r in rows:
        ms = r["messages"]
        last = max(i for i, m in enumerate(ms) if m["role"] == "assistant")
        pr = tok(render_msgs(tok, ms[:last]), add_special_tokens=False)["input_ids"]
        an = tok(ms[last]["content"], add_special_tokens=False)["input_ids"] + [end_id]
        if len(pr) + len(an) > MAXLEN or not an: dropped += 1; continue
        ex.append((pr + an, [-100] * len(pr) + an))
    log("kernels", os.environ.get("FT_KERNELS", "unknown"), "run", RUN or "-", "ce_chunk", CE_CHUNK)
    log("examples", len(ex), "dropped_overlength", dropped, "trainable", trainable, "device", torch.cuda.get_device_name(0) if DEV == "cuda" else DEV)
    def batches():
        order = list(range(len(ex))); random.shuffle(order)
        order.sort(key=lambda i: len(ex[i][0]) // 64 + random.random())
        out, cur, mx = [], [], 0
        for i in order:
            L = len(ex[i][0])
            if cur and max(mx, L) * (len(cur) + 1) > TOK_BUDGET:
                out.append(cur); cur, mx = [], 0
            cur.append(i); mx = max(mx, L)
        if cur: out.append(cur)
        random.shuffle(out); return out
    plan = [batches() for _ in range(EPOCHS)]
    total = sum(math.ceil(len(b) / ACCUM) for b in plan)
    log("micro_batches", sum(len(b) for b in plan), "optimizer_steps_planned", total)
    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=LR, weight_decay=0.0)
    warm = max(10, total // 50)
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min(1.0, (s + 1) / warm) * max(0.05, 1 - s / max(1, total)))
    pad = tok.pad_token_id if tok.pad_token_id is not None else tok.eos_token_id
    model.train(); step, micro, losses, t0, toks = 0, 0, [], time.time(), 0
    oom_windows, oom_micro, window_rows = 0, 0, 0
    for ep, bl in enumerate(plan):
        micro = 0
        for bi, b in enumerate(bl):
            L = max(len(ex[i][0]) for i in b)
            ids = torch.tensor([ex[i][0] + [pad] * (L - len(ex[i][0])) for i in b], device=DEV)
            lab = torch.tensor([ex[i][1] + [-100] * (L - len(ex[i][1])) for i in b], device=DEV)
            att = torch.tensor([[1] * len(ex[i][0]) + [0] * (L - len(ex[i][0])) for i in b], device=DEV)
            try:
                loss = sel_loss(model, ids, att, lab) / ACCUM
                loss.backward(); micro += 1; toks += int(att.sum()); window_rows += len(b)
            except (torch.OutOfMemoryError, RuntimeError) as err:
                if "out of memory" not in str(err).lower():
                    raise
                # Drop the whole accumulation window: its partial gradients are not trustworthy after an OOM.
                del ids, lab, att
                opt.zero_grad(set_to_none=True); torch.cuda.empty_cache()
                # Count every row whose gradient is discarded: earlier micro-batches in this window plus the one that failed.
                oom_windows += 1; oom_micro += window_rows + len(b); micro = 0; window_rows = 0
                log("OOM_SKIP window", oom_windows, "micro_len", L, "rows", len(b))
                if oom_windows > 25: raise
                continue
            if micro % ACCUM == 0 or bi == len(bl) - 1:
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                opt.step(); sched.step(); opt.zero_grad(); step += 1; window_rows = 0
                losses.append(round(float(loss) * ACCUM, 4))
                if step % 10 == 0 or step == total:
                    el = time.time() - t0
                    log("step", step, "/", total, "ep", ep, "loss", losses[-1], "tok/s", round(toks / el, 1), "eta_min", round(el / step * (total - step) / 60, 1), "mem_gb", round((torch.cuda.max_memory_allocated() if DEV == "cuda" else 0) / 1e9, 1))
    stop.set()
    final = os.path.join(OUT, "final"); model.save_pretrained(final); tok.save_pretrained(final)
    # PEFT writes an auto card whose base_model is the local snapshot path; the Hub rejects that metadata.
    ac = os.path.join(final, "adapter_config.json")
    with open(ac) as fh: cfgj = json.load(fh)
    cfgj["base_model_name_or_path"] = BASE
    with open(ac, "w") as fh: json.dump(cfgj, fh, indent=2)
    if os.path.exists(os.path.join(final, "README.md")): os.remove(os.path.join(final, "README.md"))
    receipt = {"schema": "szl.train.receipt/v1", "status": "MEASURED", "promotion": "HOLD", "energy": "NOT_MEASURED", "signature": "UNSIGNED",
               "finished_at": now(), "seconds": round(time.time() - t0, 1), "base": {"repo": BASE, "revision": base_rev},
               "data": {"repo": MIX_REPO, "revision": MIX_REV, "train_sha256": MIX_SHA, "rows_in_file": len(rows_all), "rows_after_leak_filter": n_after_leak, "rows_after_source_filter": len(rows),
                        "leak_filter_dropped": leak_drop, "narrow_sources_re": SOURCES_RE, "narrow_source_cap": SOURCE_CAP,
                        "narrow_rows_per_source": src_kept, "citations_stripped": n_cite, "leak_filter_regex_sha256": sha(LEAK.pattern.encode()), "examples": len(ex), "dropped_overlength": dropped},
               "hparams": {"lora_r": 32, "lora_alpha": 64, "lora_dropout": 0.05, "targets": TARGETS, "epochs": EPOCHS, "lr": LR, "token_budget_per_micro": TOK_BUDGET,
                           "grad_accum": ACCUM, "max_len": MAXLEN, "seed": SEED, "optimizer_steps": step, "loss_on": "final assistant turn only", "gradient_checkpointing": True},
               "loss": {"first": losses[0] if losses else None, "last": losses[-1] if losses else None, "mean_last_50": round(sum(losses[-50:]) / max(1, len(losses[-50:])), 4), "curve_every_10": losses[::10]},
               "kernels": os.environ.get("FT_KERNELS", "unknown"),
               "oom_skipped_windows": oom_windows, "oom_skipped_rows": oom_micro, "ce_chunk": CE_CHUNK, "run": RUN,
               "throughput_tok_s": round(toks / max(1, time.time() - t0), 1), "trainable_params": trainable,
               "adapter_sha256": sha(read_bytes(os.path.join(final, "adapter_model.safetensors"))),
               "hardware": {"gpu": torch.cuda.get_device_name(0) if DEV == "cuda" else DEV, "max_mem_gb": round((torch.cuda.max_memory_allocated() if DEV == "cuda" else 0) / 1e9, 2)},
               "versions": {"torch": torch.__version__, "transformers": transformers.__version__, "peft": peft.__version__}}
    with open(os.path.join(final, "train_receipt.json"), "w") as fh: json.dump(receipt, fh, indent=1)
    if DRY:
        log("DRY: skipping upload"); return 0
    card = (f"---\nbase_model: {BASE}\nlibrary_name: peft\ntags:\n- lora\n- sft\n- abstention\n- open-problems\n---\n\n# {REPO.split('/')[-1]}\n\n"
            f"Private LoRA (q/k/v/o, r=32) over {BASE} trained on SZLHOLDINGS/szl-frontier-openprob-mix-v1 @ {MIX_REV[:12]}. "
            "Training MEASURED; promotion HOLD until the held-out receipts under eval/ are reviewed. See final/train_receipt.json.\n")
    with open(os.path.join(final, "README.md"), "w") as fh: fh.write(card)
    for attempt in range(4):
        try:
            api.upload_folder(repo_id=REPO, folder_path=final, path_in_repo="final", commit_message="adapter + train receipt")
            api.upload_file(path_or_fileobj=card.encode(), path_in_repo="README.md", repo_id=REPO, commit_message="card")
            log("UPLOADED", REPO); return 0
        except Exception as e:
            log("UPLOAD_RETRY", attempt, repr(e)[:300]); time.sleep(120)
    return 4  # adapter saved locally; eval still runs, upload retried by the entry

if __name__ == "__main__":
    try: rc = main()
    except Exception:
        import traceback; log("CRASH", traceback.format_exc()[-3000:]); rc = 2
    sys.exit(rc)
