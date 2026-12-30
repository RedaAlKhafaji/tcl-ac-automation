# Contributing to TCL Grid Guard

Thanks for helping improve TCL Grid Guard!

## Ways to Contribute
- Test and document `AWS_REGION` / `TCL_LOAD_BALANCE_URL` settings for non-EU TCL accounts.
- Share tested `generatorMode` levels and `workMode` codes for more TCL inverter AC models.
- Report bugs or improvements for Tuya, Webhook (iOS Shortcuts / Shelly / Home Assistant) or LAN Ping modes.
- Expand the documentation or the Arabic and other translations.

## Before Opening a Pull Request
1. Never commit `.env` files, real tokens, emails or device IDs.
2. Run the checks locally:
   ```bash
   pip install ruff
   ruff check .
   python -m py_compile main.py configure.py
   python -m unittest discover -s tests -v
   ```
3. Keep changes focused and explain how you tested them (live AC or `DRY_RUN=1`).
4. Add a line to `CHANGELOG.md` under *Unreleased*.

Security problems: please follow [SECURITY.md](SECURITY.md) instead of opening a public issue.
