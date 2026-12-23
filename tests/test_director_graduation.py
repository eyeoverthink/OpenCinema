"""State-machine controls use synthetic render bytes; real render is exercised separately."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"pilot/graduation"))
import exam

@pytest.fixture
def setup(tmp_path):
    original=exam.read(ROOT/"pilot/brief-002.json")
    brief={k:original[k] for k in exam.BRIEF_FIELDS}
    run=tmp_path/"control"
    commitment=exam.init(run,brief,{k:"Examine visible film evidence" for k in exam.CRITERIA},"control")
    plan={"schema":"pi-director-plan/1","packet_sha256":exam.sha(run/"student/packet.json"),
          "direction":"Control only; no Pi authorship", "skills":[{"id":"native-camera","why":"Framing","limits":"Inspect pixels"}],
          "palette":original["palette"],"shots":[dict(s,purpose="Control",host_visible=i!=0,lens=29+i,
           target="wall",move_id="static_shot",key_intensity=6,ambient_intensity=1.2,rim_intensity=3)
           for i,s in enumerate(original["script"])]}
    return run,commitment,plan

def dummy_render(run,c,revision,monkeypatch):
    f=exam.cut(run,revision)
    exam.write(f/"render-start.json",{"decision_sha256":exam.sha(f/"decision.json")})
    for n in ("voice-takes.json","cut.json","cut.mp4","cut.srt","cut.truth.jsonl"):
        (f/n).write_bytes(b"test-only artifact")
    names=["decision.json","plan.json","recipe.json","render-start.json","voice-takes.json","cut.json",
           "cut.mp4","cut.srt","cut.truth.jsonl"]
    exam.write(f/"render.json",{"decision_sha256":exam.sha(f/"decision.json"),
                               "files":{n:exam.sha(f/n) for n in names},"timing":{"test":True}})
    monkeypatch.setattr(exam,"verify_container",lambda *a:{"test":True})
    # Synthetic journal test only: explicitly mock the new independent replay.
    monkeypatch.setattr(exam,"inspect_cut",lambda *a:{
        "every_frame_consistent":True,"co_visibility_proxy_met":True,
        "final_cta_title_hold_met":True,"scope":"synthetic test; no real media measurement"})
    # cut.json is read before calling verifier by score(). Keep it valid JSON.
    (f/"cut.json").write_bytes(b"{}")
    r=exam.read(f/"render.json"); r["files"]["cut.json"]=exam.sha(f/"cut.json")
    (f/"render.json").write_bytes(exam.canonical(r))

def review(points):
    return {"reviewer":"unit-test examiner (not independent)",
            "marks":{k:{"points":points,"evidence":"Synthetic control, no visual result"} for k in exam.CRITERIA}}

def test_packet_excludes_rubric_script_and_example(setup):
    run,c,p=setup
    student=exam.read(run/"student/packet.json")
    assert set(student["brief"])==exam.BRIEF_FIELDS
    assert "rubric" not in student and "script" not in student["brief"] and "palette" not in student["brief"]
    assert sorted(x.name for x in (run/"student").iterdir())==["packet.json","plan-contract.json"]

def test_brief_rejects_shot_plan(setup):
    run,c,p=setup
    brief=exam.read(run/"student/packet.json")["brief"]
    brief["script"]=[]
    with pytest.raises(ValueError,match="shot plan"): exam.student_packet(brief)

def test_packet_tamper(setup):
    run,c,p=setup
    (run/"student/packet.json").write_bytes(b"{}")
    with pytest.raises(ValueError,match="package changed"): exam.verify_seal(run,c)

def test_wrong_external_commitment(setup):
    run,c,p=setup
    with pytest.raises(ValueError,match="seal changed"): exam.verify_seal(run,"0"*64)

@pytest.mark.parametrize("mutation",["duplicate","unknown","missing_limits","bad_host","bad_lens","bad_move","unknown_target","wrong_packet"])
def test_plan_refusals(setup,mutation):
    run,c,p=setup
    if mutation=="duplicate": p["skills"]*=2
    elif mutation=="unknown": p["skills"][0]["id"]="made-up"
    elif mutation=="missing_limits": p["skills"][0]["limits"]=""
    elif mutation=="bad_host": p["shots"][0]["host_visible"]="true"
    elif mutation=="bad_lens": p["shots"][0]["lens"]=99
    elif mutation=="bad_move": p["shots"][0]["move_id"]="unknown"
    elif mutation=="unknown_target": p["shots"][0]["target"]="unknown"
    else: p["packet_sha256"]="0"*64
    with pytest.raises(ValueError): exam.bind_plan(run,c,1,p)
    assert not exam.cut(run,1).exists()

def test_first_plan_once_and_checkpoint(setup):
    run,c,p=setup
    exam.bind_plan(run,c,1,p)
    with pytest.raises(FileExistsError): exam.bind_plan(run,c,1,p)
    with pytest.raises(ValueError,match="checkpoint"): exam.render(run,c,1,"0"*64)
    assert not (exam.cut(run,1)/"render-start.json").exists()
    assert exam.status(run,c)["first"]["phase"]=="decision-frozen"

def test_plan_edit_rejected(setup):
    run,c,p=setup
    exam.bind_plan(run,c,1,p)
    p["shots"][0]["lens"]=25
    (exam.cut(run,1)/"plan.json").write_bytes(exam.canonical(p))
    with pytest.raises(ValueError,match="decision changed"): exam.status(run,c)

def test_two_cut_sequence_and_control_delivery_refusal(setup,monkeypatch):
    run,c,p=setup
    exam.bind_plan(run,c,1,p)
    with pytest.raises((ValueError,FileNotFoundError)): exam.bind_plan(run,c,2,p)
    dummy_render(run,c,1,monkeypatch)
    f=exam.cut(run,1)
    with pytest.raises((ValueError,FileNotFoundError)): exam.feedback(run,c,"feedback","0"*64)
    with pytest.raises(ValueError,match="checkpoint"): exam.score(run,c,1,review(1),"0"*64)
    exam.score(run,c,1,review(1),exam.sha(f/"render.json"))
    with pytest.raises(FileExistsError): exam.score(run,c,1,review(4),exam.sha(f/"render.json"))
    exam.feedback(run,c,"Improve framing",exam.sha(f/"score.json"))
    rev=dict(deepcopy(p),feedback_sha256=exam.sha(run/"feedback.json"),first_score_sha256=exam.sha(f/"score.json"))
    with pytest.raises(ValueError,match="unchanged"): exam.bind_plan(run,c,2,rev)
    rev["shots"][0]["lens"]=25
    exam.bind_plan(run,c,2,rev)
    dummy_render(run,c,2,monkeypatch)
    exam.score(run,c,2,review(2),exam.sha(exam.cut(run,2)/"render.json"))
    result=exam.status(run,c)
    assert result["first"]["score"]==5 and result["revision"]["score"]==10 and result["score_change"]==5
    assert result["graduation"].startswith("pending")
    with pytest.raises(ValueError,match="Control rehearsal"): exam.deliver(run,c,"http://127.0.0.1:5189","0"*64)
    (exam.cut(run,2)/"cut.mp4").write_bytes(b"swapped")
    with pytest.raises(ValueError,match="artifact changed"): exam.status(run,c)

def test_marks_fail_closed():
    r=review(4)["marks"]
    r["brief_fit"]["points"]=True
    with pytest.raises(ValueError): exam.check_marks(r)
    r["brief_fit"]["points"]=5
    with pytest.raises(ValueError): exam.check_marks(r)

def test_revision_cannot_move_past_first_score(setup,monkeypatch):
    run,c,p=setup
    exam.bind_plan(run,c,1,p)
    dummy_render(run,c,1,monkeypatch)
    f=exam.cut(run,1)
    exam.score(run,c,1,review(2),exam.sha(f/"render.json"))
    exam.feedback(run,c,"Change lens",exam.sha(f/"score.json"))
    r=dict(deepcopy(p),feedback_sha256="0"*64,first_score_sha256=exam.sha(f/"score.json"))
    r["shots"][0]["lens"]=25
    with pytest.raises(ValueError,match="frozen feedback"): exam.bind_plan(run,c,2,r)
