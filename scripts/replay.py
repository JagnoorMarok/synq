import argparse
import json
import os
import sys
from pathlib import Path

import httpx

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.config import load_env

_FEED_ENV_MAP = {
    "alder_feed": "ALDER_FEED_TOKEN",
    "birch_feed": "BIRCH_FEED_TOKEN",
}


def replay_file(base_url: str, file_path: Path) -> None:
    load_env()
    tokens: dict[str, str] = {}
    for feed_name, env_var in _FEED_ENV_MAP.items():
        val = os.getenv(env_var)
        if not val:
            raise RuntimeError(f"Missing environment variable for feed '{feed_name}': {env_var}")
        tokens[feed_name] = val

    endpoint = f"{base_url.rstrip('/')}/events"
    with httpx.Client(timeout=30.0) as client:
        with file_path.open("r", encoding="utf-8") as fh:
            for line_num, raw_line in enumerate(fh, start=1):
                line = raw_line.strip()
                if not line:
                    continue
                record = json.loads(line)
                feed = record["feed"]
                event = record["event"]
                token = tokens.get(feed)
                if not token:
                    raise RuntimeError(f"Unknown feed '{feed}' on line {line_num}")

                resp = client.post(
                    endpoint,
                    json=event,
                    headers={"Authorization": f"Bearer {token}"},
                )
                print(
                    f"line={line_num} feed={feed} event_id={event.get('event_id')} "
                    f"status={resp.status_code} body={resp.text}"
                )


def main() -> None:
    parser = argparse.ArgumentParser(description="Replay JSONL events to POST /events")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--file", default="fixtures/events.jsonl")
    args = parser.parse_args()
    replay_file(args.base_url, Path(args.file))


if __name__ == "__main__":
    main()
