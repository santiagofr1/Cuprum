"""The frontend's copy of the OpenAPI (frontend/openapi.json, from which its API types are generated) is what the server
publishes. CUPRUM_UPDATE_OPENAPI=1 writes it again."""
import json
import os
from pathlib import Path

import pytest

from cuprum.api.http import create_app
from cuprum.session import Session

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"


@pytest.mark.skipif(not FRONTEND.is_dir(), reason="no frontend/ here")
def test_openapi_is_committed():
    spec = json.loads(json.dumps(create_app(Session(), "x" * 16, 0).openapi()))
    spec["info"]["version"] = "0"                      # a release does not change the types
    text = json.dumps(spec, indent=2, sort_keys=True) + "\n"
    file = FRONTEND / "openapi.json"
    if os.environ.get("CUPRUM_UPDATE_OPENAPI") == "1":
        file.write_text(text, encoding="utf-8")
    assert file.is_file() and file.read_text(encoding="utf-8") == text, (
        "frontend/openapi.json is out of date: CUPRUM_UPDATE_OPENAPI=1 python -m pytest tests/test_frontend.py, "
        "then npm run gen:api in frontend/")
