# file: docs\I18N-maintainers.en.md
<p align="center">
  <a href="I18N-maintainers.md"><b>🇷🇺 Русский</b></a> | <b>🇺🇸 English</b>
</p>

---

# routerFW message catalogs

Use `system/lang/<locale>.env` for the two launchers, and
`system/lang/{helper,build,release}.<locale>.env` for helpers, container build
messages and the packer/unpacker respectively. Edit all four locales (EN, RU,
FA and ZH) together. The files are UTF-8 data, not shell code. For dynamic
messages, put the entire sentence in the catalog and pass values separately
with `@1@`, `@2@`, etc.; argument order may differ between translations.
Do not add an English fallback in the caller.

Console prose and machine evidence are separate. Do not translate input
tokens, profile/package IDs, JSON fields, exit codes, or existing log
contracts such as `[TIME]`, `[CACHE DELTA]` and `[LOCKED APK INPUT]`.
Pass raw upstream logs through unchanged. Markdown lessons remain documents.

`python -B scripts/check_i18n_coverage.py --report` lists direct-prose
**candidates**, not confirmed untranslated strings. The source heuristic
does not cover every output form and can flag commands and diagnostic
formats. TestGate's Python suite checks that the tracked debt does not
increase and verifies catalog key and placeholder parity. A clean gate does
not mean that all existing candidates have been migrated. Review
`coverage-debt.json` reductions when removing a candidate; do not approve
a new one simply to turn the gate green.

After catalog changes, regenerate the native standalone unpacker with
`_packer.sh` or `_packer.bat`. The latter needs Windows PowerShell. A
generated unpacker uses its embedded catalog on an empty install, before
the system catalog exists. Set `ROUTERFW_LANG=RU`, `EN`, `FA` or `ZH`
for standalone packing and unpacking; `SYS_LANG` inherited from the
launcher takes precedence. On Linux the standalone tools also recognize
the locale prefix if no explicit language was supplied.

For the optional Python tools, use `--lang RU|EN|FA|ZH` or the inherited locale. Their messages are in the `cli`, `audit`, and `checker` catalog families. The POSIX tools embed generated catalog data so that direct execution with `wget | sh` still works. After editing `tools.<locale>.env`, regenerate their tables with `python -B scripts/generate_posix_tools_i18n.py`.
