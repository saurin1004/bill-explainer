"""Command line entry point."""

from __future__ import annotations

import argparse

from . import evaluate


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="bill-explainer")
    sub = parser.add_subparsers(dest="command", required=True)
    ev = sub.add_parser("eval-checks", help="score checks on the synthetic corpus")
    ev.add_argument("--clean", type=int, default=200)
    ev.add_argument("--per-kind", type=int, default=200)
    args = parser.parse_args(argv)
    if args.command == "eval-checks":
        print(evaluate.main(n_clean=args.clean, n_per_kind=args.per_kind))


if __name__ == "__main__":
    main()
