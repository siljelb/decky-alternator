"""Build a Decky installation archive from an explicit list of runtime files."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

# Exclude tests, local caches, dependencies and source maps from the installable ZIP.
target = Path("out/Alternator.zip")
target.parent.mkdir(exist_ok=True)
with ZipFile(target, "w", ZIP_DEFLATED) as archive:
    files = ("plugin.json", "package.json", "main.py", "dist/index.js",
             "LICENSE", "NOTICE", "README.md", "CHANGELOG.md", "DEVELOPMENT.md",
             *sorted(Path("dist").rglob("*.svg")), *sorted(Path("backend").rglob("*.py")))
    for path in files:
        archive.write(path, f"Alternator/{path}")
print(target)
