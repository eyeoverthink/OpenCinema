"""Coordinator negative controls for the combined native atlas and movement paths."""
import copy
import json
from pathlib import Path

import pytest

from backend.opencinema.cypher_evidence import verify_reference_render
from backend.opencinema.render.compositor import render_project_mp4
from backend.opencinema.schema import normalize_scene_language
from test_atlas_adversarial import rendered, make_bundle
from test_gait_tracks import movie as gait_movie


def save_truth(path, records):
    path.write_text("\n".join(json.dumps(x) for x in records) + "\n", encoding="utf-8")


def test_gait_only_binding_is_revalidated_before_render(gait_movie, tmp_path):
    data = normalize_scene_language(gait_movie).model_dump()
    take = data["scenes"][0]["movements"]["pi"]
    payload = json.loads(take["payload"])
    payload["doorway_guard"]["width_m"] += .001
    take["payload"] = json.dumps(payload)
    with pytest.raises(ValueError, match="guard scope altered"):
        render_project_mp4(data, exports_dir=tmp_path / "exports",
                           renders_dir=tmp_path / "renders", enable_tts=False)
    assert not (tmp_path / "exports").exists()


@pytest.mark.parametrize("bound", [True, False])
def test_render_distinguishes_source_clearance_from_new_simulation(gait_movie, tmp_path, bound):
    data = normalize_scene_language(gait_movie).model_dump()
    if not bound:
        data["scenes"][0]["movements"]["pi"]["reference_binding"] = None
    result = render_project_mp4(data, width=160, height=90, fps=25, max_duration_s=.08,
                               exports_dir=tmp_path, renders_dir=tmp_path / "renders", enable_tts=False)
    movement = result["movement_evidence"]
    entry = movement["tracks"][0]
    assert entry["source_reference_clearance"]["status"] == ("verified" if bound else "unverified")
    # PiSceneClearance17 revised: scene evidence is measured per-scene, trust-graded by
    # render-boundary revalidation. Over the full 10s span the loop-closure artifact
    # interval fails containment — jambs honestly read undetermined-nonconservative,
    # with conservative-coverage numbers carried as information only.
    scene_ev = movement["scene_clearance"]
    assert isinstance(scene_ev, dict) and "S01:pi" in scene_ev
    evaluation = scene_ev["S01:pi"]
    assert evaluation["schema_version"] == "opencinema/scene-clearance/2"
    assert evaluation["units"] == "millimeters"
    jambs = {o["object_id"]: o for o in evaluation["objects"]}
    for oid in ("jamb_l", "jamb_r"):
        assert jambs[oid]["class"] in ("undetermined-nonconservative-coverage", "envelope-overlap",
                                       "separated", "indicated-separated-unproven")
    # measured scene evidence is a distinct number class from the source reference
    # clearance — never the registry's fixed-take values
    assert "distinct from the trusted fixed-take source proof" in evaluation["scope"]
    assert movement["skeletal_playback"] == "unsupported"


@pytest.mark.parametrize("bound", [True, False])
def test_scene_measurement_numbers_independent_but_claims_need_provenance(gait_movie, tmp_path, bound):
    """Measurement is content; claims need provenance. The schema pins scene duration to the
    movement record, so a full-span render always includes the loop-closure artifact interval
    — jambs honestly read undetermined-nonconservative with identical informational numbers
    regardless of binding, while the trust grade follows render-boundary revalidation only.
    Clean-coverage trust grading is unit-pinned in test_scene_clearance.py."""
    data = normalize_scene_language(gait_movie).model_dump()
    if not bound:
        data["scenes"][0]["movements"]["pi"]["reference_binding"] = None
    result = render_project_mp4(data, width=160, height=90, fps=25, max_duration_s=.08,
                               exports_dir=tmp_path, renders_dir=tmp_path / "renders", enable_tts=False)
    evaluation = result["movement_evidence"]["scene_clearance"]["S01:pi"]
    jambs = {o["object_id"]: o for o in evaluation["objects"]}
    expected = {"jamb_l": 42.602, "jamb_r": 44.79}
    for oid, sep in expected.items():
        assert jambs[oid]["class"] == "undetermined-nonconservative-coverage"
        assert jambs[oid]["informational_separation_over_conservative_coverage_mm"] == pytest.approx(sep, abs=0.01)
        assert "NOT a scene-span separation claim" in jambs[oid]["informational_scope"]
    expected_trust = "trusted-reference" if bound else "unproven-record"
    assert evaluation["record_trust"] == expected_trust


def test_blender_cannot_silently_ignore_gait(gait_movie, tmp_path):
    data = normalize_scene_language(gait_movie).model_dump()
    with pytest.raises(ValueError, match="native OpenCinema renderer"):
        render_project_mp4(data, engine="blender", exports_dir=tmp_path / "exports",
                           renders_dir=tmp_path / "renders", enable_tts=False)


@pytest.mark.parametrize("path", ["C:/Windows/System32/cmd.exe", "C:drive-relative.txt",
                                  "\\\\server\\share\\outside.txt", "..\\outside.txt"])
def test_cross_platform_path_escape_is_rejected(tmp_path, path):
    from backend.opencinema.sandbox import PathSandbox, SandboxViolationError
    sandbox = PathSandbox({"data": tmp_path})
    with pytest.raises(SandboxViolationError):
        sandbox.resolve(path)


def test_expression_and_gait_coexist_in_native_renderer(rendered, gait_movie):
    from backend.opencinema.cypher_import import append_cypher_scene
    from backend.opencinema.gait import position_at, validate_payload
    from backend.opencinema.render.software_3d import render_frame_pil
    from backend.opencinema.schema import MovieProject
    p = copy.deepcopy(rendered["project"])
    p["scenes"] = p["scenes"][:1]
    p, _ = append_cypher_scene(p, json.dumps(make_bundle(cues_spec=[("A1",5000),("D1",5000)])), "pi")
    project = p.model_dump()
    scene = project["scenes"][-1]
    movement = copy.deepcopy(gait_movie["scenes"][0]["movements"]["pi"])
    movement["reference_binding"]["scene_id"] = scene["id"]
    scene["movements"] = {"pi": movement}
    MovieProject.model_validate(project)
    parsed = validate_payload(movement["payload"])
    for local_time, expected in [(2.0,"A1"),(7.0,"D1")]:
        truth = {}
        render_frame_pil(project, scene["start_s"] + local_time, 320, 180, ground_truth=truth)
        actor = next(x for x in truth["entities"] if x["id"] == "pi")
        assert actor["expression"] == expected
        # The sprite center includes a fixed atlas height offset; horizontal locomotion remains exact.
        pos = position_at(parsed, local_time)
        assert actor["position_m"][0] == pytest.approx(pos[0], abs=1e-6)
        assert actor["position_m"][2] == pytest.approx(pos[2], abs=1e-6)


def test_apex_dry_run_replays_reference_pixels_instead_of_trusting_report(rendered, tmp_path):
    import hashlib
    import shutil
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pilot" / "tools"))
    from apex_handoff import prepare
    digest = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
    movie, truth, proj = tmp_path / "local.mp4", tmp_path / "local.truth.jsonl", tmp_path / "local.json"
    shutil.copyfile(rendered["mp4"], movie)
    shutil.copyfile(rendered["truth"], truth)
    proj.write_text(json.dumps(rendered["project"]))
    proof = verify_reference_render(rendered["project"], movie, truth)
    report = {"timing":{"speech_alignment":"unverified","source_atlas":"not-carried"},
              "render":{"movie":movie.name,"movie_sha256":digest(movie),"project":proj.name,
                        "project_sha256":digest(proj),"truth":truth.name,"truth_sha256":digest(truth),
                        "reference_evidence":proof}}
    rp = tmp_path / "report.json"
    rp.write_text(json.dumps(report))
    payload, actual = prepare(rp)
    assert actual == digest(movie)
    assert "local full reference pixel and timing replay passed" in payload["provenance"]
    # Self-reported metrics cannot bless unchanged media, either.
    report["render"]["reference_evidence"]["pixel_verified_frames"] -= 1
    rp.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="receipt differs"):
        prepare(rp)
    report["render"]["reference_evidence"]["pixel_verified_frames"] += 1
    # Older unbound reports may remain review candidates, never verified receipts.
    legacy = copy.deepcopy(report)
    legacy["render"].pop("project_sha256")
    legacy["render"].pop("truth_sha256")
    rp.write_text(json.dumps(legacy))
    assert "legacy report" in prepare(rp)[0]["provenance"]
    records = [json.loads(line) for line in truth.read_text().splitlines()]
    target = next(r for r in records if r.get("scene_id") == rendered["project"]["scenes"][-1]["id"])
    pi = next(e for e in target["entities"] if e["id"] == "pi")
    pi["visible_pixels"] = 1
    pi["bbox_px"] = None
    save_truth(truth, records)
    report["render"]["truth_sha256"] = digest(truth)
    rp.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="(bbox_px|visible_pixels) differs"):
        prepare(rp)
