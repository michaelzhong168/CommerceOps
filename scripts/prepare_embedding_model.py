"""Fetch and verify pinned model assets for the CommerceOps installer."""

import argparse
import hashlib
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

REPOSITORY = "Xenova/multilingual-e5-small"
REVISION = "761b726dd34fb83930e26aab4e9ac3899aa1fa78"
FILES = {
    "model_quantized.onnx": (
        "onnx/model_quantized.onnx",
        "f80102d3f2a1229f387d3c81909990d8945513e347b0eab049f7de3c6f98c193",
    ),
    "tokenizer.json": (
        "tokenizer.json",
        "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
    ),
}


def verified(file: Path, expected: str) -> bool:
    if not file.is_file():
        return False
    with file.open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest() == expected


def prepare(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    endpoints = [os.environ.get("COMMERCEOPS_MODEL_ENDPOINT", "https://huggingface.co")]
    if endpoints[0] != "https://hf-mirror.com":
        endpoints.append("https://hf-mirror.com")
    with TemporaryDirectory(dir=directory) as staging:
        for filename, (remote, digest) in FILES.items():
            destination = directory / filename
            if verified(destination, digest):
                continue
            temporary = Path(staging) / filename
            for base in endpoints:
                url = f"{base.rstrip('/')}/{REPOSITORY}/resolve/{REVISION}/{remote}?download=true"
                result = subprocess.run(
                    [
                        "curl",
                        "-fLsS",
                        "--connect-timeout",
                        "7",
                        "--max-time",
                        "120",
                        "--output",
                        str(temporary),
                        url,
                    ],
                    check=False,
                )
                if result.returncode == 0 and verified(temporary, digest):
                    temporary.replace(destination)
                    break
            else:
                raise SystemExit(f"Unable to retrieve verified model asset {filename}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    prepare(args.destination)
