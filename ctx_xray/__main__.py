"""ctx-xray: see where your coding agent's context window went.

Usage:
    python -m ctx_xray [SESSION.jsonl] [-o report.html] [--redact] [--open]

With no SESSION, the newest Codex or Claude Code session on this machine is used.
"""
from __future__ import annotations

import argparse
import glob
import os
import sys
import webbrowser

from .parse import parse
from .report import _fmt, build_data, render

SEARCH = [
    "~/.codex/sessions/**/*.jsonl",
    "~/.claude/projects/**/*.jsonl",
]


def latest_session() -> str:
    files = []
    for pat in SEARCH:
        files += glob.glob(os.path.expanduser(pat), recursive=True)
    if not files:
        sys.exit("No Codex or Claude Code sessions found. Pass a .jsonl path.")
    return max(files, key=os.path.getmtime)


def bar(frac: float, width: int = 28) -> str:
    filled = round(max(0.0, min(1.0, frac)) * width)
    return "█" * filled + "░" * (width - filled)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="ctx-xray", description="See where your coding agent's context window went.")
    ap.add_argument("session", nargs="?", help="Codex or Claude Code session .jsonl (default: newest on this machine)")
    ap.add_argument("-o", "--out", default="ctx-xray-report.html", help="HTML report path")
    ap.add_argument("--redact", action="store_true", help="hide file names and commands in the report")
    ap.add_argument("--open", action="store_true", help="open the report in your browser")
    a = ap.parse_args(argv)

    path = a.session or latest_session()
    s = parse(path)
    d = build_data(s, a.redact)
    k = d["kpi"]
    bold, dim, red, grn, ylw, rst = "\033[1m", "\033[2m", "\033[31m", "\033[32m", "\033[33m", "\033[0m"
    if not sys.stdout.isatty():
        bold = dim = red = grn = ylw = rst = ""

    print(f"\n{bold}ctx-xray{rst} {dim}· {s.agent} · {s.model} · {d['project']}{rst}")
    print(f"{dim}{d['title'][:90]}{rst}\n")
    if s.window:
        f = k["peak"] / s.window
        col = red if f > 0.7 else ylw if f > 0.5 else grn
        print(f"  Peak context   {col}{bar(f)}{rst} {_fmt(k['peak'])} / {_fmt(s.window)} ({f:.0%})")
    print(f"  Cached input   {grn}{bar(k['cache_rate'])}{rst} {k['cache_rate']:.1%}")
    print(f"  Model calls    {k['calls']}   ·   input processed {_fmt(k['total_in'])}")
    if k["reread"]:
        print(f"  Re-reads       {ylw}{_fmt(k['reread'])} tokens{rst} across {len(s.reads)} files")
    print(f"\n  {bold}Biggest items{rst}")
    for b in d["biggest"][:5]:
        print(f"   {_fmt(b['tokens']):>7}  {b['pct']:>5.1%}  {b['label'][:64]}")
    with open(a.out, "w", encoding="utf-8") as fh:
        fh.write(render(s, a.redact))
    print(f"\n  Report → {bold}{os.path.abspath(a.out)}{rst}\n")
    if a.open:
        webbrowser.open("file://" + os.path.abspath(a.out))


if __name__ == "__main__":
    main()
