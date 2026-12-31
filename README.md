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
Working: voice or text in, desktop actions out, on a 30B model streamed from disk inside 8 GB of RAM.

```
zivi setup       # builds the engine, downloads the model (18.6 GB)
zivi talk        # Super+Z: press to speak, press again to send
zivi ask "open telegram and set brightness to sixty"
zivi run "..."   # same, in the terminal, with timings
zivi down
```

The first `talk` starts everything. The engine stops after 10 idle minutes and gives its memory back.
Speech to text is Hex, already on this machine. Nothing leaves the laptop except pages you open.

### How it is fast
1. **Instant route.** Plain requests ("open spotify", "volume 40") match a rule and skip the model.
2. **Expert streaming.** Qwen3-30B-A3B uses 8 of 128 experts per layer for each token. The engine
   ([moe-stream](https://github.com/Wok3b/moe-stream), MIT, on llama.cpp) keeps the busy experts in RAM and
   reads the rest straight from the SSD, instead of letting the kernel page the file in 4 KB at a time.
3. **`engine/short-prompts.patch`.** moe-stream also guesses which experts a prompt will need. On short prompts
   the SSD is the limit and wrong guesses delay the right reads, so zivi guesses only for long ones:
   total time for the model requests fell from 55 s to 39 s.
4. **Saved instructions.** The prompt cache is kept on disk, so a cold start does not read them again.
5. **Short output.** The model writes one command per line, held to a grammar, and each runs as its line ends.

### Measured
i5-1135G7, 16 GB RAM, encrypted btrfs SSD (about 1.4 GB/s random reads), 8 GB cap, same model and prompt.
The baseline is the offline engine of [FreeDive](https://github.com/nng-tsp/FreeDive): stock llama-server with its
flags, reading the model through mmap. Raw data: `bench/results.json`; rerun: `python3 bench/compare.py`.

| | FreeDive flags | zivi | |
|---|---|---|---|
| writing speed | 0.38 tok/s | 5.15 tok/s | 13.5x |
| 8 requests, total | 393 s | 39 s | 10x |
| the 6 that need the model, total | 341 s | 39 s | 8.7x |
| the 6 that need the model, median first action | 23.4 s | 3.8 s | 6.2x |

Both gave the same actions. Notes on fairness:
- With FreeDive's exact flags the kernel kills the server at 8 GB, so the baseline runs with `--no-repack` added.
- This is FreeDive's engine setup on zivi's prompt, not the whole FreeDive app. FreeDive also has instant
  commands, and it normally runs small models that fit in RAM; those are quick but much weaker.
- One run each; expect about 10% either way.

### Tried, no gain
Reordering the experts on disk (17 GB copy), more I/O threads, a slower cache decay, tiny prompt batches, a 10 GB cap.

### Safety
A fixed list of verbs and no shell. Typing, key presses and closing windows ask first (Y / N). File reads stay
inside home and refuse names that look like secrets. It cannot delete files, send messages or pay.

### Not yet
- It knows window titles but does not see the screen, so it cannot click a button by name.
- No spoken replies, phone control, shopping or rides.

Tests: `python3 -m unittest discover -s tests`
