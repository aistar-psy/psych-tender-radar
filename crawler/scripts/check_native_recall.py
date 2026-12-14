"""Measure reproducibility against the saved pre-batch snapshot, without importing any records."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from radar.native_recall import BEIJING, audit
from radar.pipeline import write_json
from radar.search_recipes import load_recipes
from scripts.recovery_report import read_snapshot


def run(batch):
    day = datetime.strptime(batch, "%Y%m%d").date().isoformat()
    before = ROOT / "data/intelligence/snapshots" / (batch + "-start") / "before.js"
    receipts = (q for file in sorted((ROOT / "data/native-search").glob("queries*.json"))
                for q in json.loads(file.read_text()))
    result = audit(ROOT, day, load_recipes()["source_sha256"], read_snapshot(before), receipts)
    dest = ROOT / "data/weekly" / batch / "native_recall.json"
    write_json(dest, result)
    return result["summary"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", default=datetime.now(BEIJING).strftime("%Y%m%d"))
    print(json.dumps(run(parser.parse_args().batch), ensure_ascii=False, indent=2))
