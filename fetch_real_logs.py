import urllib.request
from pathlib import Path

MIRRORS = [
    "https://cdn.jsdelivr.net/gh/logpai/loghub@master/OpenStack/OpenStack_2k.log",
    "https://raw.githubusercontent.com/logpai/loghub/master/OpenStack/OpenStack_2k.log",
]
OUT_FILE = Path("raw_operations.log")


def main():
    for url in MIRRORS:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=15) as res:
                text = res.read().decode("utf-8", errors="replace")
            OUT_FILE.write_text(text, encoding="utf-8")
            print(f"Downloaded {len(text.splitlines())} lines -> {OUT_FILE}")
            return
        except Exception as err:
            print(f"Failed ({url}): {err}")
    raise SystemExit("Could not download dataset from any mirror.")


if __name__ == "__main__":
    main()
