# Notes for Claude

New here? Read HANDOFF.md first (what Spoolmill is, Rasmus' preferences, open work). Then read ARCHITECTURE.md: it describes the structure and the rules for adding features (own module, EventBus, append-only migrations, Danish UI text via t()).

- Run `python -m pytest -q` before every commit.
- The person (Rasmus) writes Danish; reply in Danish.
- One feature per branch, pull request to `main`.
- Version numbers (Rasmus' rule, 2026-12-08): a big update with many changes bumps the third number (0.5.0.1 -> 0.5.1);
  a small fix or hotfix to that update bumps a fourth number (0.5.1 -> 0.5.1.1, 0.5.1.2). Bump `__version__` in
  `app/__init__.py` in its own PR, then give Rasmus the release link (HANDOFF.md, "Releases need him").
