# echo

[![tests](https://github.com/Meto-ce/echo/actions/workflows/tests.yml/badge.svg)](https://github.com/Meto-ce/echo/actions/workflows/tests.yml)
![python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13%20%7C%203.14-blue)
![platform](https://img.shields.io/badge/platform-Windows-lightgrey)
[![license](https://img.shields.io/badge/license-MIT-green)](LICENSE)

A small assistant that lives in a notch at the top of the screen. It talks,
controls media and system settings, watches your face with a webcam, listens
for a wake word, and learns the way you speak.

It is not a chat window with an avatar. It is a strip of pixels the size of a
menu bar that behaves like something alive: it leans toward the cursor, blinks,
winks back when you wink, dozes off when you leave, and wakes up when you
come back.

![the chat panel, open](docs/screenshot-chat.png)

## What it does

- **Notch UI.** Four sections (chat, media, system, settings) in one strip,
  with an attached or floating shape. Hover, click, double click, right click.
- **Media.** Reads the real Windows session and its position, draws a live
  spectrum from the audio device, and shows the playing app's name.
- **System.** Wi-Fi, Bluetooth, volume and brightness from the notch.
- **Face.** Webcam landmarks and blendshapes via MediaPipe: the eyes follow
  your cursor, mirror your expression, wander and sleep when nobody is there,
  and greet you when you come back.
- **Voice.** Offline wake word with Vosk, spoken replies, and a visible mute.
- **Learning.** It builds its own vocabulary and sentence dictionary from what
  you say, scores every line it writes, and retires the bad ones.
- **Workshop.** `py main.py --workshop` shows what echo may edit about itself,
  with snapshots, validation and rollback. `--rollback` puts it back.
- **Themes and languages.** Any JSON file in `themes/` becomes a theme; any
  file in `lang/` becomes an interface language.
- **Self-update.** `py main.py --update` reads the newest GitHub release, says
  what changed and installs it after a yes; the notch answers "any update?"
  and "update yourself" too.

## Screenshots

| closed | media | system |
| --- | --- | --- |
| ![closed](docs/screenshot-closed.png) | ![media](docs/screenshot-media.png) | [<img src="docs/screenshot-system.png" width="260" alt="control centre">](docs/screenshot-system.png) |

## Requirements

- Windows 10 or 11
- Python 3.11 or newer
- A webcam for the face features, a microphone for the wake word

## Install

    git clone https://github.com/Meto-ce/echo.git
    cd echo
    py -m venv .venv
    .venv\Scripts\activate
    py -m pip install -r requirements.txt
    py main.py --fetch-models      # the MediaPipe face model, about 4 MB, once
    py main.py                     # or run.bat

Models are deliberately not in the repository. `--fetch-models` downloads the
face model into `models/`; the Vosk speech model is added from Settings → Voice
& camera, or by `model_downloader.exe --vosk` during installation.

## Commands

| command | what it does |
| --- | --- |
| `py main.py` | run the notch |
| `py main.py --check` | config, skills, providers, memory, no window |
| `py main.py --update` | check GitHub and install a newer echo, after a yes |
| `py main.py --update --check` | only say what is installed and what is out there |
| `py main.py --ui-check` | render every part of the notch to `data/shots/` |
| `py main.py --fetch-models` | download the face model, about 4 MB |
| `py main.py --demo` | show echo learning a sentence |
| `py main.py --think "…"` | what echo reads out of one sentence |
| `py main.py --workshop` | what echo may edit about itself |
| `py main.py --rollback` | restore `skills/`, `themes/`, `config/` |
| `py -m pytest -q` | the test suite |

## Project layout

    core/       runtime, brain, memory, generation, workshop, self-editing
    senses/     camera, speech, audio meter, notifications, system sense
    ui/         notch window, panels, themes, face renderer
    providers/  one file per AI backend, discovered automatically
    skills/     one file per action echo can take
    themes/     JSON themes
    lang/       interface languages
    tests/      pytest, headless

## Tests

    py -m pytest -q

117 passing, 1 skipped on a machine with OpenCV. The suite runs headless with
`QT_QPA_PLATFORM=offscreen`, and the face and camera tests skip themselves when
`cv2` is missing (114 passing, 4 skipped there). CI runs it on Windows for
Python 3.11 and 3.12.

## Status

The interface, the chat, the media panel, the system controls, the learning
loop, the workshop and the provider layer are exercised by tests and by
running it. The parts that need real hardware (webcam landmarks, microphone
wake word, live audio spectrum, Windows radio and notification APIs) are
written and tested against fakes, but have not all been verified on a physical
machine. Treat those as beta.

## License

MIT. See [LICENSE](LICENSE).

---

# echo

نوتش فوق الشاشة: بيتكلم، بيتحكم في الميديا والنظام، وبيتعلم منك.

## تشغيل
    py -m pip install -r requirements.txt
    py main.py            # أو run.bat

## بناء ملف التثبيت على ويندوز
1. ثبّت [Inno Setup 6](https://jrsoftware.org/isdl.php).
2. شغّل `build.bat`.
3. الملف الناتج `setup.exe` بيثبّت echo في `%LOCALAPPDATA%\Programs\echo` (من غير UAC) وبيضيف اختصار للبرنامج.
   الإعدادات والذاكرة والموديلات بتتكتب جنب echo.exe في نفس الفولدر. لو الفولدر مش قابل للكتابة (تسطيب قديم في Program Files)، echo بيكتب في `%LOCALAPPDATA%\echo` وينقل ملفاته القديمة مرة واحدة.

من إعدادات echo ← عن echo تقدر تفعّل فتح echo عند بدء ويندوز. في صفحة الصوت والكاميرا تقدر تحمّل موديل الكاميرا أو تستورد موديل Vosk كملف ZIP.

## الاستخدام
- **hover** على النوتش: بيميل ناحيتك. **كليك**: بيفتح على آخر قسم كنت فيه.
- الأقسام: شات · ميديا · نظام · (الإعدادات من الترس). `Ctrl+1/2/3` للتنقل، `Esc` للقفل.
- **دبل كليك** على الشات: فقاعة شات كاملة. **كليك يمين**: قايمة سريعة.
- اختصار عام: `Ctrl+Alt+E` (ويندوز، بيتغير من الإعدادات). أيقونة الترّاي فيها "اقفل echo".
- عيون echo بتتابع الماوس وبتتأثر بمشاعرك، وبتنام بالليل.

## الجديد في 2.2
- **الوش والعيون:** العيون تقلّد وشك (غمزة، تكشير، ابتسامة، ميلان الراس، لفّة الراس) عن طريق mediapipe. حمّل الموديل مرة واحدة: `py main.py --fetch-models`.
- **حياة العيون:** لو مفيش حد قدام الكاميرا بتتمشى وتستكشف وتنعس وتنام وتصحى لوحدها؛ لما ترجع بتعمل ترحيب (رمشتين وموجة). تحويم = تتبعك، ضغطة = رمشة، تسيبه = ينام بالتدريج.
- **الصوت:** كلمة تنبيه محلية (Vosk)، النوتش يفتح لوحده ويرد بصوت والمحادثة تتسجل، زرار كتم ومؤشرات واضحة للسمع.
- **الإشعارات والميديا:** طابور إشعارات بسحب للمسح، ميديا بتتحدث فورًا من أحداث ويندوز، والموجات على الصوت الحقيقي.
- **اللغات:** لغة الواجهة من `lang/*.json` (ضيف ملف جديد وهيظهر)، أو «لغة النظام»؛ ولغة الرد بتتبع لغة اللي بيكلمه. الواجهة بتتغير بعد إعادة التشغيل.
- **المرح:** كونفيتي صامت لما حاجة تخلص، ومزاج بيتغير بالوقت والاستخدام (قابلين للإغلاق من الإعدادات ← النوتش).
- **الورشة:** `py main.py --workshop` و `py main.py --rollback` (تعديل skills/themes/config فقط، بنسخ احتياطية).

> الأجزاء اللي محتاجة جهاز حقيقي (كاميرا mediapipe، ميكروفون Vosk، الصوت، winrt، pycaw) اتجرّبت بمحاكاة بس.

## الجديد في 2.1
- **الميديا:** موجات حقيقية من صوت الجهاز (`soundcard` ← طيف FFT، أو `pycaw` ← شدة الصوت)، وفي النوتش المقفول العيون بتتحول لموجات + اسم التطبيق.
- **العرض المقفول:** عيون / ساعة / تاريخ / بطارية / إحصاء التعلّم (من الإعدادات ← النوتش).
- **الإشعارات:** بتظهر في النوتش وليها تاب خاص؛ `/notify نص` للتجربة، وإشعارات ويندوز اختيارية (تجريبي).
- **البحث:** `/search كلمة` أو «دور على …» أو echo يقرر لوحده للأسئلة المتغيرة؛ النتايج في فقاعة مستقلة.
- **الصوت (Vosk):** نزّل موديل من alphacephei.com/vosk/models وفكّه في `models/vosk`، وفعّل الميكروفون من الإعدادات.
- **الكاميرا (OpenCV):** العيون بتبص عليك وبتسلّم لما ترجع. محتاج `opencv-python`.
- الفقاعات (إعدادات/شات/بحث) بتكبر من النوتش نفسه.

## الثيمات
أي ملف JSON في `themes/` بيظهر في الإعدادات (وبيتحدّث لوحده). تقدر تستخدم `"extends": "midnight"`
وتغيّر الألوان اللي عايزها بس. شوف `themes/midnight_red.json`.

## نظام التعلم
1. `core/lexicon.py` + `memory/lexicon.json`: كلمات وتعبيرات وأجزاء جمل، كل واحدة بـ ٢٤ بُعد (مشاعر/رغبات/أهداف).
2. `core/memory.py` + `memory/pairs.json`: جمل كاملة (سؤال ← رد) بتتعلمها من mock.
3. `mock/expand.py`: بيسأل المزوّد عن مرادفات وأضداد وكلمات جديدة ويكبّر القاموس.
4. `core/generator.py`: بيركّب جمل جديدة من الأجزاء، `core/inference.py` بيقيّمها، وبتتخزن في `memory/dictionary.json`.
5. ترتيب الرد: تبديل متكلم ← مهارة ← ذاكرة ← جملة مولّدة ← المزوّد الخارجي.
6. 👍/👎 في الشات بتزوّد أو تحظر الجمل. لوحة التعلّم في الإعدادات.

## أوامر مفيدة
    py main.py --check        فحص عام بدون نافذة
    py main.py --think "…"    إيه اللي echo فهمه من الجملة
    py main.py --grow 6       جولة تكبير قاموس
    py main.py --generate     توليد جمل
    py main.py --ui-check     بيرسم كل الحالات في data/shots
    py -m pytest tests

## الهيكل
    core/       المخ: باص، ذاكرة، قاموس، استدلال، مولّد، runtime
    mock/       الجزء اللي بيكلم المزوّد ويكبّر القاموس
    providers/  المزوّدين (notrack افتراضي)
    skills/     الأوامر: open_app, volume, lock, media, notes…
    senses/     ميديا ونظام (winrt / pycaw)
    ui/         النوتش، الألواح، الإعدادات، الثيمات
    themes/ config/ memory/ data/

## غير مجرَّب على ويندوز
winrt (ميديا/واي فاي/بلوتوث)، pycaw (الصوت)، الاختصار العام، الترّاي. الحساسات (ميكروفون/كاميرا/بصمة)
مجرد مفاتيح مقفولة في الإعدادات ولسه مفيهاش تنفيذ.
