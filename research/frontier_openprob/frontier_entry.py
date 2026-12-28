#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# (c) 2026 Lutar, Stephen P. - SZL Holdings - ORCID 0009-0001-0110-4173
"""Salad entry. FRONTIER_STAGE=prep|train|eval (eval scores an adapter already on the Hub, no training). Idempotent via DONE markers on HF; exits when finished (restart_policy never)."""
import json, os, subprocess, sys, time, traceback
WORK = "/tmp/absteval"

def up(api, repo, local, remote, rtype="model"):
    for a in range(4):
        try:
            api.upload_file(path_or_fileobj=local, path_in_repo=remote, repo_id=repo, repo_type=rtype, commit_message=remote); return True
        except Exception as e:
            print("UPLOAD_RETRY", remote, a, repr(e)[:200], flush=True); time.sleep(60)
    return False

def kernels():
    """Try flash-linear-attention (Triton, no deps pulled). Keep it only if a tiny real-architecture train+generate step passes."""
    probe = [sys.executable, os.path.join(WORK, "fla_probe.py")]
    base_ok = subprocess.call(probe, cwd=WORK, timeout=900) == 0
    subprocess.call([sys.executable, "-m", "pip", "install", "-q", "--no-deps", "flash-linear-attention", "fla-core", "einops"])
    fla_ok = subprocess.call(probe, cwd=WORK, timeout=900) == 0
    if not fla_ok:
        subprocess.call([sys.executable, "-m", "pip", "uninstall", "-y", "-q", "flash-linear-attention", "fla-core"])
    status = "fla" if fla_ok else ("torch_reference" if base_ok else "torch_reference_probe_failed")
    print("KERNELS", status, flush=True)
    return status


def main():
    from huggingface_hub import HfApi
    tok = os.environ.get("HF_TOKEN"); api = HfApi(token=tok)
    stage = os.environ["FRONTIER_STAGE"]
    if stage == "prep":
        mix = os.environ.get("MIX_REPO", "SZLHOLDINGS/szl-frontier-openprob-mix-v1")
        try:
            if api.file_exists(mix, "PREP_DONE.json", repo_type="dataset"): print("PREP_ALREADY_DONE", flush=True); return
        except Exception:
            pass  # best effort: if the Hub cannot answer, run prep anyway
        rc = subprocess.call([sys.executable, os.path.join(WORK, "prep.py")], cwd=WORK, timeout=3 * 3600)
        print("PREP_RC", rc, flush=True)
        if rc != 0:
            api.create_repo(mix, repo_type="dataset", private=True, exist_ok=True)
            up(api, mix, "/tmp/prep/prep_log.txt", "BLOCKED_prep_log.txt", "dataset")
        return
    repo = os.environ["FT_REPO"]; run = os.environ.get("FRONTIER_RUN", ""); sfx = ("_" + run) if run else ""
    tag = "eval/frontier-v1" + (("-" + run) if run else "")
    api.create_repo(repo, private=True, exist_ok=True)
    try:
        if api.file_exists(repo, tag + "/DONE.json"): print("ALREADY_DONE", flush=True); return
    except Exception:
        pass  # best effort: if the Hub cannot answer, run anyway; a rerun only rewrites this run's eval folder
    if stage == "eval":
        from huggingface_hub import snapshot_download
        sub = os.environ.get("EV_ADAPTER_SUBDIR", "final")
        local = snapshot_download(repo, allow_patterns=[sub + "/*"], token=tok, local_dir="/tmp/ft_hub")
        adapter_dir = os.path.join(local, sub)
        if not os.path.exists(os.path.join(adapter_dir, "adapter_config.json")):
            up(api, repo, json.dumps({"status": "BLOCKED", "reason": "ADAPTER_NOT_FOUND " + sub}).encode(), tag + "/DONE.json"); return
        os.environ["FT_KERNELS"] = kernels()
        eval_and_upload(api, repo, tag, adapter_dir); return
    kstat = kernels()
    os.environ["FT_KERNELS"] = kstat
    rc = subprocess.call([sys.executable, os.path.join(WORK, "train_frontier.py")], cwd=WORK, timeout=6 * 3600, env=dict(os.environ, FT_OUT="/tmp/ft"))
    print("TRAIN_RC", rc, flush=True)
    up(api, repo, "/tmp/ft/train_log.txt", "train_log" + sfx + ".txt")
    if rc == 4:
        # train_frontier.py saved the adapter but could not upload it. Retry to the same final/ path the eval stage reads;
        # if it still fails, record BLOCKED rather than measuring an adapter that is not on the Hub.
        try:
            api.upload_folder(repo_id=repo, folder_path="/tmp/ft/final", path_in_repo="final", commit_message="adapter (entry retry)")
            print("ADAPTER_UPLOADED_BY_ENTRY", flush=True)
            rc = 0
        except Exception as e:
            print("ADAPTER_UPLOAD_STILL_FAILING", repr(e)[:300], flush=True)
            up(api, repo, json.dumps({"status": "BLOCKED", "reason": "ADAPTER_UPLOAD_FAILED"}).encode(), tag + "/DONE.json"); return
    if rc != 0:
        up(api, repo, json.dumps({"status": "BLOCKED", "reason": "TRAINING_FAILED rc=%d" % rc}).encode(), tag + "/DONE.json"); return
    eval_and_upload(api, repo, tag, "/tmp/ft/final")


def eval_and_upload(api, repo, tag, adapter_dir):
    rc = subprocess.call([sys.executable, os.path.join(WORK, "frontier_eval.py")], cwd=WORK, timeout=3 * 3600,
                         env=dict(os.environ, EV_OUT="/tmp/ev", EV_ADAPTER_DIR=adapter_dir))
    print("EVAL_RC", rc, flush=True)
    for n in ("receipt.json", "summary.json", "generations_v1.jsonl", "generations_v2.jsonl", "generations_v3.jsonl", "run_log.txt"):
        if os.path.exists("/tmp/ev/" + n): up(api, repo, "/tmp/ev/" + n, tag + "/" + n)
    up(api, repo, json.dumps({"status": "MEASURED" if rc == 0 else "BLOCKED", "eval_rc": rc, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}).encode(), tag + "/DONE.json")
    return rc

def record_crash():
    """Best effort: an unhandled error writes a BLOCKED DONE.json so Salad's instance re-creation does not rerun the job forever."""
    repo = os.environ.get("FT_REPO")
    if os.environ.get("FRONTIER_STAGE") not in ("train", "eval") or not repo:
        return
    run = os.environ.get("FRONTIER_RUN", "")
    tag = "eval/frontier-v1" + (("-" + run) if run else "")
    try:
        from huggingface_hub import HfApi
        up(HfApi(token=os.environ.get("HF_TOKEN")), repo, json.dumps({"status": "BLOCKED", "reason": "ENTRY_CRASH"}).encode(), tag + "/DONE.json")
    except Exception as e:
        print("CRASH_MARKER_UPLOAD_FAILED", repr(e)[:200], flush=True)


if __name__ == "__main__":
    try: main()
    except Exception:
        traceback.print_exc(); print("FRONTIER_ENTRY_FAILED", flush=True)
        record_crash()
        sys.exit(1)
