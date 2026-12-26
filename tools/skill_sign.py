"""Make a signing key, sign a skill folder, or check a skill's signature.

    py tools/skill_sign.py new  --name echo-1 --out echo-1.key.json
    py tools/skill_sign.py sign --key echo-1.key.json --skill skills/media
    py tools/skill_sign.py check --skill skills/media

The private key file holds ``n``, ``e`` and ``d``. Keep it off the repo: the
public half goes in ``python/echo/keys.py`` (or settings.json ``trusted_keys``).
Signing writes the ``signature`` block into the skill's manifest.json.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "python"))

from echo.skillstore import SHA256_PREFIX, folder_digest  # noqa: E402

SMALL_PRIMES = [2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47, 53, 59, 61, 67, 71]


def is_probable_prime(number: int, rounds: int = 40) -> bool:
    if number < 2:
        return False
    for prime in SMALL_PRIMES:
        if number % prime == 0:
            return number == prime
    odd = number - 1
    shift = 0
    while odd % 2 == 0:
        odd //= 2
        shift += 1
    for _ in range(rounds):
        witness = secrets.randbelow(number - 3) + 2
        value = pow(witness, odd, number)
        if value in (1, number - 1):
            continue
        for _ in range(shift - 1):
            value = pow(value, 2, number)
            if value == number - 1:
                break
        else:
            return False
    return True


def random_prime(bits: int) -> int:
    while True:
        candidate = secrets.randbits(bits) | (1 << (bits - 1)) | 1
        if is_probable_prime(candidate):
            return candidate


def generate(bits: int = 2048) -> dict:
    while True:
        p, q = random_prime(bits // 2), random_prime(bits // 2)
        if p == q:
            continue
        modulus = p * q
        if modulus.bit_length() != bits:
            continue
        phi = (p - 1) * (q - 1) // _gcd(p - 1, q - 1)
        exponent = 65537
        if _gcd(exponent, phi) != 1:
            continue
        return {"n": format(modulus, "x"), "e": exponent, "d": format(pow(exponent, -1, phi), "x")}


def _gcd(a: int, b: int) -> int:
    while b:
        a, b = b, a % b
    return a


def sign(folder: Path, key: dict, name: str) -> dict:
    modulus = int(key["n"], 16)
    size = (modulus.bit_length() + 7) // 8
    manifest_path = Path(folder) / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest.pop("signature", None)
    digest = folder_digest(folder, manifest).encode("ascii")
    encoded = (b"\x00\x01" + b"\xff" * (size - 3 - len(SHA256_PREFIX) - 32)
               + b"\x00" + SHA256_PREFIX + hashlib.sha256(digest).digest())
    signature = pow(int.from_bytes(encoded, "big"), int(key["d"], 16), modulus)
    block = {"algo": "rsa-sha256", "key": name,
             "value": base64.b64encode(signature.to_bytes(size, "big")).decode("ascii")}
    manifest["signature"] = block
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                             encoding="utf-8")
    return block


def main() -> int:
    parser = argparse.ArgumentParser(description="Sign echo skills.")
    sub = parser.add_subparsers(dest="command", required=True)
    make = sub.add_parser("new", help="make a new key pair")
    make.add_argument("--name", default="echo-1")
    make.add_argument("--bits", type=int, default=2048)
    make.add_argument("--out", required=True)
    signing = sub.add_parser("sign", help="sign a skill folder")
    signing.add_argument("--key", required=True)
    signing.add_argument("--skill", required=True)
    signing.add_argument("--name", default="")
    check = sub.add_parser("check", help="check a skill's signature")
    check.add_argument("--skill", required=True)
    check.add_argument("--keys", default="", help="a key json file to trust")

    arguments = parser.parse_args()
    if arguments.command == "new":
        key = generate(arguments.bits)
        Path(arguments.out).write_text(json.dumps({**key, "name": arguments.name}, indent=2),
                                       encoding="utf-8")
        print(f"private key: {arguments.out}")
        print("public half for python/echo/keys.py:")
        print(f'    "{arguments.name}": {{"n": "{key["n"]}", "e": {key["e"]}}},')
        return 0

    folder = Path(arguments.skill)
    if arguments.command == "sign":
        key = json.loads(Path(arguments.key).read_text(encoding="utf-8"))
        name = arguments.name or str(key.get("name") or "echo-1")
        block = sign(folder, key, name)
        print(f"signed {folder} with {name} ({len(block['value'])} base64 chars)")
        return 0

    from echo.skillstore import verify
    trusted = {}
    if arguments.keys:
        key = json.loads(Path(arguments.keys).read_text(encoding="utf-8"))
        trusted[str(key.get("name") or "echo-1")] = {"n": key["n"], "e": key["e"]}
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    verdict = verify(folder, manifest, trusted)
    print(f"{verdict['kind']}: {verdict['reason']}")
    return 0 if verdict["kind"] == "official" else 1


if __name__ == "__main__":
    raise SystemExit(main())
