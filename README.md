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
Day 0: repo created.
