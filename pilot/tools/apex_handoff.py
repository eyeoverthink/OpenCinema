"""Hand a locally rendered OpenCinema candidate to the existing Apex media library.

The integration report binds the intended movie bytes, not source actor identity or
independent acceptance. Default is inspection only; --send creates a local item.
"""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler


def prepare(report_path):
    path = Path(report_path)
    report = json.loads(path.read_text(encoding="utf-8"))
    render = report["render"]
    name = render["movie"]
    if not re.fullmatch(r"[a-zA-Z0-9_.-]+\.mp4", name):
        raise ValueError("Movie must be a sibling MP4 filename.")
    movie = path.parent / name
    if movie.stat().st_size > 64_000_000:
        raise ValueError("Movie exceeds Apex Library's byte limit.")
    data = movie.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != render["movie_sha256"]:
        raise ValueError("Movie does not match the local integration report.")
    if report["timing"]["speech_alignment"] != "unverified" or report["timing"]["source_atlas"] != "not-carried":
        raise ValueError("Expected a reference-only rehearsal report.")
    pixel_scope = "legacy report; independent reference-pixel receipt not carried"
    proof = render.get("reference_evidence", render.get("reference_pixel_evidence"))
    # Older integration-16 reports carried a status but no bound project/truth.
    # They remain explicitly legacy/unverified, never substitute for a replay.
    if any(k in render for k in ("project_sha256", "truth_sha256", "reference_pixel_evidence")):
        if not isinstance(proof, dict) or proof.get("status") != "complete-reference-pixel-coverage":
            raise ValueError("A complete native reference receipt is required.")
        # New strict reports bind the actual sibling project and truth bytes.
        # Re-run the verifier; a self-declared receipt cannot qualify.
        paths = {}
        for field, suffix in (("project", ".json"), ("truth", ".jsonl")):
            member = render.get(field, "")
            if not re.fullmatch(r"[a-zA-Z0-9_.-]+" + re.escape(suffix), member):
                raise ValueError("Reference project/truth must be sibling files.")
            sibling = path.parent / member
            if not sibling.is_file() or sibling.stat().st_size > 64_000_000:
                raise ValueError("Reference project/truth missing or oversized.")
            if hashlib.sha256(sibling.read_bytes()).hexdigest() != render.get(field + "_sha256"):
                raise ValueError("Reference project/truth hash mismatch.")
            paths[field] = sibling
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
        from opencinema.cypher_evidence import verify_reference_render
        measured = verify_reference_render(json.loads(paths["project"].read_bytes()), movie, paths["truth"])
        if measured != proof:
            raise ValueError("Reference pixel receipt differs from independent replay.")
        pixel_scope = "local full reference pixel and timing replay passed"
    return {"kind": "video", "surface": "opencinema", "ext": "mp4",
            "prompt": "Pi reference rehearsal / review candidate",
            "provenance": "OpenCinema local candidate; sha256=" + digest + "; " + pixel_scope + "; source atlas/audio not carried; speech alignment unverified; independent acceptance pending",
            "dataBase64": base64.b64encode(data).decode("ascii")}, digest


COMMERCIAL_CHECKS = {"widescreen_mp4_with_audio", "duration_12_to_20_seconds", "frame_and_audio_timing",
                     "audible_track", "visible_host_and_speech", "visible_product", "brand_and_offer",
                     "usable_call_to_action"}


def prepare_commercial(receipt_path):
    """Validate local product and examiner bindings before any local library action.

    Hash agreement is consistency, not independent acceptance or identity provenance.
    """
    path = Path(receipt_path)
    receipt = json.loads(path.read_bytes())
    if (receipt.get("schema") not in ("pi-commercial-production/1","pi-commercial-production/2") or
        receipt.get("status") != "local-technical-pass-review-pending" or receipt.get("simulation") is not True):
        raise ValueError("Expected a simulated commercial review candidate.")
    manifest = receipt["asset_manifest"]
    required = {"commercial-r3.mp4", "commercial-r3.json", "commercial-r3.srt", "commercial-r3.truth.jsonl",
                "recipe.json", "exam-r3.json", "tool-recipe.json", "component.json"}
    if not required <= manifest.keys():
        raise ValueError("Incomplete production manifest.")
    for name in required:
        f = path.parent / name
        if not f.is_file() or f.stat().st_size > 64_000_000:
            raise ValueError(f"Missing or oversized commercial asset: {name}")
        if hashlib.sha256(f.read_bytes()).hexdigest() != manifest[name]:
            raise ValueError(f"Commercial asset hash mismatch: {name}")
    exam = json.loads((path.parent / "exam-r3.json").read_bytes())
    checks = exam.get("checks", {})
    if (exam.get("verdict") != "pass" or set(checks) != COMMERCIAL_CHECKS or
        any(v is not True for v in checks.values()) or receipt.get("exam_total") != 8 or receipt.get("exam_passes") != 8):
        raise ValueError("Commercial examination incomplete or failed.")
    for key, name in (("movie_sha256", "commercial-r3.mp4"), ("project_sha256", "commercial-r3.json"),
                      ("truth_sha256", "commercial-r3.truth.jsonl")):
        if exam.get(key) != manifest[name]:
            raise ValueError("Commercial examination binding mismatch.")
    timing = receipt.get("timing", {})
    if timing.get("frame_pts_exact") is not True or timing.get("both_start_at_zero") is not True:
        raise ValueError("Commercial timing gate did not pass.")
    from run_commercial import verify_container
    movie = path.parent / "commercial-r3.mp4"
    project = json.loads((path.parent / "commercial-r3.json").read_bytes())
    measured = verify_container(movie, project)
    if measured != timing:
        raise ValueError("Commercial timing receipt differs from actual media.")
    recipe = json.loads((path.parent / "recipe.json").read_bytes())
    new = recipe.get("schema") == "pi-commercial-brief/2"
    if new != (receipt.get("schema") == "pi-commercial-production/2") or new != any(o.get("id","").startswith("product-") for o in project.get("objects",[])):
        raise ValueError("Product receipt, recipe and editable project version disagree.")
    if new:
        from examine import examine
        if examine(path.parent,3,recipe)!=exam:
            raise ValueError("Product examination receipt differs from native replay.")
    data = movie.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != manifest["commercial-r3.mp4"]:
        raise ValueError("Commercial movie changed during validation.")
    return {"kind": "video", "surface": "opencinema", "ext": "mp4",
            "prompt": "Pi commercial / simulated client / review candidate",
            "provenance": "OpenCinema simulated commercial; sha256=" + digest + ("; native 9-frame product examination replay passed" if new else "; legacy receipt consistency and container timing only") + "; independent acceptance pending; no commercial promotion",
            "dataBase64": base64.b64encode(data).decode("ascii")}, digest


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("Apex Library must not redirect the upload.")


def submit(payload, digest, base, opener=None):
    u = urlsplit(base)
    if (u.scheme != "http" or u.hostname not in ("127.0.0.1", "localhost") or
            u.username or u.password or u.path not in ("", "/") or u.query or u.fragment or not u.port):
        raise ValueError("Specify the local Apex companion HTTP origin and port.")
    origin = f"http://{u.hostname}:{u.port}"
    opener = opener or build_opener(ProxyHandler({}), NoRedirect())
    req = Request(origin + "/api/media", data=json.dumps(payload).encode(),
                  headers={"Content-Type": "application/json"}, method="POST")
    with opener.open(req, timeout=30) as response:
        meta = json.load(response)
    item_id = meta.get("id", "")
    if not re.fullmatch(r"art-[a-z0-9]+", item_id):
        raise ValueError("Apex did not return a valid Library ID.")
    item_url = origin + "/api/media/" + item_id
    with opener.open(Request(item_url), timeout=30) as response:
        data = response.read(64_000_001)
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("Apex returned different media bytes; inspect the created item before retrying.")
    return {"id": item_id, "url": item_url, "sha256": digest, "status": "byte-match", "scope": "local review candidate"}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("report", type=Path)
    p.add_argument("--apex", default="http://127.0.0.1:5189")
    p.add_argument("--send", action="store_true")
    p.add_argument("--commercial", action="store_true", help="Validate a commercial production receipt instead of a Cypher rehearsal report.")
    a = p.parse_args()
    payload, digest = (prepare_commercial if a.commercial else prepare)(a.report)
    if a.send:
        result = submit(payload, digest, a.apex)
    else:
        result = {"sha256": digest, "status": "ready-local-only", "uploaded": False, "scope": payload["provenance"]}
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
