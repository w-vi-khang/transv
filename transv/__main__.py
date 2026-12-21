"""python -m transv [--port 8765] [--no-browser]"""
import argparse
import os
import threading
import webbrowser

import uvicorn


def main() -> None:
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    parser = argparse.ArgumentParser(prog="transv")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    url = f"http://{args.host}:{args.port}/"
    if not args.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    print(f"TransV đang chạy tại {url}  (Ctrl+C để dừng)")
    uvicorn.run("transv.server:app", host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
