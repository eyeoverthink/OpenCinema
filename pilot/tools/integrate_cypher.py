"""Exercise the real native REST handlers and stdio MCP import paths on a disposable database.
Use authorized local fixture files. The outputs are local; no paid calls.
"""
import argparse
import json
import os
import subprocess
import sys
from fractions import Fraction
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from opencinema.cypher_contract import validate_source


def main():
    p = argparse.ArgumentParser()
    p.add_argument("project", type=Path)
    p.add_argument("bundle", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--render", action="store_true")
    a = p.parse_args()
    out = a.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    # Never touch the actual project database or the production server token.
    os.environ["OPENCINEMA_DATA_DIR"] = str(out / "data")
    os.environ["OPENCINEMA_DB_PATH"] = str(out / "data" / "trial.db")
    os.environ["OPENCINEMA_EXPORTS_DIR"] = str(out)
    from main import api_parse_scene, api_import_cypher, api_get_project, api_render_mp4, RenderRequest
    original = json.loads(a.project.read_bytes())
    recipe = a.bundle.read_bytes().decode("utf-8")
    parsed = validate_source(recipe)

    original_saved = api_parse_scene(original)["project"]
    original_id = original_saved["project_id"]
    imported = api_import_cypher({"project": original_saved, "actor_id": "pi", "source_json": recipe})
    new = imported["project"]
    new_id = new["project_id"]
    assert new_id != original_id
    assert api_get_project(original_id)["project"] == original_saved
    assert api_get_project(new_id)["project"] == new
    binding = new["scenes"][-1]["expressions"]["pi"]["reference_binding"]
    assert binding["source_sha256"] == sha256(recipe.encode()).hexdigest()
    assert binding["source_json"] == recipe
    assert binding["trusted_reference"] == parsed["trusted_reference"]
    assert imported["timing"]["trusted_reference"] == parsed["trusted_reference"]
    assert new["scenes"][-1]["voice_wav"] is None
    broken = json.loads(recipe)
    broken["sprite_manifest"]["cells"]["A1"]["label"] = "wrong expression"
    try:
        api_import_cypher({"project": original_saved, "actor_id": "pi", "source_json": json.dumps(broken)})
    except ValueError:
        pass
    else:
        raise AssertionError("Bad semantic mapping accepted.")
    request = {"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"opencinema_import_cypher",
               "arguments":{"project_id":original_id,"actor_id":"pi","source_json":recipe}}}
    proc = subprocess.run([sys.executable,str(ROOT/"backend/mcp_server.py")],
                          input=json.dumps(request)+"\n",text=True,capture_output=True,timeout=60,check=True)
    rpc = json.loads(proc.stdout.strip())
    result = rpc["result"]
    assert not result.get("isError"), result
    tool_result = json.loads(result["content"][0]["text"])
    assert tool_result["timing"] == imported["timing"]
    mcp_project = api_get_project(tool_result["project_id"])["project"]
    assert mcp_project["scenes"][-1]["expressions"]["pi"]["cypher"] == parsed["cypher"]
    assert api_get_project(original_id)["project"] == original_saved
    (out / "native-project.json").write_text(json.dumps(new, indent=2), encoding="utf-8")
    (out / "import-response.json").write_text(json.dumps(imported), encoding="utf-8")
    (out / "original-project.json").write_text(json.dumps(original_saved), encoding="utf-8")
    report = {"rest_handlers_in_process": "passed", "stdio_mcp_subprocess": "passed", "live_http": "not tested",
              "original_unchanged": True, "bad_semantic_mapping": "rejected",
              "new_project_id": new_id, "mcp_project_id": tool_result["project_id"],
              "timing": imported["timing"]}
    if a.render:
        delivery = api_render_mp4(new_id, RenderRequest(width=320,height=180,max_duration_s=new["total_duration_s"],
             enable_tts=False,ground_truth=True))["render"]
        evidence = delivery.get("reference_evidence", {})
        if evidence.get("status") != "complete-reference-pixel-coverage":
            raise ValueError(f"Reference preview unverified: {evidence.get('reason', 'missing receipt')}")
        movie = out / delivery["filename"]
        truth_path = out / Path(delivery["ground_truth_url"]).name
        probe = json.loads(subprocess.check_output(["ffprobe","-v","error","-select_streams","v:0",
            "-show_streams","-show_frames","-show_entries",
            "stream=avg_frame_rate,time_base,duration:frame=best_effort_timestamp","-of","json",str(movie)]))
        stream = probe["streams"][0]
        frames = probe["frames"]
        fps = new["fps"]
        assert Fraction(stream["avg_frame_rate"]) == fps
        assert len(frames) == delivery["frames"]
        assert all(Fraction(f["best_effort_timestamp"]) * Fraction(stream["time_base"]) == Fraction(i,fps)
                   for i,f in enumerate(frames))
        truth = [json.loads(line) for line in truth_path.read_text(encoding="utf8").splitlines()]
        records = [x for x in truth if "frame_index" in x or "entities" in x]
        assert len(records) == len(frames), (len(records), len(frames))
        start_ms = imported["timing"]["scene_start_ms"]
        exact = 0
        visible = 0
        for i, frame in enumerate(records):
            t = Fraction(i*1000, fps) - start_ms
            if not 0 <= t < parsed["duration_ms"]:
                continue
            expected = next(c["cellId"] for c in parsed["cues"]
                            if c["startMs"] <= t < c["startMs"]+c["durationMs"])
            pi = next(x for x in frame["entities"] if x["id"] == "pi")
            assert pi["expression"] == expected, (i,t,pi["expression"],expected)
            exact += 1
            visible += pi["visible_pixels"] > 0
        assert exact > 0 and visible == exact
        report["render"] = {"movie": movie.name, "truth": truth_path.name,
                            "truth_sha256": sha256(truth_path.read_bytes()).hexdigest(),
                            "project": "native-project.json",
                            "project_sha256": sha256((out / "native-project.json").read_bytes()).hexdigest(),
                            "frames":len(frames),
                            "frame_pts": "exact at native fps", "duration_s": stream["duration"],
                            "reference_sample_checks":exact, "reference_visible":visible,
                            "movie_sha256":sha256(movie.read_bytes()).hexdigest(),
                            "scope": "native sampled expression selection, timing and bounded decoded pixel verification; no source-actor or phoneme claim", "reference_evidence": evidence}
    (out / "integration-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report,indent=2))


if __name__ == "__main__":
    main()
