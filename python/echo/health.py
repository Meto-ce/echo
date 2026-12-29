"""A read-only check-up of this PC, and an honest verdict on each part.

``probe()`` asks Windows with one fixed PowerShell script; ``evaluate()`` turns
the answers into findings. A check that could not be read is ``unknown`` - it is
never counted as fine.
"""
from __future__ import annotations

import json
import shutil
import sys

from . import report
from .speech import powershell

IS_WINDOWS = sys.platform.startswith("win")
BEGIN, END = "ECHO_JSON_BEGIN", "ECHO_JSON_END"
TIMEOUT = 150
LEVELS = ("bad", "warn", "unknown", "ok")
COST = {"bad": 15, "warn": 5, "unknown": 0, "ok": 0}
GB = 1024 ** 3

SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$r = @{}
function Check($name, $block) { try { $r[$name] = & $block } catch { $r[$name] = $null } }
Check 'disks' { @(Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | Where-Object { $_.Size } |
    ForEach-Object { @{ name = $_.DeviceID; size = [double]$_.Size; free = [double]$_.FreeSpace } }) }
Check 'memory' { $os = Get-CimInstance Win32_OperatingSystem
    @{ total = [double]$os.TotalVisibleMemorySize * 1024; free = [double]$os.FreePhysicalMemory * 1024 } }
Check 'uptime_days' { ((Get-Date) - (Get-CimInstance Win32_OperatingSystem).LastBootUpTime).TotalDays }
Check 'cpu' { [double](Get-CimInstance Win32_Processor | Measure-Object LoadPercentage -Average).Average }
Check 'reboot' { [bool]((Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired') -or
    (Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending')) }
Check 'defender' { $s = Get-MpComputerStatus
    @{ realtime = [bool]$s.RealTimeProtectionEnabled; age = [int]$s.AntivirusSignatureAge } }
Check 'firewall_off' { $p = @(Get-NetFirewallProfile)
    @{ count = $p.Count; off = @($p | Where-Object { "$($_.Enabled)" -ne 'True' } | ForEach-Object { $_.Name }) } }
Check 'devices' { $d = @(Get-PnpDevice -PresentOnly)
    @{ bad = @($d | Where-Object { $_.Status -eq 'Error' } | Select-Object -First 8 | ForEach-Object { "$($_.FriendlyName)" }) } }
Check 'errors' { $e = @()
    try { $e = @(Get-WinEvent -FilterHashtable @{ LogName = 'System'; Level = 1, 2; StartTime = (Get-Date).AddHours(-24) }) }
    catch { if ($_.FullyQualifiedErrorId -notlike 'NoMatchingEventsFound*') { throw } }
    @{ count = $e.Count; top = @($e | Group-Object ProviderName | Sort-Object Count -Descending |
        Select-Object -First 3 | ForEach-Object { "$($_.Name) x$($_.Count)" }) } }
Check 'internet' { [bool](Test-Connection -ComputerName 1.1.1.1 -Count 1 -Quiet) }
Check 'dns' { try { $null = [System.Net.Dns]::GetHostEntry('www.microsoft.com'); $true } catch { $false } }
Check 'battery' { $b = @(Get-CimInstance Win32_Battery)
    if ($b.Count -eq 0) { @{ present = $false } } else {
        $health = $null
        try { $full = (Get-CimInstance -Namespace root\wmi BatteryFullChargedCapacity | Select-Object -First 1).FullChargedCapacity
              $design = (Get-CimInstance -Namespace root\wmi BatteryStaticData | Select-Object -First 1).DesignedCapacity
              if ($design) { $health = [math]::Round(100.0 * $full / $design) } } catch {}
        @{ present = $true; charge = [int]$b[0].EstimatedChargeRemaining; health = $health } } }
Check 'startup' { @{ count = @(Get-CimInstance Win32_StartupCommand).Count } }
Check 'temp_bytes' { [double](Get-ChildItem $env:TEMP -Recurse -File -Force -ErrorAction SilentlyContinue |
    Measure-Object Length -Sum).Sum }
Check 'top' { @(Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First 5 |
    ForEach-Object { @{ name = $_.ProcessName; bytes = [double]$_.WorkingSet64 } }) }
Check 'update_days' { [int]((Get-Date) - (Get-HotFix | Where-Object InstalledOn |
    Sort-Object InstalledOn -Descending | Select-Object -First 1).InstalledOn).TotalDays }
'ECHO_JSON_BEGIN'
$r | ConvertTo-Json -Depth 6 -Compress
'ECHO_JSON_END'
"""


def parse(output: str) -> dict:
    """The probe's JSON from between its markers; {} when there is none."""
    text = str(output or "")
    start, end = text.find(BEGIN), text.find(END)
    if start < 0 or end <= start:
        return {}
    try:
        data = json.loads(text[start + len(BEGIN):end].strip())
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def probe(spawn) -> dict:
    """Read the machine. ``spawn`` is the guard's, so it can be stopped."""
    if IS_WINDOWS:
        return parse(spawn(argv=powershell(SCRIPT), timeout=TIMEOUT).get("out", ""))
    try:                                    # elsewhere only the disk can be read
        usage = shutil.disk_usage("/")
    except OSError:
        return {}
    return {"disks": [{"name": "/", "size": usage.total, "free": usage.free}]}


def _list(value) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def evaluate(data: dict, lang: str = "ar") -> list:
    """Findings, worst first: {id, level, title, detail, fix}."""
    found = []

    def L(ar, en):
        return en if lang == "en" else ar

    def add(ident, level, title, detail="", fix=""):
        found.append({"id": ident, "level": level, "title": title, "detail": detail,
                      "fix": fix if level in ("bad", "warn") else ""})

    def check(ident, title, judge):
        value = data.get(ident)
        if value is None:
            add(ident, "unknown", title, L("مقدرتش أقرا النتيجة", "Could not read this"))
            return
        try:
            judge(value)
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            add(ident, "unknown", title, L("النتيجة مش مفهومة", "Unexpected answer"))

    def disks(value):
        for disk in _list(value):
            share = disk["free"] / disk["size"]
            level = "bad" if share < 0.07 else "warn" if share < 0.15 else "ok"
            add(f"disk {disk['name']}", level, L(f"مساحة {disk['name']}", f"Space on {disk['name']}"),
                L(f"فاضي {disk['free'] / GB:.1f} من {disk['size'] / GB:.0f} جيجا ({share:.0%})", f"{disk['free'] / GB:.1f} of {disk['size'] / GB:.0f} GB free ({share:.0%})"),
                L("نضّف الملفات المؤقتة من تاب Disk أو انقل ملفات كبيرة", "Clean temp files in the Disk tab or move large files"))

    def memory(value):
        used = 1 - value["free"] / value["total"]
        add("memory", "bad" if used > 0.93 else "warn" if used > 0.82 else "ok", L("الرامات", "Memory"),
            L(f"مستخدم {used:.0%} من {value['total'] / GB:.1f} جيجا", f"{used:.0%} of {value['total'] / GB:.1f} GB in use"), L("اقفل البرامج التقيلة اللي مش محتاجها", "Close heavy programs you are not using"))

    def cpu(value):
        add("cpu", "warn" if value > 85 else "ok", L("المعالج", "Processor"), L(f"الحمل دلوقتي {value:.0f}%", f"Load right now {value:.0f}%"),
            L("شوف مدير المهام مين واخد المعالج", "Check Task Manager for what is using it"))

    def uptime(value):
        add("uptime", "warn" if value > 14 else "ok", L("مدة التشغيل", "Uptime"), L(f"{value:.1f} يوم من غير ريستارت", f"{value:.1f} days without a restart"),
            L("اعمل إعادة تشغيل", "Restart the PC"))

    def reboot(value):
        add("reboot", "warn" if value else "ok", L("تحديثات مستنية ريستارت", "Pending restart"),
            L("في تحديث مستني إعادة تشغيل", "An update is waiting for a restart") if value else L("مفيش", "None"), L("اعمل إعادة تشغيل وقت ما يناسبك", "Restart when it suits you"))

    def defender(value):
        if not value["realtime"]:
            add("defender", "bad", L("الحماية من الفيروسات", "Antivirus"), L("حماية Defender الفورية مقفولة", "Defender real-time protection is off"),
                L("افتح Windows Security وشغّلها، إلا لو عندك برنامج حماية تاني", "Turn it on in Windows Security, unless another antivirus protects you"))
        else:
            add("defender", "warn" if value["age"] > 7 else "ok", L("الحماية من الفيروسات", "Antivirus"),
                L(f"شغالة · تعريفات عمرها {value['age']} يوم", f"On · definitions {value['age']} days old"), L("حدّث تعريفات Defender", "Update Defender definitions"))

    def firewall(value):
        off = [name for name in _list(value["off"]) if name]
        if not value["count"]:
            raise ValueError("no profiles")
        add("firewall_off", "bad" if off else "ok", L("الفايروول", "Firewall"),
            L("مقفول في: ", "Off for: ") + ", ".join(off) if off else L("شغال في كل الشبكات", "On for every network"), L("شغّل الفايروول من Windows Security", "Turn it on in Windows Security"))

    def devices(value):
        bad = [str(name) for name in _list(value["bad"])]
        add("devices", "warn" if bad else "ok", L("الأجهزة والتعريفات", "Devices and drivers"),
            ", ".join(bad) if bad else L("مفيش جهاز فيه خطأ", "No device reports an error"), L("حدّث التعريف من Device Manager", "Update the driver in Device Manager"))

    def errors(value):
        count = value["count"]
        add("errors", "warn" if count > 10 else "ok", L("أخطاء النظام آخر 24 ساعة", "System errors, last 24 hours"),
            L(f"{count} خطأ", f"{count} errors") + (" · " + ", ".join(_list(value["top"])) if count else ""),
            L("راجع Event Viewer للمصدر المتكرر", "Look up the repeating source in Event Viewer"))

    def internet(value):
        add("internet", "ok" if value else "warn", L("الإنترنت", "Internet"),
            L("الاتصال شغال", "Connected") if value else L("مفيش رد على ping (ممكن الشبكة بتمنعه)", "No ping reply (the network may block it)"), L("راجع الشبكة", "Check the network"))

    def dns(value):
        add("dns", "ok" if value else "bad", L("أسماء المواقع (DNS)", "DNS"),
            L("شغال", "Working") if value else L("مش بيحل أسماء المواقع", "Cannot resolve site names"), L("راجع إعدادات الشبكة أو الـ DNS", "Check network or DNS settings"))

    def battery(value):
        if not value["present"]:
            return                                   # a desktop: nothing to report
        health = value.get("health")
        detail = L(f"الشحن {value['charge']}%", f"Charge {value['charge']}%") + (L(f" · صحة البطارية {health}%", f" · health {health}%") if health else L(" · الصحة مش متاحة", " · health not available"))
        level = "unknown" if not health else "warn" if health < 70 else "ok"
        add("battery", level, L("البطارية", "Battery"), detail, L("البطارية ضعفت، فكّر في تغييرها", "The battery is worn; consider replacing it"))

    def startup(value):
        add("startup", "warn" if value["count"] > 15 else "ok", L("برامج بتفتح مع الويندوز", "Startup programs"),
            L(f"{value['count']} برنامج", f"{value['count']} programs"), L("قلّلها من Task Manager ثم Startup", "Trim them in Task Manager, Startup"))

    def temp(value):
        add("temp_bytes", "warn" if value > 3 * GB else "ok", L("الملفات المؤقتة", "Temporary files"),
            L(f"{value / GB:.1f} جيجا", f"{value / GB:.1f} GB"), L("نضّفها من تاب Disk", "Clean them in the Disk tab"))

    def updates(value):
        add("update_days", "warn" if value > 45 else "ok", L("تحديثات ويندوز", "Windows updates"),
            L(f"آخر تحديث من {value} يوم", f"Last update {value} days ago"), L("افتح Windows Update", "Open Windows Update"))

    def top(value):
        rows = [f"{p['name']} {p['bytes'] / GB:.1f}GB" for p in _list(value)]
        add("top", "ok", L("أكتر برامج واخدة رامات", "Top memory users"), ", ".join(rows))

    for ident, title, judge in (
            ("disks", L("مساحة الأقراص", "Disk space"), disks), ("memory", L("الرامات", "Memory"), memory), ("cpu", L("المعالج", "Processor"), cpu),
            ("defender", L("الحماية من الفيروسات", "Antivirus"), defender), ("firewall_off", L("الفايروول", "Firewall"), firewall),
            ("devices", L("الأجهزة والتعريفات", "Devices and drivers"), devices), ("errors", L("أخطاء النظام", "System errors"), errors),
            ("dns", L("أسماء المواقع (DNS)", "DNS"), dns), ("internet", L("الإنترنت", "Internet"), internet),
            ("battery", L("البطارية", "Battery"), battery), ("update_days", L("تحديثات ويندوز", "Windows updates"), updates),
            ("reboot", L("تحديثات مستنية ريستارت", "Pending restart"), reboot), ("uptime_days", L("مدة التشغيل", "Uptime"), uptime),
            ("startup", L("برامج بدء التشغيل", "Startup programs"), startup), ("temp_bytes", L("الملفات المؤقتة", "Temporary files"), temp),
            ("top", L("أكتر البرامج استهلاكًا", "Top memory users"), top)):
        check(ident, title, judge)
    found.sort(key=lambda f: LEVELS.index(f["level"]))
    return found


def summarise(findings: list, lang: str = "ar") -> dict:
    counts = {level: sum(f["level"] == level for f in findings) for level in LEVELS}
    checked = counts["ok"] + counts["warn"] + counts["bad"]
    score = max(0, 100 - sum(COST[f["level"]] for f in findings)) if checked else None
    def L(ar, en):
        return en if lang == "en" else ar

    if score is None:
        verdict = L("مقدرتش أفحص الجهاز", "Could not check the PC")
    elif counts["bad"]:
        verdict = L("في مشاكل محتاجة تتصلح", "Some problems need fixing")
    elif counts["warn"]:
        verdict = L("كويس، بس في حاجات تاخد بالك منها", "Good, with a few things to watch")
    else:
        verdict = L("كل اللي اتفحص سليم", "Everything checked is fine")
    if counts["unknown"] and score is not None:
        verdict += L(f" · {counts['unknown']} فحص مقدرتش أقراه", f" · {counts['unknown']} could not be read")
    return {"score": score, "counts": counts, "verdict": verdict}


def text(findings: list, lang: str = "ar") -> str:
    """The short version for the chat thread."""
    head = summarise(findings, lang)
    score = "—" if head["score"] is None else f"{head['score']}/100"
    rows = [("PC check" if lang == "en" else "فحص الجهاز") + f": {score} · {head['verdict']}"]
    marks = {"bad": "✗", "warn": "⚠", "unknown": "?"}
    rows += [f"{marks[f['level']]} {f['title']}: {f['detail']}" for f in findings if f["level"] != "ok"]
    return "\n".join(rows)


def page(findings: list, lang: str = "ar") -> str:
    head = summarise(findings, lang)
    e = report.esc
    score = head["score"]
    tone = "unknown" if score is None else "bad" if head["counts"]["bad"] else \
        "warn" if head["counts"]["warn"] else "ok"
    words = ({"bad": "Problem", "warn": "Warning", "unknown": "Not checked", "ok": "OK"} if lang == "en"
             else {"bad": "مشكلة", "warn": "تنبيه", "unknown": "متفحصش", "ok": "سليم"})
    body = [f"<div class='card'><div class='score {tone}'>{'—' if score is None else score}</div>"
            f"<div><b>{e(head['verdict'])}</b></div><div class='muted'>"
            + " · ".join(f"{words[k]} {head['counts'][k]}" for k in LEVELS) + "</div></div>"]
    for item in findings:
        fix = f"<div><b>{'Fix' if lang == 'en' else 'الحل'}:</b> {e(item['fix'])}</div>" if item["fix"] else ""
        body.append(f"<div class='card row'><div><b>{e(item['title'])}</b>"
                    f"<div class='muted'>{e(item['detail'])}</div>{fix}</div>"
                    f"<span class='tag {item['level']}'>{words[item['level']]}</span></div>")
    return report.page("PC health report" if lang == "en" else "تقرير فحص الجهاز", "".join(body), lang)
