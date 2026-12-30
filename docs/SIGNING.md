# Signing the Windows build

Nothing echo ships today is signed: `echo.exe` and the installer are unsigned, so
Windows shows **Unknown publisher** the first time someone runs them, and
SmartScreen may hide the app behind "More info > Run anyway". This file records
the options; nothing here has been bought or set up.

## What signing changes

- The SmartScreen warning goes away after the certificate builds reputation, not
  on the first download.
- Windows shows the publisher's name instead of "Unknown publisher".
- An installer can be signed with the same certificate (`signtool sign` on
  `echo-Setup-<version>.exe`), and so can `echo.exe`.

## Options

| Option | What it is | Rough cost | Notes |
| --- | --- | --- | --- |
| OV code-signing certificate | A standard certificate from a CA (Certum, Sectigo, SSL.com, GlobalSign) | about EUR 50-200 a year | Works with `signtool`; reputation builds over downloads. Certum's open-source offer is the cheapest route for a project like this. |
| EV code-signing certificate | Extended validation, on a hardware token or cloud HSM | about EUR 250-400 a year | Immediate SmartScreen reputation, but the key lives on hardware or in a cloud service, so builds must run where that key is reachable. |
| CI signing service | SignPath, Azure Trusted Signing, DigiCert KeyLocker | free tiers exist (SignPath for open source) | The key never leaves the service; the build must run in CI and the repository must qualify. Azure Trusted Signing is not available to individuals in Egypt. |

## What it costs in work

1. Buy the certificate (identity documents, a few days).
2. Add a signing step to `.github/workflows/ci.yml` in the release job, with the
   certificate in a repository secret, and sign `echo.exe` before the installer
   packs it.
3. Sign the installer after `iscc`, and verify with `signtool verify /pa`.

## What is not possible

- There is no free way to make the warning disappear immediately.
- Signing the Python skills is a separate mechanism (`tools/skill_sign.py` and
  `python/echo/keys.py`); it is unrelated to Windows code signing.
