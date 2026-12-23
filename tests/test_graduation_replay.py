"""Full-frame/native evidence convergence tests. No live receiver and no actual student."""
import copy
import base64
import hashlib
import io
import json
import shutil
import subprocess
import sys
import wave
from pathlib import Path
import numpy as np
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"pilot/graduation"))
import exam
from frame_replay import full_replay
from produce import render_project_mp4, asset
from opencinema.schema import normalize_scene_language


def novel(tmp_path):
    original=exam.read(ROOT/"pilot/brief-002.json")
    brief={k:original[k] for k in exam.BRIEF_FIELDS}
    brief["co_visible_seconds"]=1.5
    run=tmp_path/"graduation"
    c=exam.init(run,brief,{k:"Private criterion, no reference solution" for k in exam.CRITERIA},"graduation")
    p={"schema":"pi-director-plan/1","packet_sha256":exam.sha(run/"student/packet.json"),
       "direction":"Unit test fixture only","skills":[{"id":"acoustic-cypher","why":"Facial cue selection","limits":"Alternate voice"}],
       "palette":original["palette"],"shots":[dict(s,purpose="Calibration",host_visible=i!=1,lens=29,
         target="wall",move_id="static_shot",key_intensity=6,ambient_intensity=1.2,rim_intensity=3,action="")
         for i,s in enumerate(original["script"])]}
    return run,c,p


def test_graduation_requires_new_constraint_and_packet_exposes_only_facts(tmp_path):
    original=exam.read(ROOT/"pilot/brief-002.json")
    brief={k:original[k] for k in exam.BRIEF_FIELDS}
    with pytest.raises(ValueError,match="co-visibility"):
        exam.init(tmp_path/"missing",brief,{k:"private" for k in exam.CRITERIA},"graduation")
    run,c,p=novel(tmp_path)
    packet=exam.read(run/"student/packet.json")
    assert packet["brief"]["co_visible_seconds"]==1.5
    assert "rubric" not in packet and "script" not in packet["brief"]
    assert packet["education"]["recorded_education"][0]["status"]=="Technical checks passed"
    assert "independent promotion pending" in packet["education"]["qualification_scope"]
    assert "action" in exam.read(run/"student/plan-contract.json")["fields"]["shots"][0]
    exam.bind_plan(run,c,1,p)
    assert "co_visible_seconds" not in exam.read(exam.cut(run,1)/"recipe.json")


def test_plan_does_not_silently_insert_final_cta(tmp_path):
    run,c,p=novel(tmp_path)
    recipe=exam.plan_recipe(exam.read(run/"student/packet.json"),p,p["packet_sha256"],1)
    raw=io.BytesIO()
    with wave.open(raw,"wb") as f:
        f.setnchannels(1);f.setsampwidth(2);f.setframerate(8000);f.writeframes(b"\0\0"*36800)
    snd="data:audio/wav;base64,"+base64.b64encode(raw.getvalue()).decode()
    voices={s["id"]:{"take":{"duration":4600,"code":"D1:1000 D2:1000 D3:1000 D4:1000 A1:600","speech":{"blinks":[]}},
              "voice_wav":snd,"source":{"voice":"Test only"}} for s in p["shots"]}
    project=exam.directed_project(recipe,p,voices,asset(ROOT/"pilot/assets/pi-256.png","image/png"),1)
    assert project["scenes"][-1]["screen_title"]["action"]==""
    p["shots"][-1]["action"]=recipe["call_to_action"]
    project=exam.directed_project(recipe,p,voices,asset(ROOT/"pilot/assets/pi-256.png","image/png"),1)
    assert project["scenes"][-1]["screen_title"]["action"]==recipe["call_to_action"]


def test_reject_invalid_cta_and_label_only_revision(tmp_path):
    run,c,p=novel(tmp_path)
    bad=copy.deepcopy(p);bad["shots"][0]["action"]="Buy now"
    with pytest.raises(ValueError,match="customer CTA"):exam.bind_plan(run,c,1,bad)
    changed=copy.deepcopy(p);changed["shots"][0]["purpose"]="Renamed intention"
    assert exam.direction_content(p)==exam.direction_content(changed)
    changed["shots"][0]["lens"]+=1
    assert exam.direction_content(p)!=exam.direction_content(changed)


def test_full_frame_replay_catches_single_unsampled_substitution(tmp_path):
    if not shutil.which("ffmpeg"):pytest.skip("FFmpeg required")
    p=normalize_scene_language({"schema_version":"opencinema/v1","project_id":"replay-fixture",
       "title":"Frame replay fixture","fps":25,"characters":[{"id":"pi","name":"Pi"}],
       "objects":[{"id":"product-a","name":"Box","geometry":"box","position":[1,1,.2],"scale":[.4,.4,.4]}],
       "scenes":[{"id":"S01","duration":1.0,"world":{"environment":"gray_asset_stage"},
       "camera":{"target":"product-a","move_id":"static_shot"},"screen_title":{"brand":"Test","headline":"Box","detail":"Fixture","action":"Inspect"}}]}).model_dump(mode="json")
    render_project_mp4(p,width=320,height=180,enable_tts=False,ground_truth=True,
        exports_dir=tmp_path,renders_dir=tmp_path/"work",out_filename="clean.mp4")
    movie=tmp_path/"clean.mp4";truth=tmp_path/"clean.truth.jsonl"
    clean=full_replay(p,movie,truth,["product-a"],25,320,180)
    assert clean["decoded_frames"]==25 and clean["passed_frames"]==25
    raw=subprocess.check_output(["ffmpeg","-v","error","-i",str(movie),"-pix_fmt","rgb24","-f","rawvideo","-"])
    data=np.frombuffer(raw,dtype=np.uint8).reshape(25,180,320,3).copy()
    data[7]=255-data[7]
    tampered=tmp_path/"tamper.mp4"
    subprocess.run(["ffmpeg","-v","error","-y","-f","rawvideo","-pix_fmt","rgb24","-s","320x180",
        "-r","25","-i","-","-c:v","libx264","-pix_fmt","yuv420p",str(tampered)],input=data.tobytes(),check=True)
    measured=full_replay(p,tampered,truth,["product-a"],25,320,180)
    assert measured["decoded_frames"]==25 and measured["passed_frames"]<25
    assert 7 in [row["frame"] for row in measured["first_failed_frames"]]


def test_delivery_gate_refuses_failed_frame_or_visibility_without_receiver(tmp_path,monkeypatch):
    run,c,p=novel(tmp_path)
    f=tmp_path/"mocked-cut";f.mkdir()
    (f/"cut.mp4").write_bytes(b"synthetic test only")
    monkeypatch.setattr(exam,"verify_cut",lambda *a,**kw:f)
    def never(*a,**kw):raise AssertionError("Gate attempted live receiver")
    monkeypatch.setattr(exam,"submit",never)
    for missing in ("every_frame_consistent","co_visibility_proxy_met","final_cta_title_hold_met"):
        replay={k:True for k in ("every_frame_consistent","co_visibility_proxy_met","final_cta_title_hold_met")}
        replay[missing]=False
        (f/"score.json").write_bytes(exam.canonical({"native_replay":replay,"movie_sha256":exam.sha(f/"cut.mp4")}))
        with pytest.raises(ValueError,match="technical gate"):
            exam.deliver(run,c,"http://127.0.0.1:5189",exam.sha(f/"score.json"))
    assert not (run/"delivery-attempt.json").exists()

def test_readonly_pinned_cut_rejects_wrong_checkpoint(tmp_path):
    from frame_replay import inspect_pinned_cut
    (tmp_path/"render.json").write_text("{}")
    with pytest.raises(ValueError,match="external render checkpoint"):
        inspect_pinned_cut(tmp_path,"0"*64)
    assert sorted(x.name for x in tmp_path.iterdir())==["render.json"]
