"""Extract studio inline script and syntax-check it with node --check."""
import re
import subprocess
import sys
import tempfile
from pathlib import Path

html = (Path(__file__).resolve().parent.parent / "studio" / "index.html").read_text()
scripts = re.findall(r"<script>(.*?)</script>", html, re.S)
if not scripts:
    sys.exit("no inline script found")
with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
    f.write("\n".join(scripts))
    path = f.name
result = subprocess.run(["node", "--check", path])
sys.exit(result.returncode)
