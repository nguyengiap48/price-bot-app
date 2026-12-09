"""Xuất schema OpenAPI của API ra openapi.json (frontend sinh kiểu TypeScript từ file này).

Chạy: python scripts/export_openapi.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.api.main import create_app  # noqa: E402


def main() -> None:
    schema = create_app().openapi()
    out = ROOT / "openapi.json"
    out.write_text(json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Đã ghi {out}")


if __name__ == "__main__":
    main()
