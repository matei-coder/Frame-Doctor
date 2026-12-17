"""FrameDoctor command-line interface."""

import argparse
from pathlib import Path

from framedoctor.analysis import DecisionSettings, compare_runs
from framedoctor.demo import generate_demo
from framedoctor.ingest import UNITS_TO_MS, FrameMapping, import_run, load_dataset
from framedoctor.report import write_report


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="framedoctor", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    generate = commands.add_parser("generate", help="generate the synthetic dataset")
    generate.add_argument("dataset", type=Path)
    generate.add_argument("--seed", type=int, default=42)

    compare = commands.add_parser("compare", help="compare two builds or two drivers")
    compare.add_argument("dataset", type=Path)
    compare.add_argument("--axis", choices=("build_id", "driver"), default="build_id")
    compare.add_argument("--baseline", required=True)
    compare.add_argument("--candidate", required=True)
    compare.add_argument("--output", type=Path, default=Path("artifacts"))
    compare.add_argument("--min-runs", type=int, default=DecisionSettings.min_runs)
    compare.add_argument("--min-frames", type=int, default=DecisionSettings.min_frames)
    compare.add_argument(
        "--threshold-pct", type=float, default=DecisionSettings.threshold_pct
    )
    compare.add_argument(
        "--bootstrap-seed", type=int, default=DecisionSettings.bootstrap_seed
    )

    external = commands.add_parser(
        "import-csv", help="import a CSV with explicit columns and units"
    )
    external.add_argument("dataset", type=Path)
    external.add_argument("--manifest", type=Path, required=True)
    external.add_argument("--csv", type=Path, required=True)
    external.add_argument("--index-column", required=True)
    external.add_argument("--elapsed-column", required=True)
    external.add_argument("--duration-column", required=True)
    external.add_argument("--elapsed-unit", choices=UNITS_TO_MS, required=True)
    external.add_argument("--duration-unit", choices=UNITS_TO_MS, required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = make_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "generate":
            generate_demo(args.dataset, args.seed)
            print(f"Synthetic dataset written to {args.dataset}")
        elif args.command == "compare":
            settings = DecisionSettings(
                args.min_runs, args.min_frames, args.threshold_pct, args.bootstrap_seed
            )
            report = compare_runs(
                load_dataset(args.dataset),
                args.baseline,
                args.candidate,
                args.axis,
                settings,
            )
            write_report(args.output, report)
            for comparison in report["comparisons"]:
                config = comparison["configuration"]
                print(
                    f"{config['gpu']} ({config['source_type']}): {comparison['decision']}"
                )
            print(f"Reports written to {args.output}")
        else:
            mapping = FrameMapping(
                args.index_column,
                args.elapsed_column,
                args.duration_column,
                args.elapsed_unit,
                args.duration_unit,
            )
            destination = import_run(args.dataset, args.manifest, args.csv, mapping)
            print(f"Imported run into {destination}")
    except (OSError, ValueError) as exc:
        parser.exit(2, f"framedoctor: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
