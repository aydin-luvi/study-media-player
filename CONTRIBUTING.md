# Contributing

Thank you for helping Study Media Player. There are three ways to do it.

## Report a problem

**Issues → New issue → "Something does not work".** The form asks for:

- your system (Windows, macOS or Linux) and the player's version (**Help → About**);
- what you did, what you expected and what happened instead;
- a screenshot, if it shows the problem.

Please look first whether someone has already reported the same problem; if so, add what you
know there.

**A security problem?** Please do not open an issue: follow [SECURITY.md](SECURITY.md) and report
it privately.

## Suggest an idea

**Issues → New issue → "Idea".** Describe what you would like to do and why; a sketch or an
example from another program helps.

## Change the code

For anything bigger than a small fix, please open an issue first, so we can agree on the idea
before you spend time on it. Then:

1. Fork the repository and make your change in a branch.
2. Read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Its rules keep the player correct: never
   calling LibVLC from its own callbacks, the two video output modes, the library folder, safe
   database changes, untrusted text.
3. Run the tests. On Linux: `tools/run_tests.sh` (what to install: "For developers" in the
   [README](README.md#-for-developers)). On Windows and macOS: `pip install -r
   requirements-dev.txt`, then `python -m pytest tests --ignore=tests/test_playback_x11.py`.
   The tests use a throw-away library folder and never touch your own.
4. Never put real course names, notes or video files into tests or screenshots: use the
   made-up sample course (`tests/sample_library.py`).
5. A text the user sees goes inside `tr("...")` (see `i18n.py`), written in English. You do not
   need to translate it.
6. Keep the change focused, and say in the pull request what it changes and why.

Contributions are licensed under the GNU GPL v3 or later, like the rest of the project
([LICENSE](LICENSE)).
