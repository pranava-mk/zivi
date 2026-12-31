# zivi

A private, on-device personal agent that runs my machine, my phone and my errands.

## Goals
1. **Local brain:** run the strongest model this laptop can handle (i5-1135G7, 16 GB RAM, NVMe, no GPU) by streaming weights from disk instead of loading the whole model into RAM.
2. **Full agency over my stuff:** system tools, files, browser sessions, Android phone control.
3. **Real-world actions with guardrails:** shopping (Blinkit, Amazon, Flipkart) and rides (Uber, Rapido). Payments go through a vault and need my explicit approval every time.
4. **Long-running workflows** that keep nudging my life in the right direction: money, health, learning, peace.

## Prior art to reuse (not rebuild)
- llama.cpp: mmap weights from disk, GGUF quantisation, CPU inference
- MoE models with few active parameters (e.g. Qwen3-30B-A3B): only a small slice of the weights is used per token, so streaming from disk is practical
- AirLLM: layer-by-layer loading for very large models (very slow on CPU)
- PowerInfer and Apple's "LLM in a flash" paper: hot/cold neuron offloading, flash-to-RAM streaming
- Android control: adb + scrcpy, UI automation

## Status
Working: voice or text in, desktop actions out, with a small model in RAM and a 30B model streamed from disk.

```
zivi setup       # builds the engine, downloads both models (22 GB, checksums verified)
zivi talk        # Super+Z: press to speak, press again to send
zivi ask "open telegram and set brightness to sixty"
zivi run "..."   # same, in the terminal, with timings
zivi down
```

The 30B stops after 3 idle minutes and the small model after 10, which gives their memory back.

### How it is fast
1. **Rules.** Plain requests ("open spotify", "volume 40") need no model.
2. **Small model.** Gemma 4 E2B plans the commands. It only acts: answers, refusals, doubts (a token below the
   `SURE` threshold) and anything after a file lookup go to the 30B.
3. **30B streamed from disk.** Qwen3-30B-A3B uses 8 of 128 experts per layer for each token. `engine/stream`
   (from [moe-stream](https://github.com/Wok3b/moe-stream), MIT) keeps the busy experts in RAM and reads the rest from the SSD.
4. **Saved instructions.** The prompt cache is kept on disk.

### Measured (i5-1135G7, 16 GB RAM, model timings, nothing run on the desktop)
`bench/route.py FINAL`, 40 graded requests written after tuning ended:

| | 30B alone | zivi |
|---|---|---|
| right | 40/40 | 38/40 |
| median total | 2.83 s | 0.51 s |
| the 20 the small model handled | 2.80 s | 0.43 s |
| the 13 that went to the 30B | 3.67 s | 3.96 s |

`bench/compare.py`, 8 requests against FreeDive's engine flags on the 30B: 382 s against 28 s. The baseline runs on
zivi's llama.cpp build with `--no-repack` added, because with the exact flags the kernel killed it at 8 GB.
It compares engines, not the full apps. One run each.

- Questions are not faster than the 30B alone. RAM bandwidth (about 43 GB/s) caps this model near 29 tokens/s.
- The first question after the 30B has stopped took 15 to 17 s in the full app.

### Security
- Official llama.cpp at a pinned commit, plus `engine/llama.patch` and the vendored `engine/stream`.
- Engines run sandboxed: no network, no view of the home folder, a private unix socket, no capabilities.
- A fixed list of verbs and no shell. Typing, key presses and closing windows ask first.
- After zivi reads a file, a file search or window titles, every action asks first, so text in a file cannot act alone.
- File reads stay in the home folder and refuse hidden paths and names that look like secrets.
- A failed disk read stops the engine instead of computing with bad data.

Checked: AddressSanitizer and UBSan clean on two requests; semgrep and gitleaks found nothing exploitable; prompt
injection tried with the real models. ThreadSanitizer reports races, in stock llama.cpp too; those that touch the
streaming code are between its callbacks and llama.cpp's own compute threads. This is testing, not proof of no holes.

### Not yet
- It does not see the screen, so it cannot click a button by name.
- No spoken replies, phone control, shopping or rides.

Tests: `python3 -m unittest discover -s tests`
