import argparse
import sys
import json
from pathlib import Path

# Add project root to sys.path
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.pipeline import run_pipeline_for_file
from app.single_command_pipeline import run_single_command_pipeline
from scripts.process_csv_commands import process_csv


def main():
    parser = argparse.ArgumentParser(description="OpOrd to JSON Converter CLI")
    subparsers = parser.add_subparsers(dest="command", help="Available subcommands")

    # OPORD parser
    opord_parser = subparsers.add_parser("opord", help="Process a full OPORD document")
    opord_parser.add_argument(
        "file_path",
        help="Path to the OPORD file (.txt or .docx) or example folder name"
    )

    # Single command parser
    single_parser = subparsers.add_parser("single", help="Process single sentence-level commands")
    single_parser.add_argument(
        "--text",
        help="Run the pipeline for a single raw command text directly"
    )
    single_parser.add_argument(
        "--interactive", "-i",
        action="store_true",
        help="Run interactive mode where you can input commands one after another"
    )
    single_parser.add_argument(
        "--csv",
        help="Process a batch of commands from a CSV file. If not provided, defaults to legacy/data/single_command.csv"
    )

    args = parser.parse_args()

    if args.command == "opord":
        print(f"Running full OPORD pipeline for: {args.file_path}")
        try:
            run_pipeline_for_file(args.file_path)
        except Exception as e:
            print(f"Error: {e}")
            sys.exit(1)

    elif args.command == "single":
        if args.interactive:
            print("Entering interactive mode for single commands. Type 'exit' or 'quit' to exit.")
            while True:
                try:
                    cmd = input("\nEnter command: ").strip()
                    if cmd.lower() in ["exit", "quit"]:
                        print("Exiting interactive mode.")
                        break
                    if not cmd:
                        continue
                    
                    bucket, extracted = run_single_command_pipeline(cmd)
                    print(f"\nClassification (Bucket): {bucket}")
                    print("Extracted JSON:")
                    print(json.dumps(extracted, indent=2, ensure_ascii=False))
                except KeyboardInterrupt:
                    print("\nExiting interactive mode.")
                    break
                except Exception as e:
                    print(f"Error processing command: {e}")
        elif args.text:
            print(f"Processing command text: {args.text}")
            try:
                bucket, extracted = run_single_command_pipeline(args.text)
                print(f"Classification (Bucket): {bucket}")
                print("Extracted JSON:")
                print(json.dumps(extracted, indent=2, ensure_ascii=False))
            except Exception as e:
                print(f"Error: {e}")
                sys.exit(1)
        else:
            # Default to CSV processing
            csv_path = args.csv if args.csv else "legacy/data/single_command.csv"
            print(f"Processing CSV file: {csv_path}")
            try:
                process_csv(csv_path)
            except Exception as e:
                print(f"Error: {e}")
                sys.exit(1)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()

