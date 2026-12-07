"""Stage every non-ignored file for commit with personal paths removed, without touching
the working tree (safe while the factory is still writing logs).

The committed copy has the home directory replaced by "~" and session temp paths by
"<tmp>"; files on disk are left exactly as they are.
"""
import os
import re
import subprocess
from pathlib import Path

home = str(Path.home())
# "/var/" "folders" is split so this file does not rewrite its own pattern when staged.
tmp_re = re.compile(rb"/private/tmp/claude-\d+/[^\s\"'<>)]+|/var/" rb"folders/[^\s\"'<>)]+")
files = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z"],
                       capture_output=True, check=True).stdout.split(b"\0")
entries, cleaned = [], 0
for raw in filter(None, files):
    path = raw.decode()
    p = Path(path)
    if not p.is_file():
        continue
    data = p.read_bytes()
    if b"\0" not in data[:8000]:  # text file
        new = data.replace(home.encode(), b"~")
        new = tmp_re.sub(b"<tmp>", new)
        if new != data:
            cleaned += 1
            data = new
    sha = subprocess.run(["git", "hash-object", "-w", "--stdin"], input=data,
                         capture_output=True, check=True).stdout.decode().strip()
    mode = "100755" if os.access(p, os.X_OK) else "100644"
    entries.append(f"{mode} {sha}\t{path}")
subprocess.run(["git", "update-index", "--add", "--index-info"], input="\n".join(entries) + "\n",
               text=True, check=True)
print(f"staged {len(entries)} files, {cleaned} cleaned of personal paths")
