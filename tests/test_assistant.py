"""Voice, check-up, scripts, plans and the tighter confirmation rules."""
import shutil
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

from echo import health, report, speech                    # noqa: E402
from echo.canvas import Canvas                             # noqa: E402
from echo.guard import Guard                               # noqa: E402
from echo.notch import Notch                               # noqa: E402
from echo.view import Box                                  # noqa: E402


@pytest.fixture
def notch(tmp_path):
    root = tmp_path / "app"
    shutil.copytree(ROOT / "skills", root / "skills")
    shutil.copytree(ROOT / "themes", root / "themes")
    (root / "VERSION").write_text("9.9.9")
    return Notch(root, data_dir=tmp_path / "data", auto_install=False)


@pytest.fixture
def control(notch):
    found = notch.by_id["control"].instance
    assert found.problems == []
    return found


@pytest.mark.parametrize("cap,params", [
    ("files.write", {"path": "python/main.py", "text": "x"}),
    ("files.write", {"path": "skills/evil/script/main.py", "text": "x"}),
    ("files.write", {"path": "run.cmd", "text": "x"}),
    ("files.write", {"path": "run.cmd. ", "text": "x"}),
    ("files.copy", {"source": "VERSION", "destination": "themes/x.json"}),
    ("files.move", {"source": "skills", "destination": "old"}),
    ("python.pip", {"package": "some-unknown-package"}),
    ("keyboard.type", {"text": "del /q x\n"}),
    ("apps.send", {"target": "cmd", "text": "whoami\n"}),
    ("apps.launch", {"target": "C:\\x\\thing.cmd"}),
    ("shell.run", {"command": "git branch -D main"}),
    ("shell.run", {"command": "git diff --output=run.cmd"}),
    ("scripts.run", {"name": "a.py"}),
])
def test_these_now_wait_for_him(control, cap, params):
    assert control.tier(cap, params) == "confirm"
    result = control.call(cap, params)
    assert result["ok"] is False and result.get("held") is True


def test_settings_and_session_are_guarded_but_notes_are_not(notch, control):
    data = Path(notch.data_dir)
    for path in (data / "settings.json", data / "skill-settings.json", data / "instinct" / "session"):
        assert control.tier("files.write", {"path": str(path)}) == "confirm", path
    assert control.tier("files.write", {"path": str(data / "notes.txt")}) == "control"


def test_scripts_are_saved_not_run_and_never_leave_their_folder(notch, control):
    made = control.call("scripts.create", {"name": "hello.py", "code": "print('hi')"})
    assert made["ok"], made
    assert control.call("scripts.list")["count"] == 1
    for bad in ("../x.py", "a/b.py", "x.exe", "con.py"):
        assert not control.call("scripts.create", {"name": bad, "code": "1"})["ok"], bad
    assert control.tier("scripts.create", {"name": "hello.py", "code": "2"}) == "confirm"
    ran = control.call("scripts.run", {"name": "hello.py"}, guard=control.guard(confirmed=True))
    assert ran["ok"] and "hi" in ran["out"], ran


def test_plans(control):
    made = control.call("plan.create", {"title": "Move", "steps": "1. pack\n- clean\n"})
    assert made["ok"], made
    done = control.call("plan.update", {"step": 1})
    assert "1/2" in done["out"]
    assert not control.call("plan.update", {"step": 9})["ok"]
    assert not control.call("plan.update", {"step": 1, "status": "maybe"})["ok"]
    assert not control.call("plan.show", {"ident": "../../settings"})["ok"]
    page = control.call("plan.export", {"open_page": False})
    assert Path(page["path"]).is_file()


def test_pages_escape_what_they_are_given():
    html = report.markdown("# <script>x</script>\n- **bold**\n```\n<b>\n```")
    assert "<script>" not in html and "<b>bold</b>" in html and "&lt;b&gt;" in html


def test_a_check_that_could_not_be_read_is_never_fine():
    findings = health.evaluate({})
    assert findings and all(f["level"] == "unknown" for f in findings)
    assert health.summarise(findings)["score"] is None


def test_problems_are_found_and_sorted():
    data = health.parse('noise\nECHO_JSON_BEGIN\n{"disks":{"name":"C:","size":100,"free":3},'
                        '"defender":{"realtime":false,"age":0},"dns":true,'
                        '"firewall_off":{"count":3,"off":[]},"battery":{"present":false}}\n'
                        'ECHO_JSON_END\n[stderr]\nx')
    findings = health.evaluate(data)
    assert [f["level"] for f in findings][:2] == ["bad", "bad"]
    head = health.summarise(findings)
    assert head["score"] == 70 and head["counts"]["unknown"] > 0
    assert "<html" in health.page(findings)


def test_the_voice_keeps_words_out_of_the_script():
    calls = []

    class Fake:
        returncode = None

        def __init__(self, argv, **kwargs):
            calls.append((argv, kwargs["env"]))

        def poll(self):
            return self.returncode

        def kill(self):
            self.returncode = -9

    voice = speech.Speaker(spawn=Fake, windows=True)
    words = "أهلاً'; Remove-Item C:\\ -Recurse #\n```echo\n{}\n``` https://a.b"
    assert voice.say(words)[0]
    argv, env = calls[0]
    assert argv[-2] == "-EncodedCommand" and env["ECHO_SAY_LANG"] == "en"
    assert speech.language_of("صباح الخير يا صاحبي") == "ar"
    assert "echo" not in env["ECHO_SAY_TEXT"] and "http" not in env["ECHO_SAY_TEXT"]
    voice.process.returncode = 3
    assert voice.poll() == "no_voice"


def test_every_screen_draws_and_the_buttons_work(notch):
    skill = notch.by_id["instinct"]
    instance = skill.instance
    instance.signed_in = True
    instance.next_poll = time.time() + 3600
    notch.by_id["control"].instance.call("plan.create", {"title": "A", "steps": ["b", "c"]})

    def draw():
        canvas = Canvas()
        skill.draw(notch.ctx, canvas, Box(0, 0, 528, skill.height(notch.ctx, 528)))
        assert not skill.error, skill.error
        return canvas

    for tab in ("chat", "scan", "plans", "tools"):
        assert instance.action(notch.ctx, f"instinct.tab:{tab}", 0, 0)
        draw()
    instance.action(notch.ctx, "instinct.tab:plans", 0, 0)
    instance.action(notch.ctx, f"instinct.plan_open:{instance.plans()[0]['id']}", 0, 0)
    instance.action(notch.ctx, "instinct.plan_step:1", 0, 0)
    assert instance.plans_store.all()[0]["steps"][0]["status"] == "doing"
    draw()
    instance.action(notch.ctx, "instinct.scan", 0, 0)
    for _ in range(100):
        if instance.scan["state"] != "running":
            break
        time.sleep(0.05)
    assert instance.scan["state"] == "done"
    draw()
    instance.action(notch.ctx, "instinct.scan_ask", 0, 0)
    assert instance.tab == "chat" and notch.field_id == "input:instinct.say"


def test_teaching_arms_nothing(notch):
    instance = notch.by_id["instinct"].instance
    instance.signed_in = True
    posted = []
    instance.queue_message = lambda text, files, reply=None: posted.append(text)
    notch.commands.invoke("instinct.teach")
    assert posted and "health.scan" in " ".join(posted)
    assert notch.hands.typed == [] and notch.hands.turn is None


def test_the_check_up_speaks_english_when_asked():
    findings = health.evaluate({"dns": False, "memory": {"total": 10, "free": 5}}, "en")
    words = health.text(findings, "en") + health.page(findings, "en")
    assert not any("\u0600" <= ch <= "\u06ff" for ch in words)


from echo import agent, autonomy                                      # noqa: E402


@pytest.mark.parametrize("mode,cap,params,free", [
    ("ask", "python.run", {"code": "1"}, False),
    ("auto", "python.run", {"code": "1"}, False),
    ("auto", "files.write", {"path": "OUT/a.txt"}, True),
    ("auto", "files.write", {"path": "OUT/a.cmd"}, True),
    ("auto", "files.write", {"path": "python/main.py"}, False),
    ("auto", "files.read", {"path": "OUT/.ssh/id_rsa"}, False),
    ("full", "python.run", {"code": "print(1)"}, True),
    ("full", "python.run", {"code": "import shutil; shutil.rmtree('x')"}, False),
    ("full", "shell.run", {"command": "del /q x"}, False),
    ("full", "files.write", {"path": "skills/control/script/main.py"}, False),
    ("full", "files.write", {"path": "DATA/settings.json"}, False),
    ("full", "files.delete", {"path": "OUT/a"}, False),
    ("full", "system.power", {}, False),
    ("full", "bridge.command", {"ident": "echo.delete"}, False),
])
def test_what_each_level_lets_through(notch, tmp_path, mode, cap, params, free):
    params = {k: v.replace("OUT", str(tmp_path / "out")).replace("DATA", str(notch.data_dir))
              for k, v in params.items()}
    assert autonomy.allows(mode, cap, params, Guard(notch.root, notch.data_dir)) is free


def test_an_extension_runs_apart_and_asks_until_trusted(notch, control):
    code = "def run(params):\n    print('log')\n    return 'sum=%d' % (params['a'] + params['b'])\n"
    assert control.call("ext.create", {"name": "add", "does": "adds", "code": code})["ok"]
    request = {"name": "add", "input": {"a": 2, "b": 3}}
    assert control.call("ext.run", request).get("held")
    skill = notch.by_id["instinct"].instance
    skill.action(notch.ctx, "instinct.trust:add", 0, 0)
    ran = control.call("ext.run", request)
    assert ran["ok"] and "sum=5" in ran["out"] and "log" in ran["out"], ran
    control.call("ext.create", {"name": "add", "does": "adds", "code": code + "# changed\n"})
    assert control.call("ext.run", request).get("held")            # new code, new trust
    assert not control.call("ext.create", {"name": "../x", "does": "", "code": code})["ok"]
    assert not control.call("ext.create", {"name": "bad", "does": "", "code": "def run(:"})["ok"]
    broken = "def run(params):\n    raise RuntimeError('boom')\n"
    control.call("ext.create", {"name": "boom", "does": "", "code": broken})
    failed = control.call("ext.run", {"name": "boom"}, guard=control.guard(confirmed=True))
    assert not failed["ok"] and "boom" in failed["out"]


def test_full_level_runs_a_reply_without_the_word(notch):
    instance = notch.by_id["instinct"].instance
    instance.signed_in, instance.next_poll = True, time.time() + 3600
    posted = []
    instance.queue_message = lambda text, files, reply=None: posted.append(text)
    notch.settings.set("agent_autonomy", "full")
    assert agent.consult(notch, "say two")
    assert notch.hands.budget == 40

    def message(ident, role, text):
        return {"id": ident, "role": role, "text": text, "reply": ""}

    reply = '```echo\n{"steps":[{"op":"control","cap":"python.run","code":"print(1+1)"}]}\n```'
    first = message("01", "user", posted[-1])
    second = message("02", "assistant", reply)
    notch.hands._work([first, second], [first, second])
    assert notch.commands.pending is None and any("✓" in p and "2" in p for p in posted), posted


def test_echo_does_not_consult_while_something_waits(notch):
    notch.by_id["instinct"].instance.signed_in = True
    notch.commands.pending = {"command": None}
    assert agent.consult(notch, "x") is False
