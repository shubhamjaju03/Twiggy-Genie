"""Create a Cloudflare Pages upload using only public assets and Worker code."""
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parent
PUBLIC = ("static/map.js", "static/locations.json", "static/app.js", "static/food.jpg", "static/mark.svg", "static/style.css", "_worker.js")

if __name__ == "__main__":
    with ZipFile(ROOT / "pages.zip", "w", ZIP_DEFLATED) as archive:
        archive.write(ROOT / "static/index.html", "index.html")
        for name in PUBLIC:
            archive.write(ROOT / name, name)
    with ZipFile(ROOT / "pages.zip") as archive:
        assert archive.testzip() is None
        print(archive.namelist())
