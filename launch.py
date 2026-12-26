"""Local-only convenience launcher."""

import time
import webbrowser
from threading import Thread
from urllib.request import urlopen

import uvicorn


def open_when_ready():
    for _ in range(50):
        try:
            with urlopen("http://127.0.0.1:8000/health", timeout=1) as r:
                if r.status == 200:
                    webbrowser.open("http://127.0.0.1:8000/")
                    return
        except OSError:
            time.sleep(0.25)


if __name__ == "__main__":
    Thread(target=open_when_ready, daemon=True).start()
    uvicorn.run("main:app", host="127.0.0.1", port=8000)
