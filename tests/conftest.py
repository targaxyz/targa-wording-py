import json
from pathlib import Path

HERE = Path(__file__).parent
DATA = HERE / "data"


def load(path):
    return json.loads((DATA / path).read_text(encoding="utf-8"))
