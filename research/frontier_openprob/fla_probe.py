#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# (c) 2026 Lutar, Stephen P. - SZL Holdings - ORCID 0009-0001-0110-4173
"""Exit 0 only if a tiny Qwen3.5 (built from the real base config) trains one step and generates on GPU with the installed kernels."""
import copy, os, sys, torch, transformers
from peft import LoraConfig, get_peft_model
from huggingface_hub import hf_hub_download
cfg_path = hf_hub_download(os.environ["FT_BASE"], "config.json", token=os.environ.get("HF_TOKEN"))
cfg = transformers.AutoConfig.from_pretrained(os.path.dirname(cfg_path))
t = cfg.text_config
t.num_hidden_layers = 4
t.layer_types = ["linear_attention"] * 3 + ["full_attention"]
if hasattr(t, "mtp_num_hidden_layers"): t.mtp_num_hidden_layers = 0
m = transformers.AutoModelForCausalLM.from_config(t, dtype=torch.bfloat16).to("cuda")
m.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False}); m.enable_input_require_grads()
m = get_peft_model(m, LoraConfig(r=8, target_modules=["q_proj", "k_proj", "v_proj", "o_proj"], task_type="CAUSAL_LM"))
ids = torch.randint(0, 1000, (2, 300), device="cuda")
loss = m(input_ids=ids, attention_mask=torch.ones_like(ids), labels=ids).loss
loss.backward()
m.eval()
with torch.no_grad():
    out = m.generate(input_ids=ids[:1, :20], max_new_tokens=8, do_sample=False)
print("PROBE_OK loss", float(loss), "gen", tuple(out.shape), flush=True)
