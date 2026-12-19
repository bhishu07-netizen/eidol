"""LoRA fine-tuning with PyTorch + PEFT, for Windows / Linux / Intel Macs.
NVIDIA GPU -> fast (QLoRA if VRAM is small).   No NVIDIA GPU -> CPU, small model, slow but works.

Called by train.py:  python -m eidol.mirror.train_torch --model Qwen/Qwen3-4B --data DIR --out DIR --device cuda
"""
import argparse
import gc
import json
import math
import random
import time
from pathlib import Path


def load_examples(path: Path, tok, max_len: int) -> list[tuple[list[int], list[int]]]:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        ex = json.loads(line)
        msgs, tools = ex["messages"], ex.get("tools")
        try:
            full = tok.apply_chat_template(msgs, tools=tools, tokenize=False)
            prompt = tok.apply_chat_template(msgs[:-1], tools=tools, tokenize=False, add_generation_prompt=True)
        except Exception:  # noqa: BLE001
            continue
        ids = tok(full, add_special_tokens=False).input_ids
        n_prompt = len(tok(prompt, add_special_tokens=False).input_ids) if full.startswith(prompt) else 0
        labels = [-100] * n_prompt + ids[n_prompt:]
        ids, labels = ids[-max_len:], labels[-max_len:]          # keep the end: that's what it must learn
        if any(l != -100 for l in labels):
            out.append((ids, labels))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--four-bit", action="store_true")
    ap.add_argument("--max-steps", type=int, default=400)
    ap.add_argument("--max-len", type=int, default=2048)
    ap.add_argument("--lr", type=float, default=1e-4)
    args = ap.parse_args()

    import torch
    from peft import LoraConfig, PeftModel, get_peft_model
    from transformers import AutoModelForCausalLM, AutoTokenizer

    cuda = args.device == "cuda" and torch.cuda.is_available()
    dtype = (torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16) if cuda else torch.float32
    print(f"  device: {'GPU ' + torch.cuda.get_device_name(0) if cuda else 'CPU'} · {args.model}"
          f"{' · 4-bit' if args.four_bit and cuda else ''}", flush=True)

    tok = AutoTokenizer.from_pretrained(args.model)  # nosec B615 (official Qwen repo)
    kw = {"dtype": dtype, "low_cpu_mem_usage": True, "use_safetensors": True}   # never load pickled weights
    if cuda:
        kw["device_map"] = {"": 0}
        if args.four_bit:
            from transformers import BitsAndBytesConfig
            kw["quantization_config"] = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                                                           bnb_4bit_compute_dtype=dtype, bnb_4bit_use_double_quant=True)
    model = AutoModelForCausalLM.from_pretrained(args.model, **kw)  # nosec B615
    if cuda and args.four_bit:
        from peft import prepare_model_for_kbit_training
        model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=True)
    else:
        model.gradient_checkpointing_enable()
        model.enable_input_require_grads()
    model.config.use_cache = False
    model = get_peft_model(model, LoraConfig(
        r=16, lora_alpha=32, lora_dropout=0.05, task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]))
    model.print_trainable_parameters()

    data = load_examples(Path(args.data) / "train.jsonl", tok, args.max_len)
    if not data:
        raise SystemExit("No usable training examples.")
    accum = 4 if cuda else 1
    steps = min(args.max_steps, max(30, math.ceil(2 * len(data) / accum)))
    print(f"  {len(data)} examples · {steps} steps", flush=True)

    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=args.lr, weight_decay=0.0)
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min(1.0, (s + 1) / 10) * max(0.1, 1 - s / steps))
    dev = next(model.parameters()).device
    model.train()
    order, i, t0, running = [], 0, time.time(), None
    for step in range(steps):
        for _ in range(accum):
            if i >= len(order):
                order, i = random.sample(range(len(data)), len(data)), 0
            ids, labels = data[order[i]]
            i += 1
            out = model(input_ids=torch.tensor([ids], device=dev), labels=torch.tensor([labels], device=dev))
            (out.loss / accum).backward()
            running = out.loss.item() if running is None else 0.9 * running + 0.1 * out.loss.item()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        opt.step()
        sched.step()
        opt.zero_grad(set_to_none=True)
        if step % 5 == 0 or step == steps - 1:
            el = time.time() - t0
            eta = el / (step + 1) * (steps - step - 1)
            print(f"  step {step + 1}/{steps}  loss {running:.3f}  ~{int(eta // 60)} min left", flush=True)

    out_dir = Path(args.out)
    adapter_dir = out_dir.parent / "adapters"
    model.save_pretrained(adapter_dir)
    print("  merging…", flush=True)
    if cuda and args.four_bit:   # can't merge into 4-bit weights: reload the base in 16-bit on CPU
        del model, opt
        gc.collect()
        torch.cuda.empty_cache()
        base = AutoModelForCausalLM.from_pretrained(args.model, dtype=torch.float16, low_cpu_mem_usage=True,  # nosec B615
                                                    use_safetensors=True)
        merged = PeftModel.from_pretrained(base, adapter_dir).merge_and_unload()
    else:
        merged = model.merge_and_unload()
        if not cuda:
            merged = merged.to(torch.float16)
    merged.save_pretrained(out_dir, safe_serialization=True)
    tok.save_pretrained(out_dir)
    print("  saved", flush=True)


if __name__ == "__main__":
    main()
