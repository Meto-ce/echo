"""
A skill is one file in skills/ that exposes:

    NAME          str    the id used in conditional rules
    DESCRIPTION   str    one line, shown to the user
    ARGS          dict   {arg_name: "str" | "int"}   (empty dict = no args)
    run(context, **args) -> str

`context` gives the skill what it is allowed to touch: settings, and a log().
Nothing else. If a skill needs a new capability, it goes in context on purpose.
"""
from core import paths

CONTRACT = ("NAME", "DESCRIPTION", "ARGS", "run")


class SkillContext:
    """What a skill is allowed to touch."""

    def __init__(self, settings: dict, root):
        self.settings = settings
        self.root = root

    def log(self, message: str) -> None:
        print(f"[skill] {message}")

    def data_dir(self):
        return paths.user("data", self.root)
