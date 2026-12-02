"""Build a submission archive, deliberately excluding runtime/private data."""
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parent
OUT = ROOT.parent / "SymbolicPlanner_v1_2.zip"
SKIP = {"data", "__pycache__", ".venv", ".git", ".pytest_cache", "node_modules"}
SOURCE_DIRS = {"planner", "web", "tests", "docs"}
TOP_FILES = {"app.py", "README.md", "package.py", "run.bat", "setup.bat", ".gitignore", "requirements.txt", "requirements-lock.txt"}
SOURCE_SUFFIXES = {".py", ".js", ".html", ".css", ".svg", ".md", ".txt"}

with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as archive:
    for path in sorted(ROOT.rglob("*")):
        relative = path.relative_to(ROOT)
        allowed = str(relative) in TOP_FILES or (relative.parts[0] in SOURCE_DIRS and path.suffix in SOURCE_SUFFIXES)
        if path.is_file() and allowed and not any(part in SKIP for part in relative.parts):
            archive.write(path, Path("SymbolicPlanner") / relative)
print(f"Created: {OUT}")
