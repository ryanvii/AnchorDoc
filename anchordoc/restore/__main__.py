"""Local conversion entry point."""

import argparse

from . import restore_pdf


def main():
    parser = argparse.ArgumentParser(
        description="Rebuild a digital PDF as editable Word and source-linked JSON."
    )
    parser.add_argument("pdf")
    parser.add_argument("output", help="New output directory")
    args = parser.parse_args()
    try:
        result = restore_pdf(args.pdf, args.output)
    except (ValueError, RuntimeError, OSError, ImportError) as error:
        parser.exit(1, f"Restore failed: {error}\n")
    print(f"{result['pages']} pages, {result['tables']} tables, {len(result['warnings'])} warnings")


if __name__ == "__main__":
    main()
