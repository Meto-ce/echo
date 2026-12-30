# What still has to be tried on a real Windows machine

Everything below was written and reviewed on Linux, and the automated suite runs
there. These are the parts a Linux box cannot answer. Run
`py tools/smoke_windows.py` first: it covers the mechanical half and prints
PASS / SKIP / FAIL per check. What it cannot see is here, as steps a person does.

Each line is: what to do, and what PASS looks like.

## 1. DPI and more than one monitor

1. Set the display to 150% scaling.
2. Start echo; the notch should still sit on the top edge, centred, with no
   clipped text and no half-pixel blur.
3. Plug in a second monitor and move the notch to it (tray menu > monitor).

PASS: the notch is centred on whichever monitor is chosen, the text is sharp at
150%, and nothing draws off the top edge.

## 2. Reading the screen (UI Automation and OCR)

1. Install the Arabic OCR language: Settings > Time & language > Language &
   region > Arabic > Language options > Optical character recognition.
2. Ask echo to find and press a visible button, for example «دوس على حفظ».
3. Check `data/control.log` for the trace: what it found, where, and what
   changed after the click.

PASS: the click lands on the right control, and the log shows a verified change.
FAIL: it reports success without a change in the log.

## 3. The microphone and the wake word

1. Settings > Voice: language Arabic, wake word on, phrase «يا صديقي».
2. Say the phrase with the notch closed, without touching the keyboard.

PASS: the notch opens and the words appear in the chat, and it does not trigger
on ordinary speech nearby. Also try interrupting it while it is speaking.

## 4. The app while the notch is hidden

1. Hide the notch (tray > Hide), play media, wait two minutes.
2. Bring it back.

PASS: the process is still running, the media bars are still live, and no timer
drifted. The C++ half is not in the repository, so this cannot be checked from
the code.

## 5. Typing in the notch

1. Open the chat tab, click the text field, type Arabic and English.
2. Check where the caret sits, that the text wraps, and that Enter sends.
3. Try a line with a newline (Shift+Enter) and make sure it is not sent as two
   messages.

PASS: the caret is where you typed, the text reaches the skill unchanged, and
the field never loses focus mid-sentence.

## 6. The real network

1. With the Instinct tab signed in, send a message and wait for the reply.
2. Do the same with echo's own model provider.

PASS: a reply arrives, the source is named correctly, and a dead endpoint falls
through to the next provider instead of hanging.
