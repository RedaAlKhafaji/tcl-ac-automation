# Contributing to TCL Grid Guard

Thanks for helping improve TCL Grid Guard!

## Ways to Contribute
- Test and document `AWS_REGION` / `TCL_LOAD_BALANCE_URL` settings for non-EU TCL accounts.
- Share tested `generatorMode` levels and `workMode` codes for additional TCL inverter AC models.
- Report bugs or improvements for Tuya, Webhook (iOS Shortcuts / Shelly / Home Assistant), or LAN Ping modes.
- Expand documentation or Arabic/other language translations.

## Before Opening a Pull Request
1. Never commit `.env` files, real tokens, emails, or device IDs.
2. Run checks locally:
   ```bash
   python -m py_compile main.py setup.py
   python -m unittest discover -s tests -v
   ```
3. Keep changes focused and explain how you tested them (live AC or `DRY_RUN=1`).
