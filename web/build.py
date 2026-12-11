"""
Builds dist/log-lens.html: one self-contained file with the styles, the worker (parser + analyzer + worker) and the
page script (shared helpers + app) inlined. Run from anywhere: python web/build.py
"""

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent
SRC = ROOT / "src"
DIST = ROOT / "dist"


def read(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8")


def main() -> int:
    worker = "\n".join(read(name) for name in ("parser.js", "analyze.js", "worker.js"))
    app = read("shared.js") + "\n" + read("app.js")
    for name, code in (("worker", worker), ("app", app)):
        if "</script" in code.lower():
            print(f"error: the {name} code contains '</script', which would end the inline script early")
            return 1
    html = read("index.html")
    for marker, code in (("/*__CSS__*/", read("styles.css")), ("/*__WORKER__*/", worker), ("/*__APP__*/", app)):
        if html.count(marker) != 1:
            print(f"error: marker {marker} must appear exactly once in index.html")
            return 1
        html = html.replace(marker, code)
    DIST.mkdir(exist_ok=True)
    out = DIST / "log-lens.html"
    out.write_text(html, encoding="utf-8", newline="\n")
    print(f"wrote {out} ({out.stat().st_size / 1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
