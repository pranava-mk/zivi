![Four requests and what answers each one: a rule, a small model, the screen reader, or a 30B model](docs/routes.svg)

zivi does things on your Linux desktop when you ask, by voice or by typing. The models run on your own machine.
I built it on a laptop with an i5, 16 GB of RAM and no graphics card, so that is the machine it has to be good on.

```
curl -fsSL https://raw.githubusercontent.com/pranava-mk/zivi/main/install.sh | bash
```

The installer is for Arch and Omarchy. It asks before it installs packages and again before it downloads 24 GB of models.

```
zivi ask "open telegram and set brightness to sixty"
zivi ask "click settings and then click cancel"
zivi talk        # start listening, and again to stop. Bind it to a key.
zivi down        # stop it and give the memory back
```

On Hyprland I use Super+Z. Voice needs [Hex](https://github.com/anomalyco/hex) (`hex-bin` on Omarchy and the AUR). Without it, typing still works.

## Talking to it

Press the key once and zivi keeps listening until you press it again or say "stop listening". The first time, you read three lines
aloud so it learns your voice (`zivi voice` does that again). After that:

- A waveform moves with the microphone, and your words appear next to it while you speak. In a call they stay off the screen.
- Say "zivi" and it answers "Yes?". The next thing you say is for it.
- Somebody else talking, a video or a bag landing on the desk does nothing. It compares each sentence with your voice first.
- When it ignores a sentence, the card says why: another voice, or you left out its name.
- It acts on things that sound like a request, such as "close telegram". For questions, say its name: "zivi, what is 12 plus 30".
- "What's on my screen", "what does this error mean" or "zivi, explain this" gets a short answer about what you are looking at.
- "Run git status" runs a command. In a terminal window it uses the folder that terminal is in. You can also describe it: "run a command to show the biggest folders in downloads".
- Use the mouse: "click Settings", "control click the first link", "right click here", "double click Report", "drag Report to Archive", "hover over Archive", "scroll down a lot".
- Use the keyboard: "type see you at five", "press control shift t", "press down three times", "copy this", "click Search and type dosa and press enter".
- While another app uses the microphone, such as a call, it only answers to its name.
- Soft tones tell you what it is doing: listening, heard you, still thinking, done, needs a yes or no, failed. `ZIVI_SOUND=0` turns them off.
- It turns itself off after 30 minutes without a request.

On recordings of 40 people, cut to 2 seconds, the voice check let in 1.5% of the strangers and missed the right person 0.3% of the time.
One second with somebody else talking underneath is harder: it missed 6.8%. Say it again and it usually gets through.
The name has its own small detector, because a transcriber often writes nothing for one short word. With twelve computer-made voices it
caught a lone "zivi" 20 times out of 24, and an hour of audiobooks never set it off.
It is a filter, not a lock: a recording of you would pass, so sending, buying and deleting still ask.

## Who answers

Plain requests such as "volume 40" match a rule and never touch a model. Gemma 4 E2B plans anything with a few steps in it.
When Gemma is unsure, or you asked a question, Qwen3 30B takes over. That model is 18.6 GB and it runs here under an 8 GB cap:
each token only needs 8 of the 128 experts in a layer, so zivi keeps the busy ones in RAM and reads the others from the SSD.

To click something, zivi takes a screenshot in memory and looks for the words with Tesseract. If the thing has no words on it,
such as a gear, Qwen3-VL 2B looks at the picture.

To explain the screen, zivi reads the words on it and gives them to Gemma. That takes about 5 seconds. Charts and pictures go to Qwen3-VL and take 15 to 20.
Plain commands such as "git status" run as you said them. When you describe one, Gemma writes it in about 2 seconds.

## What it got right, and what it didn't

| Test | Result |
|---|---|
| 40 spoken-style requests, graded | 38 right. The 30B alone gets 40 but takes 2.83 s where zivi takes 0.51 s (medians) |
| 55 things to click on made-up app screens | 54 found |
| 7 live requests on my Omarchy desktop | 6 worked. It missed a gear icon and wrongly said it had clicked |

After that miss, zivi looks twice at small icons and tells you when a click changed nothing on screen. Small icons are still its weak spot,
and the first icon on a new screen takes around 15 seconds. The first question after a break is slow too, 15 to 17 seconds, while the 30B loads.

The code for these is in [`bench`](bench) and [`tests`](tests). Your numbers will differ with your SSD and RAM.

## Where it runs

| | Apps, windows, typing | Clicking |
|---|---|---|
| Hyprland (Omarchy) | yes | yes |
| Sway | yes | yes |
| X11 | yes | not yet |
| GNOME or KDE on Wayland | no | no |
| Windows, macOS | no | no |

It also needs systemd and an x86_64 processor.

## What it will not do behind your back

Shell commands come only from your own words, never from a file, a page or a model's idea. Commands that only look, such as `ls` or `git status`, run at once.
Everything else is shown first, exactly as it will run, and waits for your yes. Deleting, `sudo`, `git push` and the like need the Y key,
because a voice can be recorded. Anything long or interactive opens in a terminal. What a command prints goes to no model.

For everything else it has a fixed list of actions. What you tell it to type or press yourself happens at once. It asks when Enter would send what it just typed,
when Enter goes to a terminal, and for keys such as Super or Alt+F4. When a model decides to type or press something, it always asks. So does clicking something
that says Send, Buy, Delete or the like. Once zivi has read a file or a window title, everything but opening an app and closing a window asks,
because that text could be trying to give it orders.

Closing saves first. If the app asks about unsaved work, zivi presses its Save button. New work without a file name stays open for you to name,
and a terminal that is still running something asks before it closes.

The models run with no network access and cannot see your home folder. Screenshots and recordings are not kept. Your voice is stored as a list of numbers, readable only by you.
Zivi keeps a log in `~/.local/share/zivi/logs` so you can see why it did something: the requests it heard, what it ignored and why, each action, timings and errors.
`zivi log` shows the latest lines. The log includes what you say near it, its answers about your screen and the output of failed commands. It leaves out other voices, calls, file contents and text you dictate with "type".
Only you can read it, and days older than two weeks are deleted. `ZIVI_LOG_DAYS=0` turns it off.

Web searches open in your normal browser, so those do leave your machine.

I ran memory checkers, a secret scan and fake attacks against it, and fixed four real holes. The thread checker still reports races
in the engine, most of them also in stock llama.cpp. Treat zivi as an early project that can move your mouse.

## Next

Giving it a goal and letting it work out the steps. Right now it does the steps you say.

## Built on

[llama.cpp](https://github.com/ggml-org/llama.cpp) at a pinned commit, and [moe-stream](https://github.com/Wok3b/moe-stream) by Wok3b for
reading experts from disk, which lives in `engine/stream` under its own MIT licence. Listening uses [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx),
[Silero VAD](https://github.com/snakers4/silero-vad) a [3D-Speaker](https://github.com/modelscope/3D-Speaker) voice model and the sherpa-onnx keyword model. zivi is MIT too. The models have their own licences.

Run the tests with `python3 -m unittest discover -s tests`.
