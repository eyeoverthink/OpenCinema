import base64
import hashlib
import io
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pilot" / "tools"))
from apex_handoff import prepare, submit


@pytest.fixture
def packet(tmp_path):
    data = b"test media bytes"
    (tmp_path / "take.mp4").write_bytes(data)
    path = tmp_path / "report.json"
    path.write_text(json.dumps({"render":{"movie":"take.mp4","movie_sha256":hashlib.sha256(data).hexdigest()},
        "timing":{"speech_alignment":"unverified","source_atlas":"not-carried"}}), encoding="utf8")
    return path, data


def test_apex_requires_exact_movie_bytes(packet):
    path, data = packet
    payload, digest = prepare(path)
    assert base64.b64decode(payload["dataBase64"]) == data
    assert "independent acceptance pending" in payload["provenance"]
    (path.parent/"take.mp4").write_bytes(b"altered")
    with pytest.raises(ValueError, match="does not match"):
        prepare(path)


@pytest.mark.parametrize("base", ["https://127.0.0.1:5189", "http://example.org:5189", "http://localhost:5189/redirect", "http://u@localhost:5189", "http://localhost:5189/?x=1"])
def test_apex_rejects_nonlocal_or_ambiguous_destinations(packet, base):
    with pytest.raises(ValueError, match="local Apex"):
        submit(*prepare(packet[0]), base)


def test_apex_post_readback(packet):
    path, data = packet
    payload, digest = prepare(path)
    class MockApex:
        def __init__(self, returned):
            self.returned = returned
            self.urls = []
        def open(self, request, timeout):
            self.urls.append(request.full_url)
            if request.get_method() == "POST":
                assert json.loads(request.data) == payload
                return io.BytesIO(b'{"id":"art-abcd1234"}')
            return io.BytesIO(self.returned)
    api = MockApex(data)
    result = submit(payload, digest, "http://127.0.0.1:5189", api)
    assert result["status"] == "byte-match"
    assert api.urls == ["http://127.0.0.1:5189/api/media", "http://127.0.0.1:5189/api/media/art-abcd1234"]
    with pytest.raises(ValueError, match="different media"):
        submit(payload, digest, "http://127.0.0.1:5189", MockApex(b"wrong"))
