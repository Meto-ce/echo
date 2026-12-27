# Instinct 3.1 for echo

## Install
* Old version inside `echo\skills\instinct`: delete that folder and put this `instinct` folder there.
* Otherwise: drop `instinct-3.1.0.zip` on the notch and press Install.
Then restart echo.

## Use
* **Link account**: sign in on Instinct's page; the window closes by itself.
* Attach with the paperclip, paste (files, pictures, screenshots) or the screen button,
  or drop files on the notch while this tab is open. Up to 8 files, 25 MB each.
* Microphone: records a voice note. Nothing is sent until you press Send.
* Voice notes play inside the notch: tap to play or pause, tap or drag the waveform to seek.
* Hover a message to copy, reply or like it. The wheel scrolls and loads older messages.
* Settings > Skills > Instinct: name, Arabic or English, notifications.

## Where things are kept (echo's data folder)
`instinct\session.bin` the session, encrypted for your Windows user; `instinct\log.txt` a short
log with no secrets (send it if something fails); `instinct.json` the recent messages.
Signing out deletes the session, the messages and the downloaded files.

Instinct publishes no API. This uses what its web app uses, as noted by the unofficial
instinct-desktop project, so a change on their side can break it.
