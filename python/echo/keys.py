"""Keys the app accepts as signing official skills.

A key is the public half of an RSA key: ``n`` is the modulus in hex and ``e`` the
exponent. Add one here (or in settings.json under ``trusted_keys``) and every
skill carrying ``"signature": {"key": "<name>"}`` that verifies against it is
treated as official. ``tools/skill_sign.py`` makes and uses the private half.

The private half of echo-1 is not in this repository: it stays with whoever
publishes official skills. Losing it costs one new key and re-signing.
"""

OFFICIAL = {
    "echo-1": {
        "n": "b046e187e9fb978ff61057cc237416df33e9971b1f52b35f50ba3263263c9f2c8d0b5aeb442302a7f74dd18b1058590eb2f69d0cef78a7a51e2ebe1334d3d0eb6c5ffdfd0e9cb4c9d96e93a37342e9d9c0150861c8f3c5a8448b1e20090206e51547315ce52be8746bc43437868133a0ab8d187ccbe2b5a9cd45508a81687aa5452c74e8ca3e37ff2181f5bb300e3a79e6da66136493a0b559213dc4c01a009e33395840fa27bd5c1a5414dbdaeb526c03e1b2336b595e511058d73ed1c5098f72013bdad2daaa42544bf18e59914ec7cba988e717f49d647a02aa5ba01b25dbb8a14fd0c152945941934a8de28506b59f2505c568cd322822811456c0f44331",
        "e": 65537,
    },
}
