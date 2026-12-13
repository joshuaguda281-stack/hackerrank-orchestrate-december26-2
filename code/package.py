"""Stage only allowlisted files, verify bytes and check extracted-run reproducibility."""

import csv
import hashlib
import io
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from store import HEADER, ROOT, requests

FILES = """README.md .env.example requirements.txt main.py policy.py agent.py store.py
experiments.py vision.py inspect_media.py reviewer.py contract.py test_agent.py
prompts.txt regression.py package.py evaluation/main.py evaluation/traces.jsonl
evaluation/evaluation.md evaluation/usage_report.md""".split()


def check(data):
    if re.search(
        rb"AIza[\w-]{35}|-----BEGIN [A-Z ]*PRIVATE KEY-----|sk-[a-zA-Z0-9]{35,}|(?:GEMINI_API_KEY|PASSWORD)=\S+",
        data,
    ):
        raise ValueError("Possible credential; review locally")


def verify(path):
    with ZipFile(path) as z:
        assert z.testzip() is None
        for member in z.infolist():
            print(member.filename, member.file_size)
            assert member.file_size > 0
            data = z.read(member)
            if member.filename.endswith(".zip"):
                verify(io.BytesIO(data))
            else:
                check(data)


def package():
    out = ROOT / "output.csv"
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    check(out.read_bytes())
    with out.open() as f:
        rows = csv.reader(f)
        assert next(rows) == HEADER
        assert [r[0] for r in rows] == [r["case_id"] for r in requests()]
    report = (ROOT / "code/evaluation/evaluation.md").read_text()
    assert (
        report.count("**PASS**") == 500
        and digest in report
        and digest in (ROOT / "code/evaluation/usage_report.md").read_text()
    )
    with tempfile.TemporaryDirectory(dir=ROOT, prefix="verify-") as tmp:
        base = Path(tmp)
        stage = base / "submission-stage"
        target = base / "code.zip"
        with ZipFile(target, "x", ZIP_DEFLATED) as archive:
            for name in FILES:
                dst = stage / name
                dst.parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(ROOT / "code" / name, dst)
                archive.write(dst, name)
        verify(target)
        with ZipFile(target) as z:
            z.extractall(base / "code")
        (base / "dataset").symlink_to(ROOT / "dataset", target_is_directory=True)
        subprocess.run([sys.executable, "code/main.py"], cwd=base, check=True)
        assert out.read_bytes() == (base / "output.csv").read_bytes()
        print("Byte-identical CSV", digest, out.stat().st_size)
        if (ROOT / "code.zip").exists():
            raise FileExistsError("Move prior code.zip aside")
        target.rename(ROOT / "code.zip")


if __name__ == "__main__":
    if "--transcript" in sys.argv:
        with ZipFile(ROOT / "agent-trace.zip", "w", ZIP_DEFLATED) as z:
            for f in (ROOT / "agent-trace").rglob("*"):
                if (
                    f.is_file()
                    and not f.is_symlink()
                    and f.suffix in (".md", ".json", ".jsonl", ".txt")
                ):
                    check(f.read_bytes())
                    z.write(f, f.relative_to(ROOT))
            assert z.namelist()
        with ZipFile(ROOT / "chat_transcript.zip", "w", ZIP_DEFLATED) as z:
            for f in ("log.txt", "agent-trace.zip"):
                z.write(ROOT / f, f)
        verify(ROOT / "chat_transcript.zip")
    else:
        package()
