#!/usr/bin/env python3
"""The player's texts for translators (see i18n.py).

    python3 tools/translations.py               # report for Turkish: missing, unused, mistakes
    python3 tools/translations.py --missing     # the missing texts as JSON, ready to fill in

Collects every tr("..."), tr_n("...", "...", n) and tr_later("...") in the program's own .py
files and the tools (not the tests) and compares them with translations/<language>.json, which
maps the English text to the translation. Reported as mistakes: a tr() whose text is not written
out in the call (it cannot be looked up), a tr() that runs when a module is imported (its
language would be fixed before the user's choice is known), and a translation whose
{placeholders} differ from the English text (.format() would fail or lose a value).
Standard library only.
"""
import ast
import json
import string
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
SOURCE_FOLDERS = (PROJECT, PROJECT / "ui", PROJECT / "tools")     # tools: the README animation
FUNCTIONS = ("tr", "tr_n", "tr_later")


def source_files() -> list[Path]:
    return sorted(p for folder in SOURCE_FOLDERS for p in folder.glob("*.py"))


def placeholders(text: str) -> set:
    try:
        return {name for _, name, _, _ in string.Formatter().parse(text) if name is not None}
    except ValueError:
        return {"<broken braces>"}


def _calls(tree):
    """(call node, name, runs_at_import) for every tr / tr_n / tr_later call."""
    found = []

    def visit(node, in_function):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FUNCTIONS:
            found.append((node, node.func.id, not in_function))
        inside = in_function or isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda))
        for child in ast.iter_child_nodes(node):
            # default values and decorators run when the function is defined
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and child in node.decorator_list:
                visit(child, in_function)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)) and child is node.args:
                visit(child, in_function)
            else:
                visit(child, inside)
    visit(tree, False)
    return found


def collect():
    """({english text: [places]}, {singular: plural}, [mistakes])"""
    texts, plurals, mistakes = {}, {}, []
    for path in source_files():
        rel = path.relative_to(PROJECT).as_posix() if path.is_relative_to(PROJECT) else path.as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
        for node, name, at_import in _calls(tree):
            where = f"{rel}:{node.lineno}"
            if path.name == "i18n.py":
                continue
            if name == "tr" and at_import:
                mistakes.append(f"{where}: tr() runs at import time (use tr_later() there, tr() where shown)")
            wanted = 2 if name == "tr_n" else 1
            args = node.args[:wanted]
            if len(args) < wanted or not all(isinstance(a, ast.Constant) and isinstance(a.value, str)
                                             for a in args):
                if name != "tr":           # tr(variable) translates a text marked elsewhere
                    mistakes.append(f"{where}: {name}() needs its English text written out")
                continue
            texts.setdefault(args[0].value, []).append(where)
            if name == "tr_n":
                plurals[args[0].value] = args[1].value
                if placeholders(args[0].value) != placeholders(args[1].value):
                    mistakes.append(f"{where}: singular and plural have different placeholders")
    return texts, plurals, mistakes


def load(language: str) -> dict:
    path = PROJECT / "translations" / f"{language}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def report(language: str = "tr") -> dict:
    texts, plurals, mistakes = collect()
    table = load(language)
    missing = sorted(t for t in texts if not table.get(t))
    unused = sorted(t for t in table if t not in texts)
    for english, translated in table.items():
        if english in texts and translated:
            want = placeholders(english)
            if placeholders(translated) != want:
                mistakes.append(f"{language}.json: placeholders differ for {english!r}: "
                                f"{sorted(placeholders(translated))} instead of {sorted(want)}")
    return {"texts": texts, "plurals": plurals, "missing": missing, "unused": unused,
            "mistakes": mistakes}


def main(argv) -> int:
    language = next((a for a in argv if not a.startswith("-")), "tr")
    r = report(language)
    if "--missing" in argv:
        print(json.dumps({t: "" for t in r["missing"]}, ensure_ascii=False, indent=1))
        return 0
    print(f"{len(r['texts'])} texts; {language}: {len(r['missing'])} missing, "
          f"{len(r['unused'])} unused, {len(r['mistakes'])} mistakes")
    for t in r["missing"]:
        print("  missing:", repr(t), "-", r["texts"][t][0])
    for t in r["unused"]:
        print("  unused:", repr(t))
    for m in r["mistakes"]:
        print("  mistake:", m)
    return 1 if r["missing"] or r["mistakes"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
