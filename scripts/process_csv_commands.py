import sys
import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.single_command_pipeline import run_single_command_pipeline

def process_csv(file_path: str):
    path = Path(file_path)
    if not path.exists():
        print(f"File not found: {file_path}")
        return

    with open(path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for i, row in enumerate(reader):
            command = row.get("Command", "")
            if not command:
                continue
            
            print(f"Processing Row {i+1}: {command[:50]}...")
            bucket, data = run_single_command_pipeline(command)
            print(f"  -> Bucket: {bucket}")
            print(f"  -> Data: {data}")
            print("-" * 40)

if __name__ == "__main__":
    if len(sys.argv) > 1:
        csv_file = sys.argv[1]
    else:
        csv_file = str(ROOT / "legacy" / "data" / "single_command.csv")
    
    process_csv(csv_file)
