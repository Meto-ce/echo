"""
A provider is one file in providers/ that exposes four names:

    NAME          str
    NEEDS_KEY     bool
    DEFAULT_MODEL str
    run(prompt, *, model, api_key, system_prompt, timeout, config) -> str

`config` is that provider's own block from settings.json.
"""
CONTRACT = ("NAME", "NEEDS_KEY", "DEFAULT_MODEL", "run")
