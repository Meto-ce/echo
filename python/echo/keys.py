"""Keys the app accepts as signing official skills.

A key is the public half of an RSA key: ``n`` is the modulus in hex and ``e`` the
exponent. Add one here (or in settings.json under ``trusted_keys``) and every
skill carrying ``"signature": {"key": "<name>"}`` that verifies against it is
treated as official. ``tools/skill_sign.py`` makes and uses the private half.
"""

OFFICIAL = {}          # name -> {"n": "<hex modulus>", "e": 65537}
