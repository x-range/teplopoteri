#!/usr/bin/env python3
import argparse
import zipfile
from pathlib import Path


def build(output):
    source = Path(__file__).resolve().parent / "extension"
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    files = [
        "description.xml",
        "Jobs.xcu",
        "teplopoteri_bridge.py",
        "META-INF/manifest.xml",
    ]
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in files:
            archive.write(source / name, name)
    return output


def main():
    parser = argparse.ArgumentParser(description="Сборка OXT для teplopoteri LibreOffice Calc bridge")
    parser.add_argument("--output", default="work/libreoffice/teplopoteri-bridge.oxt")
    args = parser.parse_args()
    print(build(args.output).resolve())


if __name__ == "__main__":
    main()
