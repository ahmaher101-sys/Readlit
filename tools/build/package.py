"""Zip the PyInstaller folder and compile the single-file Readlit.exe launcher."""
import hashlib
import subprocess
import sys
import zipfile
from pathlib import Path

B = Path(__file__).resolve().parent
dist = B / "dist" / "Readlit"
payload = B / "payload.zip"
out = Path(sys.argv[1])

with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
    for f in sorted(dist.rglob("*")):
        if f.is_file():
            z.write(f, f.relative_to(dist).as_posix())
version = hashlib.sha256(payload.read_bytes()).hexdigest()[:12]
print(f"payload {payload.stat().st_size / 1e6:.1f} MB, version {version}")

src = (B / "Launcher.cs").read_text("utf-8").replace("@@VERSION@@", "0.2.0-" + version)
(B / "Launcher.gen.cs").write_text(src, "utf-8")
fw = Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319")
cmd = [
    str(fw / "csc.exe"), "/nologo", "/target:winexe", "/optimize+", "/platform:x64",
    f"/out:{out}", f"/win32icon:{B / 'readlit.ico'}",
    f"/resource:{payload},payload.zip",
    "/r:System.dll", "/r:System.Drawing.dll", "/r:System.Windows.Forms.dll",
    f"/r:{fw / 'System.IO.Compression.dll'}",
    str(B / "Launcher.gen.cs"),
]
r = subprocess.run(cmd, capture_output=True, text=True)
print(r.stdout, r.stderr)
if r.returncode:
    sys.exit(r.returncode)
print(f"built {out} ({out.stat().st_size / 1e6:.1f} MB)")
