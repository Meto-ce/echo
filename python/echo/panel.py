"""The settings window: a card of its own, floating under the notch.

It is drawn on the same transparent surface as the notch but it is a separate
island in it: its own rounded card, its own shadow, its own drop animation, and
a gap between it and the notch, so it reads as a window rather than as part of
the notch body.
"""
from __future__ import annotations

from .canvas import Canvas, fade, icon as draw_icon
from .presence import exe_name
from .settings import NUMBERS
from .skillstore import tier, tier_label
from .view import Box

PANEL_W = 404.0
PANEL_H = 590.0
PAD = 18.0


def _divider(canvas: Canvas, x: float, y: float, w: float, colour, alpha: float) -> float:
    canvas.rect(x, y, w, 1, fade(colour, 0.55 * alpha))
    return y + 12


def _label(canvas: Canvas, x: float, y: float, w: float, title: str, colour, alpha: float,
           note: str = "") -> float:
    canvas.text(title, x, y, 140, 12, 9, fade(colour, 0.95 * alpha), "left", True)
    if note:
        canvas.text(note, x + 90, y, w - 90, 12, 9, fade(colour, 0.8 * alpha), "right")
    return y + 17


def _segmented(canvas: Canvas, notch, x: float, y: float, w: float, options, value: str,
               action: str, alpha: float, height: float = 26.0) -> None:
    theme = notch.theme
    accent = theme.color("accent")
    text = theme.color("text")
    muted = theme.color("muted")
    gap = 4.0
    count = len(options)
    cell = (w - gap * (count - 1)) / count
    names = [name for name, _ in options]
    index = names.index(value) if value in names else 0
    slide = notch.segment(action, float(index))
    canvas.rrect(x, y, w, height, 8, fade(theme.color("card_alt"), alpha))
    canvas.rrect(x + slide.value * (cell + gap), y, cell, height, 8, fade(accent, 0.92 * alpha))
    for position, (name, label) in enumerate(options):
        selected = name == value
        canvas.text(label, x + position * (cell + gap), y, cell, height, 9.5,
                    fade(theme.color("on_accent") if selected else muted, alpha), "center", selected)
        canvas.hit(f"{action}:{name}", x + position * (cell + gap), y, cell, height)


def _toggle(canvas: Canvas, notch, x: float, y: float, w: float, label: str, ident: str,
            on: bool, alpha: float) -> None:
    theme = notch.theme
    accent = theme.color("accent")
    hovered = notch.hot(ident)
    if hovered:
        canvas.rrect(x - 6, y - 3, w + 12, 26, 7, fade(theme.color("card_alt"), 0.75 * alpha))
    canvas.text(label, x, y + 3, w - 44, 18, 10.5, fade(theme.color("text"), alpha))
    slide = notch.toggle(ident, on)
    track_x = x + w - 34
    canvas.rrect(track_x, y + 1, 34, 18, 9,
                 fade(accent if on else theme.color("line"), alpha))
    canvas.circle(track_x + 9 + 16 * slide.value, y + 10, 7,
                  fade(theme.color("on_accent") if on else theme.color("muted"), alpha))
    canvas.hit(ident, x - 6, y - 3, w + 12, 26)


PAGES = (("general", "General"), ("look", "Look"), ("size", "Shape"), ("games", "Games"),
         ("skills", "Skills"), ("updates", "Updates"))
SKILLS_PER_PAGE = 5
ROW = 34.0


def _segment_row(canvas, notch, x, y, w, label, key, options, alpha) -> float:
    canvas.text(label, x, y, w, 12, 9, fade(notch.theme.color("muted"), alpha), "left", True)
    current = str(notch.settings.get(key))
    _segmented(canvas, notch, x, y + 16, w, options, current, f"settings.set:{key}", alpha)
    return y + 50


def _value_row(canvas, notch, x, y, w, label, key, shown, alpha) -> float:
    """label ........ [-] value [+]"""
    theme = notch.theme
    canvas.text(label, x, y + 3, w - 120, 20, 10.5, fade(theme.color("text"), alpha))
    for left, sign, glyph in ((x + w - 112, -1, "minus"), (x + w - 24, 1, "plus")):
        ident = f"settings.step:{key}:{sign}"
        hovered = notch.hot(ident)
        canvas.rrect(left, y + 1, 24, 24, 7,
                     fade(theme.color("accent" if hovered else "card_alt"), alpha))
        draw_icon(canvas, glyph, left + 12, y + 13, 11,
                  fade(theme.color("on_accent" if hovered else "text"), alpha))
        canvas.hit(ident, left, y + 1, 24, 24)
    canvas.text(shown, x + w - 88, y + 1, 64, 24, 10.5, fade(theme.color("text"), alpha), "center")
    return y + 30


def _switch_row(canvas, notch, x, y, w, items, alpha) -> float:
    column = (w - 16) / 2.0
    for index, (label, key) in enumerate(items):
        if key == "autostart":
            on = bool(notch.env.get("autostart"))
        else:
            on = bool(notch.settings.get(key))
        _toggle(canvas, notch, x + index * (column + 16), y, column, label,
                f"settings.flip:{key}", on, alpha)
    return y + ROW


def _button(canvas, notch, x, y, w, label, ident, alpha, height=28.0) -> None:
    theme = notch.theme
    hovered = notch.hot(ident)
    canvas.rrect(x, y, w, height, 8, fade(theme.color("accent" if hovered else "card_alt"), alpha))
    canvas.text(label, x, y, w, height, 10,
                fade(theme.color("on_accent" if hovered else "text"), alpha), "center")
    canvas.hit(ident, x, y, w, height)


def _page_general(notch, canvas, x, y, w, alpha) -> None:
    number = notch.settings.get
    y = _switch_row(canvas, notch, x, y, w,
                    (("Open on click", "click_open"), ("Hover peek", "hover_open")), alpha)
    y = _switch_row(canvas, notch, x, y, w, (("Badges", "badges"), ("Sounds", "sounds")), alpha)
    y = _switch_row(canvas, notch, x, y, w,
                    (("Commands in chat", "commands"), ("Instinct hands", "agent_hands")), alpha)
    y = _switch_row(canvas, notch, x, y, w,
                    (("24-hour clock", "clock_24h"), ("Start with Windows", "autostart")), alpha)
    y += 8
    y = _value_row(canvas, notch, x, y, w, "Delay before hover peek", "hover_delay",
                   f"{int(number('hover_delay'))} ms", alpha)
    y = _value_row(canvas, notch, x, y, w, "Delay before closing", "close_delay",
                   f"{int(number('close_delay'))} ms", alpha)
    y += 12
    y = _segment_row(canvas, notch, x, y, w, "MOUSE WHEEL", "wheel_action",
                     (("volume", "Volume"), ("tabs", "Switch tabs"), ("off", "Off")), alpha)
    y = _segment_row(canvas, notch, x, y, w, "DATE LANGUAGE", "date_language",
                     (("ar", "\u0627\u0644\u0639\u0631\u0628\u064a\u0629"), ("en", "English")), alpha)
    y += 8
    half = (w - 8) / 2.0
    _button(canvas, notch, x, y, half, "Reset all settings", "settings.reset", alpha)
    _button(canvas, notch, x + half + 8, y, half, "Open data folder", "settings.datafolder", alpha)


def _theme_tile(canvas, notch, item, x, y, w, h, alpha) -> None:
    """A miniature of the notch in that theme's own colours."""
    theme = notch.theme
    ident = f"settings.theme:{item.name}"
    selected = item.name == str(notch.settings.get("theme"))
    canvas.shape(x, y, w, h, 9, 9, fade(item.color("card"), alpha), 0.0, True, "",
                 fade(theme.color("accent"), alpha) if selected
                 else fade(theme.color("text"), (0.28 if notch.hot(ident) else 0.10) * alpha),
                 1.8 if selected else 1.0)
    canvas.shape(x + w / 2 - 22, y + 1, 44, 13, 0, 7, fade(item.color("bg"), alpha), 3.0,
                 item.smooth)
    canvas.circle(x + w / 2 - 12, y + 7, 2.6, fade(item.color("accent"), alpha))
    canvas.rrect(x + w / 2 - 6, y + 5.8, 18, 2.4, 1.2, fade(item.color("muted"), alpha))
    canvas.text(item.name, x + 2, y + 18, w - 4, 18, 9.5,
                fade(item.color("text"), alpha), "center", selected)
    canvas.hit(ident, x, y, w, h)


THEMES_PER_PAGE = 12


def _page_look(notch, canvas, x, y, w, alpha) -> None:
    theme = notch.theme
    muted = theme.color("muted")
    themes = notch.themes
    pages = max(1, (len(themes) + THEMES_PER_PAGE - 1) // THEMES_PER_PAGE)
    page = notch.theme_page % pages
    _label(canvas, x, y, w, "THEME", muted, alpha)
    if pages > 1:
        ident = "settings.themepage:1"
        canvas.text(f"More themes  {page + 1}/{pages}  \u203a", x + w - 140, y, 140, 12, 9,
                    fade(theme.color("accent"), alpha), "right", True)
        canvas.hit(ident, x + w - 140, y - 4, 140, 20)
    y += 17
    cell = (w - 18) / 4.0
    shown = themes[page * THEMES_PER_PAGE:(page + 1) * THEMES_PER_PAGE]
    for index, item in enumerate(shown):
        row, column = divmod(index, 4)
        _theme_tile(canvas, notch, item, x + column * (cell + 6), y + row * 46, cell, 40, alpha)
    y += 46 * ((len(shown) + 3) // 4) + 6

    y = _label(canvas, x, y, w, "ACCENT", muted, alpha)
    chosen = str(notch.settings.get("accent"))
    pitch = (w - 20) / len(notch.accents)
    for index, colour in enumerate(("",) + tuple(notch.accents)):
        cx, cy = x + 9 + index * pitch, y + 9
        if colour:
            canvas.circle(cx, cy, 8, fade(colour, alpha))
        else:                                 # the theme's own accent
            canvas.ring(cx, cy, 7.5, fade(muted, alpha), 1.4)
            canvas.text("A", cx - 8, cy - 8, 16, 16, 9, fade(muted, alpha), "center", True)
        if chosen.lower() == colour.lower():
            canvas.ring(cx, cy, 11.5, fade(theme.color("text"), alpha), 1.4)
        canvas.hit(f"settings.accent:{colour}", cx - pitch / 2, cy - 12, pitch, 24)
    y += 30
    y = _segment_row(canvas, notch, x, y, w, "IDLE FACE", "idle_face",
                     (("eyes", "Eyes"), ("clock", "Clock"), ("none", "Nothing")), alpha)
    y = _segment_row(canvas, notch, x, y, w, "MOTION", "motion",
                     (("smooth", "Smooth"), ("snappy", "Snappy"), ("bouncy", "Bouncy"),
                      ("reduced", "Reduced")), alpha)
    y = _value_row(canvas, notch, x, y, w, "Opacity", "opacity",
                   f"{int(round(notch.settings.get('opacity') * 100))}%", alpha) + 2
    y = _switch_row(canvas, notch, x, y, w, (("Glow", "glow"), ("Fade when idle", "idle_fade")),
                    alpha)
    y = _switch_row(canvas, notch, x, y, w,
                    (("Mini player", "show_media_bars"), ("Clock bubble", "peek_clock")), alpha)
    _switch_row(canvas, notch, x, y, w, (("Date bubble", "peek_date"),), alpha)


def _page_size(notch, canvas, x, y, w, alpha) -> None:
    get = notch.settings.get
    radius = get("notch_radius") or notch.theme.number("radius", 10)
    flare = get("ear")
    monitor = int(get("monitor"))
    y = _segment_row(canvas, notch, x, y, w, "SHAPE", "mode",
                     (("notch", "Notch"), ("island", "Island")), alpha)
    y = _segment_row(canvas, notch, x, y, w, "CORNERS", "corner",
                     (("theme", "Theme"), ("smooth", "Smooth"), ("round", "Round")), alpha)
    rows = [
        ("Corner radius", "notch_radius", f"{int(radius)}"),
        ("Open width", "expanded_width", f"{int(get('expanded_width'))}"),
        ("Open height", "expanded_height", f"{int(get('expanded_height'))}"),
        ("Closed width", "collapsed_width", f"{int(get('collapsed_width'))}"),
        ("Closed height", "collapsed_height", f"{int(get('collapsed_height'))}"),
        ("Hover widening", "peek_extra", f"{int(get('peek_extra'))}"),
        ("Move left / right", "offset_x", f"{int(get('offset_x'))}"),
        ("Distance from top", "offset_y", f"{int(get('offset_y'))}"),
        ("Monitor", "monitor", "Main" if monitor == 0 else f"#{monitor}"),
    ]
    if get("mode") == "notch":
        rows.insert(1, ("Edge flare", "ear", "Theme" if flare < 0 else f"{int(flare)}"))
    for label, key, shown in rows:
        y = _value_row(canvas, notch, x, y, w, label, key, shown, alpha) - 1
    y += 6
    _segmented(canvas, notch, x, y, w, (("30", "30 fps (battery)"), ("60", "60 fps")),
               str(int(get("fps_limit"))), "settings.set:fps_limit", alpha)
    _button(canvas, notch, x, y + 34, w, "Reset size and position", "settings.resetsize", alpha)


def _page_games(notch, canvas, x, y, w, alpha) -> None:
    muted = notch.theme.color("muted")
    y = _segment_row(canvas, notch, x, y, w, "FULL-SCREEN VIDEOS AND APPS", "fullscreen_mode",
                     (("hide", "Hide"), ("edge", "Top edge"), ("mini", "Mini"), ("show", "Show")),
                     alpha)
    canvas.text("Top edge: hidden until you push the mouse against the top.", x, y - 6, w, 14, 9,
                fade(muted, alpha))
    y += 18
    y = _segment_row(canvas, notch, x, y, w, "GAMING MODE", "game_mode",
                     (("off", "Off"), ("auto", "Automatic"), ("on", "Always on")), alpha)
    y = _segment_row(canvas, notch, x, y, w, "WHILE GAMING", "game_action",
                     (("hide", "Hide"), ("mini", "Mini clock"), ("show", "Show")), alpha)
    canvas.text("Gaming mode pauses badges and the mouse hook. Ctrl+Alt+G toggles it.", x, y - 4,
                w, 14, 9, fade(muted, alpha))
    y += 24
    canvas.rrect(x, y, w, 46, 10, fade(notch.theme.color("bg_alt"), alpha))
    full = notch.env.get("full", "none")
    state = "Gaming mode is active" if notch.presence["game"] else \
        {"none": "Nothing is full screen", "present": "Presentation running"}.get(
            full, "A full-screen app is running")
    canvas.text(state, x + 12, y + 6, w - 24, 18, 10.5, fade(notch.theme.color("text"), alpha))
    last = exe_name(notch.last_fullscreen) if notch.last_fullscreen else ""
    canvas.text(f"Last full-screen app: {last or 'none yet'}", x + 12, y + 24, w - 24, 16, 9,
                fade(muted, alpha))
    y += 56
    games = notch.settings.get("game_apps")
    if last:
        known = last in games
        _button(canvas, notch, x, y, w,
                f"Stop treating {last} as a game" if known else f"Always treat {last} as a game",
                "settings.gameapp", alpha)
        y += 34
    if games:
        _button(canvas, notch, x, y, w, f"Clear my game list ({len(games)})", "settings.gameclear",
                alpha)


def _page_skills(notch, canvas, x, y, w, alpha) -> None:
    theme = notch.theme
    text, muted, accent = theme.color("text"), theme.color("muted"), theme.color("accent")
    updates = getattr(notch, "skill_updates", None)
    pending = getattr(notch, "pending_skill", None)
    open_settings = getattr(notch, "skill_settings_open", "")
    if open_settings:
        _skill_settings_page(notch, canvas, x, y, w, alpha, open_settings)
        return
    if pending:
        _pending_skill(notch, canvas, x, y, w, alpha, pending)
        return

    everything = notch.all_skills
    pages = max(1, (len(everything) + SKILLS_PER_PAGE - 1) // SKILLS_PER_PAGE)
    page = max(0, min(notch.skill_page, pages - 1))
    first = page * SKILLS_PER_PAGE
    for index, skill in enumerate(everything[first:first + SKILLS_PER_PAGE], first):
        found = updates.available(skill) if updates else None
        height = 78 if found else 58
        canvas.rrect(x, y, w, height, 10, fade(theme.color("card"), alpha))
        draw_icon(canvas, skill.icon, x + 20, y + 26, 15,
                  fade(accent if skill.enabled else muted, alpha))
        canvas.text(f"{skill.name}  {skill.version if skill.version != '0.0.0' else ''}",
                    x + 40, y + 9, w - 190, 18, 11, fade(text if skill.enabled else muted, alpha),
                    "left", True)
        trust = getattr(skill, "trust", {}) or {}
        kind = trust.get("kind", "built-in")
        badge = tier_label(kind)
        signed = tier(kind) == "official"
        if skill.error:
            note, colour = skill.error.strip().splitlines()[-1], theme.color("danger")
        elif not skill.enabled:
            note, colour = "Off - its code is not loaded", muted
        else:
            declared = list(getattr(skill, "declared_permissions", skill.permissions))
            if not signed and getattr(skill, "builtin", False):
                note = f"{badge} \u00b7 ships with echo, not signed"
            elif not signed and declared:
                note = f"{badge} \u00b7 its permissions are ignored"
            else:
                permissions = ", ".join(str(p) for p in skill.permissions)
                note = f"{badge} \u00b7 {permissions}" if permissions else badge
            colour = theme.color("success") if signed else theme.color("danger")
        canvas.text(note, x + 40, y + 29, w - 190, 16, 9, fade(colour, alpha))
        if found:
            canvas.text(f"{found.get('version', '')} available", x + 40, y + 51, 140, 16, 9,
                        fade(accent, alpha))
            _button(canvas, notch, x + w - 96, y + 47, 70, "Update",
                    f"settings.skillupdate:{skill.id}", alpha, 22)

        if skill.settings_schema:
            ident = f"settings.skillsettings:{skill.id}"
            canvas.text("\u203a", x + w - 196, y + 8, 16, 22, 13,
                        fade(accent if notch.hot(ident) else muted, alpha), "center")
            canvas.hit(ident, x, y, w - 190, height)
        ident = f"settings.skillexport:{skill.id}"
        canvas.rrect(x + w - 136, y + 12, 30, 18, 6,
                     fade(theme.color("card_alt"), alpha))
        canvas.text("zip", x + w - 136, y + 12, 30, 18, 8.5,
                    fade(accent if notch.hot(ident) else muted, alpha), "center")
        canvas.hit(ident, x + w - 138, y + 9, 34, 24)

        for offset, direction, glyph in ((104.0, -1, "\u25b2"), (80.0, 1, "\u25bc")):
            ident = f"settings.skillmove:{skill.id}:{direction}"
            canvas.text(glyph, x + w - offset, y + 12, 22, 22, 8,
                        fade(accent if notch.hot(ident) else muted, alpha), "center")
            canvas.hit(ident, x + w - offset, y + 12, 22, 22)
        ident = f"settings.skill:{skill.id}"
        slide = notch.toggle(ident, skill.enabled)
        track = x + w - 46
        canvas.rrect(track, y + 14, 34, 18, 9,
                     fade(accent if skill.enabled else theme.color("line"), alpha))
        canvas.circle(track + 9 + 16 * slide.value, y + 23, 7,
                      fade(theme.color("on_accent") if skill.enabled else muted, alpha))
        canvas.hit(ident, track - 4, y + 10, 42, 26)
        y += height + 6

    if pages > 1:
        _button(canvas, notch, x, y + 2, 70, "Previous", "settings.skillpage:-1", alpha, 24)
        canvas.text(f"{page + 1} / {pages}", x, y + 2, w, 24, 9.5, fade(muted, alpha), "center")
        _button(canvas, notch, x + w - 70, y + 2, 70, "Next", "settings.skillpage:1", alpha, 24)
        y += 32

    if updates is not None and updates.status:
        canvas.text(updates.status, x, y + 2, w, 16, 9, fade(muted, alpha))
        y += 20

    third = (w - 16) / 3.0
    _button(canvas, notch, x, y + 2, third, "Reload", "settings.skillreload", alpha)
    _button(canvas, notch, x + third + 8, y + 2, third, "Import .zip", "settings.skillimport",
            alpha)
    _button(canvas, notch, x + (third + 8) * 2, y + 2, third, "Check updates",
            "settings.skillcheck", alpha)
    y += 36
    half = (w - 8) / 2.0
    _button(canvas, notch, x, y + 2, half, "New skill", "settings.skillnew", alpha)
    _button(canvas, notch, x + half + 8, y + 2, half, "Open folder", "settings.skillfolder",
            alpha)


def _skill_settings_page(notch, canvas, x, y, w, alpha, ident) -> None:
    theme = notch.theme
    text, muted, accent = theme.color("text"), theme.color("muted"), theme.color("accent")
    skill = notch.by_id.get(ident)
    if skill is None:
        notch.skill_settings_open = ""
        return
    schema = skill.settings_schema or {}
    store = notch.skill_settings
    defaults = skill.setting_defaults or {}

    canvas.text(f"{skill.name}", x, y, w - 90, 22, 13.5, fade(text, alpha), "left", True)
    canvas.text(skill.version, x, y, w - 90, 22, 9.5, fade(muted, alpha), "right")
    _button(canvas, notch, x + w - 82, y - 2, 82, "Back", "settings.skillsettingsback", alpha, 24)
    y += 26
    if schema.get("subtitle"):
        canvas.text(str(schema["subtitle"]), x, y, w, 30, 9, fade(muted, alpha), wrap=True)
        y += 32

    for field in schema.get("fields") or []:
        if not isinstance(field, dict) or not field.get("key"):
            continue
        key = str(field["key"])
        value = store.get(skill.id, key, defaults.get(key, field.get("default")))
        kind = str(field.get("type") or "toggle")
        canvas.text(str(field.get("label") or key), x, y,
                    w - (232 if kind == "text" else 150), 18, 10, fade(text, alpha))
        if kind == "toggle":
            _toggle(canvas, notch, x + w - 60, y - 2, 60, "", f"settings.skillfield:{skill.id}:{key}",
                    bool(value), alpha)
        elif kind == "choice":
            options = [(str(pair[0]), str(pair[1])) for pair in field.get("options") or []
                       if isinstance(pair, (list, tuple)) and len(pair) == 2]
            label = dict(options).get(str(value), str(value))
            _button(canvas, notch, x + w - 150, y - 3, 150, f"{label}  \u203a",
                    f"settings.skillfield:{skill.id}:{key}", alpha, 24)
        elif kind == "text":
            # A value typed here lands in skill-settings.json the moment Enter is
            # pressed, and the skill hears about it straight away.
            ident = f"input:settings.skilltext:{skill.id}:{key}"
            notch.field_values.setdefault(ident, str(value or ""))
            notch.input_widget(canvas, Box(x + w - 216, y - 3, 216, 24), ident,
                               str(field.get("hint") or ""), 9.5,
                               on_submit=lambda text, s=skill.id, k=key:
                               notch.skill_text_changed(s, k, text))
        y += 32

    if schema.get("models"):
        y += 2
        canvas.text("Models", x, y, w, 18, 10, fade(text, alpha), "left", True)
        y += 22
        state = {}
        instance = skill.instance
        if instance is not None and hasattr(instance, "settings_state"):
            try:
                state = instance.settings_state(notch.ctx) or {}
            except Exception:                      # noqa: BLE001 - the page must still draw
                state = {}
        for model in state.get("models") or []:
            key = str(model.get("key", ""))
            canvas.rrect(x, y, w, 34, 8, fade(theme.color("card"), alpha))
            canvas.text(f"{model.get('name', key)}", x + 12, y + 8, 120, 18, 10.5,
                        fade(text, alpha), "left", True)
            note = str(model.get("size") or "")
            if model.get("installed"):
                state_note = "in use" if model.get("current") else "installed"
                note = f"{note} \u00b7 {state_note}" if note else state_note
            canvas.text(note, x + 128, y + 9, 150, 18, 9,
                        fade(accent if model.get("current") and model.get("installed")
                             else muted, alpha))
            if model.get("installed") and not model.get("current"):
                _button(canvas, notch, x + w - 152, y + 6, 62, "Use",
                        f"settings.skillmodel:{skill.id}:use:{key}", alpha, 22)
            label = "Remove" if model.get("installed") else "Get"
            action = "remove" if model.get("installed") else "get"
            _button(canvas, notch, x + w - 84, y + 6, 76, label,
                    f"settings.skillmodel:{skill.id}:{action}:{key}", alpha, 22)
            y += 38
        if state.get("status"):
            canvas.text(str(state["status"]), x, y + 2, w, 16, 9, fade(muted, alpha))
            y += 18
    else:
        y += 4

    if skill.settings_schema:
        canvas.text(f"The values live in data/skill-settings.json. {skill.name} keeps "
                    "them across updates.", x, y + 6, w, 30, 9, fade(muted, alpha), wrap=True)


def _pending_skill(notch, canvas, x, y, w, alpha, pending) -> None:
    theme = notch.theme
    text, muted, accent = theme.color("text"), theme.color("muted"), theme.color("accent")
    canvas.rrect(x, y, w, 96, 12, fade(theme.color("card"), alpha))
    canvas.text(f"{pending.get('name', 'Skill')} {pending.get('version', '')}",
                x + 16, y + 14, w - 32, 20, 12, fade(text, alpha), "left", True)
    canvas.text("This zip holds a skill. Installing it adds it to your skills; you can "
                "turn it on from here. A skill no echo key signed is marked Unofficial "
                "and cannot update itself.", x + 16, y + 38, w - 32, 36, 9,
                fade(muted, alpha), wrap=True)
    half = (w - 40) / 2.0
    _button(canvas, notch, x + 16, y + 76, half, "Install", "settings.skillinstall", alpha, 24)
    _button(canvas, notch, x + 24 + half, y + 76, half, "Cancel", "settings.skillcancel",
            alpha, 24)
    y += 108
    canvas.text("Drop another skill zip on the notch any time to import it.",
                x, y, w, 30, 9, fade(muted, alpha))


def _page_updates(notch, canvas, x, y, w, alpha) -> None:
    theme = notch.theme
    text, muted, accent = theme.color("text"), theme.color("muted"), theme.color("accent")
    updater = getattr(notch, "updater", None)
    canvas.text("Version", x, y, 90, 18, 9.5, fade(muted, alpha), "left", True)
    canvas.text(notch.version, x + 90, y, w - 90, 18, 11, fade(text, alpha), "left", True)
    y += 26
    if updater is None:
        canvas.text("The updater could not start.", x, y, w, 18, 10, fade(theme.color("danger"), alpha))
        return

    latest = updater.latest or {}
    if updater.busy and updater.status:
        note, colour = updater.status, accent
    elif updater.available:
        note, colour = f"{latest.get('version', '')} is available", accent
    elif updater.status:
        note, colour = updater.status, muted
    else:
        note, colour = "Not checked yet", muted
    canvas.text(note, x, y, w, 18, 10.5, fade(colour, alpha))
    y += 24
    if updater.available and latest.get("notes"):
        canvas.text(latest["notes"].replace("\r", "").split("\n")[0][:110],
                    x, y, w, 16, 9, fade(muted, alpha))
        y += 20
    y += 6
    half = (w - 10) / 2.0
    _button(canvas, notch, x, y, half, "Check now", "settings.updatecheck", alpha)
    label = "Install and restart" if updater.available else "Nothing to install"
    _button(canvas, notch, x + half + 10, y, half, label,
            "settings.updateinstall" if updater.available else "settings.updatenone", alpha)
    y += 40
    canvas.text(f"Releases come from github.com/{updater.repo}. Set update_repo in "
                "settings.json to change it. Your data folder is never touched.",
                x, y, w, 40, 9, fade(muted, alpha), wrap=True)


RENDER = {"general": _page_general, "look": _page_look, "size": _page_size,
          "games": _page_games, "skills": _page_skills, "updates": _page_updates}


def draw(notch, canvas: Canvas, x: float, y: float, w: float, h: float, alpha: float) -> None:
    theme = notch.theme
    accent = theme.color("accent")
    text = theme.color("text")
    alpha = max(0.0, min(1.0, alpha))

    canvas.shadow(x + 6, y + 9, w - 12, h - 12, 16, fade("#000000", 0.45 * alpha), 22)
    canvas.rrect(x, y, w, h, 16, fade(theme.color("bg_alt"), 0.99 * alpha))
    canvas.srect(x + 0.5, y + 0.5, w - 1, h - 1, 16, fade(theme.color("rim"), alpha), 1)

    left = x + PAD
    inner = w - PAD * 2
    canvas.text("Settings", left, y + 14, 120, 22, 14.5, fade(text, alpha), "left", True)
    canvas.text(f"echo {notch.version}", left, y + 15, inner - 34, 20, 9.5,
                fade(theme.color("muted"), alpha), "right")

    close_x, close_y = x + w - 24, y + 24
    closing = notch.hot("panel.close")
    canvas.circle(close_x, close_y, 11, fade(accent if closing else theme.color("card_alt"), alpha))
    draw_icon(canvas, "close", close_x, close_y, 11,
              fade(theme.color("on_accent") if closing else text, alpha))
    canvas.hit("panel.close", close_x - 12, close_y - 12, 24, 24)

    _segmented(canvas, notch, left, y + 44, inner, PAGES, notch.settings_page, "settings.page",
               alpha)
    _divider(canvas, left, y + 80, inner, theme.color("line"), alpha)
    RENDER.get(notch.settings_page, _page_general)(notch, canvas, left, y + 94, inner, alpha)
