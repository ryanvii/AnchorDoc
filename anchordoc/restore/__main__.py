"""Local conversion entry point."""

import argparse

from . import restore_pdf


def main():
    parser = argparse.ArgumentParser(
        description="Rebuild a digital PDF as editable Word and source-linked JSON."
    )
    parser.add_argument("pdf")
    parser.add_argument("output", help="New output directory")
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Check a local LibreOffice render and retry overflow with tighter spacing",
    )
    parser.add_argument(
        "--disable",
        action="append",
        default=[],
        choices=("tables", "columns", "text"),
        help="Disable one experimental recovery pass",
    )
    args = parser.parse_args()
    try:
        result = restore_pdf(
            args.pdf,
            args.output,
            features={"tables", "columns", "text"} - set(args.disable),
            verify=args.verify,
        )
    except (ValueError, RuntimeError, OSError, ImportError) as error:
        parser.exit(1, f"Restore failed: {error}\n")
    if args.verify:
        review = result["verification"]
        chosen = review[review["selected"]]
        print(
            f"LibreOffice selected {review['selected']}, {chosen['pages']} rendered pages, "
            f"{chosen['numeric_differences']} numeric differences, "
            f"{chosen['missing_or_ambiguous']} unresolved anchors"
        )
    print(f"{result['pages']} pages, {result['tables']} tables, {len(result['warnings'])} warnings")


if __name__ == "__main__":
    main()
