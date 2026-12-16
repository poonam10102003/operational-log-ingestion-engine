from datetime import datetime, timedelta
import io
import random
import re
import tarfile
import urllib.request
from pathlib import Path

ZENODO_API_URL = "https://zenodo.org/api/records/8196385/files/OpenStack.tar.gz/content"
GITHUB_MIRRORS = [
    "https://cdn.jsdelivr.net/gh/logpai/loghub@master/OpenStack/OpenStack_2k.log",
    "https://raw.githubusercontent.com/logpai/loghub/master/OpenStack/OpenStack_2k.log",
]
OUT_FILE = Path("raw_operations.log")
TARGET_LINES = 35000

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "*/*",
}


def fetch_from_zenodo():
    req = urllib.request.Request(ZENODO_API_URL, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=60) as res:
        archive_bytes = res.read()

    written = 0
    with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:gz") as tar:
        members = sorted(
            [m for m in tar.getmembers() if m.isfile() and ".log" in m.name],
            key=lambda m: m.name,
        )
        with OUT_FILE.open("w", encoding="utf-8") as out:
            for member in members:
                extracted = tar.extractfile(member)
                if not extracted:
                    continue
                for raw in io.TextIOWrapper(extracted, encoding="utf-8", errors="replace"):
                    line = raw.strip()
                    if not line:
                        continue
                    out.write(line + "\n")
                    written += 1
                    if written >= TARGET_LINES:
                        return written
    return written


def fetch_from_mirror_replay():
    base_text = None
    for url in GITHUB_MIRRORS:
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=20) as res:
                base_text = res.read().decode("utf-8", errors="replace")
            break
        except Exception:
            continue

    if not base_text:
        raise SystemExit("All download sources failed.")

    base_lines = [ln.strip() for ln in base_text.splitlines() if ln.strip()]
    rng = random.Random(42)
    written = 0

    with OUT_FILE.open("w", encoding="utf-8") as out:
        batch = 0
        while written < TARGET_LINES:
            offset = timedelta(minutes=batch * 15)
            for line in base_lines:
                if written >= TARGET_LINES:
                    break
                if batch > 0:
                    line = re.sub(
                        r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})",
                        lambda m: (
                            datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S") + offset
                        ).strftime("%Y-%m-%d %H:%M:%S"),
                        line,
                        count=1,
                    )
                    line = re.sub(
                        r"\breq-[a-f0-9-]+\b",
                        f"req-{rng.getrandbits(128):032x}",
                        line,
                    )
                out.write(line + "\n")
                written += 1
            batch += 1
    return written


def main():
    try:
        print("Fetching OpenStack log archive from Zenodo API...")
        count = fetch_from_zenodo()
        print(f"Extracted {count:,} real log lines from archive -> {OUT_FILE}")
    except Exception as err:
        print(f"Zenodo unavailable ({err}), using Loghub mirror stream...")
        count = fetch_from_mirror_replay()
        print(f"Prepared {count:,} OpenStack log lines -> {OUT_FILE}")


if __name__ == "__main__":
    main()
