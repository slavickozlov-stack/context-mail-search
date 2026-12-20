"""Install only the selected ONNX/tokenizer/OCR files, verifying every byte."""

import argparse
import hashlib
import tempfile
from pathlib import Path
from urllib.request import urlopen

SOURCES = {
    "bge": "https://huggingface.co/Xenova/bge-m3/resolve/4de13258303883538bd53b696b452bf8099f0858/",
    "e5": "https://huggingface.co/Xenova/multilingual-e5-base/resolve/main/",
    "rank-int8": "https://huggingface.co/onnx-community/bge-reranker-v2-m3-ONNX/resolve/6f5ff65298512715a1e669753bc754d2bc8f367b/",
    "ocr": "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/main/",
}
DIGESTS = {
    "bge/model.onnx": "0826f8c1ab9edf1801db86c61919d4d108e8bfc0b809ec823ad366882ff0b77d",
    "bge/tokenizer.json": "6710678b12670bc442b99edc952c4d996ae309a7020c1fa0096dd245c2faf790",
    "e5/model.onnx": "df7a9a29309e3ad491e1783adf8baee710262cc06079c7cbab63c630277fac94",
    "e5/tokenizer.json": "62c24cdc13d4c9952d63718d6c9fa4c287974249e16b7ade6d5a85e7bbb75626",
    "rank-int8/model.onnx": "912fc1215c2dbff6499700534bd8d31253af01573861abbfc43afd1fab6cce5d",
    "rank-int8/tokenizer.json": "8bf8afbfd11306bd872018c53bfdf2e160a56f8edbcf49933324404791c148d3",
    "ocr/eng.traineddata": "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2",
    "ocr/rus.traineddata": "e16e5e036cce1d9ec2b00063cf8b54472625b9e14d893a169e2b0dedeb4df225",
}


def verify(path, expected):
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != expected:
            raise ValueError(f"{path}: несовпадение SHA-256. Файл не будет заменён.")


def install(root, key, check=False):
    for name, digest in DIGESTS.items():
        group, filename = name.split("/")
        if group != key:
            continue
        target = root / name
        if target.exists() or check:
            verify(target, digest)
        else:
            url = SOURCES[key] + (
                "onnx/model_quantized.onnx" if filename == "model.onnx" else filename
            )
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
                partial = Path(tmp) / filename
                with urlopen(url, timeout=120) as response, partial.open("wb") as stream:
                    while block := response.read(1024**2):
                        stream.write(block)
                        if stream.tell() > 650_000_000:
                            raise ValueError("Превышен размер файла")
                verify(partial, digest)
                partial.replace(target)
        print(f"OK {target}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("models", nargs="+", choices=list(SOURCES))
    parser.add_argument("--root", type=Path, default=Path(".models"))
    parser.add_argument("--check", action="store_true", help="Проверить файлы без сети")
    args = parser.parse_args()
    for model in args.models:
        install(args.root, model, args.check)
