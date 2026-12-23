"""Blinded director examination: frozen decisions, two cuts, honest delivery.

The journal detects edits relative to an externally retained commitment. It is
not an authentication system or OS-level secrecy boundary. Use separate operators.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import secrets
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "pilot/tools"))
sys.path.insert(0, str(ROOT / "backend"))
from product_plan import validate, stage, require, number, text
from produce import asset, expressive_cypher, render_project_mp4
from opencinema.schema import normalize_scene_language
from opencinema.cypher_contract import PI_REFERENCE_SHA256
from run_commercial import verify_container
from apex_handoff import submit
from frame_replay import full_replay
import math

SKILLS = {
    "bounded-product": {"capability": "Stage supplied box geometry and materials without inventing parts",
                        "boundary": "No inferred geometry, dimensions or physical product claims"},
    "native-camera": {"capability": "Choose target, lens and native camera movement per shot",
                      "boundary": "Framing and visibility must be examined in the rendered cut"},
    "acoustic-cypher": {"capability": "Synthesized narration with acoustic mouth cues and blinks",
                        "boundary": "Alternate synthetic voice; not phoneme-accurate or actor identity",
                        "recorded_education":"Compile and animate an expression track"},
    "voiced-production": {"capability":"Produce voiced commercial with editable native project",
                           "boundary":"Technical pass is not independent acceptance",
                           "recorded_education":"Produce a voiced commercial"},
    "revision-against-exam":{"capability":"Apply scored criticism in one separate revision",
                             "boundary":"No score rewriting or automatically earned credit",
                             "recorded_education":"Revise against an examination"},
    "screen-copy": {"capability": "Editable titles, spoken copy, final call to action",
                    "boundary": "Title alignment and small-screen legibility require examination"},
}
MOVES = ["static_shot", "dolly_in", "dolly_out", "truck_left", "truck_right"]
CRITERIA = ["brief_fit", "creative_direction", "novel_constraint", "mobile_readability", "technical_quality"]
BRIEF_FIELDS = {"id", "client", "product", "audience", "offer", "call_to_action",
                "constraint", "budget_credits", "product_plan"}

def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")

def digest(data):
    return hashlib.sha256(data).hexdigest()

def read(path):
    return json.loads(Path(path).read_bytes())

def sha(path):
    return digest(Path(path).read_bytes())

def write(path, value):
    with Path(path).open("xb") as f:
        f.write(canonical(value) + b"\n")

def code_pins():
    paths = ["pilot/graduation/exam.py", "pilot/graduation/frame_replay.py", "pilot/tools/product_plan.py", "pilot/tools/produce.py",
             "pilot/tools/voice.mjs", "pilot/tools/run_commercial.py", "pilot/tools/apex_handoff.py",
             "backend/opencinema/schema.py", "backend/opencinema/render/compositor.py",
             "backend/opencinema/render/software_3d.py", "pilot/assets/pi-256.png",
             "../deliverables/pi-director/pi-business.json", "../deliverables/pi-director/exam-r3.json",
             "../deliverables/pi-director/commercial-r3.mp4", "../integrations/PiProduction002-evidence.json"]
    return {p: sha(ROOT / p) for p in paths}

def education_record():
    base=ROOT.parent/"deliverables/pi-director"
    exam=read(base/"exam-r3.json")
    movie_hash=sha(base/"commercial-r3.mp4")
    require(exam["movie_sha256"]==movie_hash and exam["verdict"]=="pass" and
            all(v is True for v in exam["checks"].values()), "Archived commercial record mismatch")
    rows=read(base/"pi-business.json")["education"]
    require(all(r["evidence"]==movie_hash and r["status"]=="Technical checks passed" for r in rows),
            "Archived education record mismatch")
    product=read(ROOT.parent/"integrations/PiProduction002-evidence.json")
    require(all(v is True for v in product["exam_checks"].values()), "Product technical evidence mismatch")
    return {"recorded_education":rows,
            "qualification_scope":"Archived technical checks only; independent promotion pending",
            "factory_evidence":{"bounded-product":sha(ROOT.parent/"integrations/PiProduction002-evidence.json"),
                "scope":"local technical factory evidence, not a separate Academy credential"}}


def student_packet(brief):
    require(isinstance(brief,dict) and set(brief) in (BRIEF_FIELDS, BRIEF_FIELDS|{"co_visible_seconds"}),
            "Brief must not carry a script, shot plan or answer key")
    if "co_visible_seconds" in brief:
        require(number(brief["co_visible_seconds"],1,4),"Co-visibility must be 1-4 continuous seconds")
    # Validate the product geometry before any student sees the packet; these
    # placeholder fields are only for validation and are NEVER in the packet.
    check = dict({k:brief[k] for k in BRIEF_FIELDS}, schema="pi-commercial-brief/2", simulation=True,
                 palette={"background":"#223344","plinth":"#445566","accent":"#ffffff"},
                 script=[{"id": f"S0{i}", "headline": brief["product"], "detail": "validation",
                          "line":"validation"} for i in range(1,4)])
    validate(check)
    return {"schema":"pi-director-student/1","brief":brief,
            "capabilities":SKILLS,"education":education_record(),"skill_status":"Technical capabilities, not independently earned credentials",
            "engine_constraints":{"shot_slots":3,"middle_headline_contains_product_name":True,
                                  "duration_seconds":[12,20],"last_shot_min_seconds":2.5,
                                  "fps":25,"resolution":"720p","camera_moves":MOVES,
                                  "lens_mm":[25,40],"targets":["wall","pack-shot-aim"] +
                                     [p["id"] for p in brief["product_plan"]["parts"]],
                                  "voice":"local Flite alternate synthetic voice",
                                  "no_gait_or_physics_claims":True,
                                  "explicit_actions":"co_visible_seconds" in brief,
                                  "phone_proxy":"360px width; Pi bbox height >=30px; each critical part bbox width/height >=5px and visible ownership >=160 native pixels. Proxy only, inspect actual phone playback."},
            "instructions":"Select applicable capabilities and explain why and their limits before rendering. Choose your own copy, shot purposes, presenter visibility, camera and lighting. No example shot plan is supplied. Submit one first plan; after independently scored feedback submit one revision."}

def init(run, brief, rubric, label):
    run = Path(run)
    require(label in ("control", "graduation"), "Unknown examination mode")
    packet = student_packet(brief)
    if label=="graduation":
        require("co_visible_seconds" in brief,"Graduation requires the new simultaneous phone-size co-visibility constraint")
    require(isinstance(rubric, dict) and set(rubric) == set(CRITERIA) and
            all(text(v, 2000) for v in rubric.values()), "Examiner must define five criteria in advance")
    run.mkdir(parents=True)
    (run / "student").mkdir()
    (run / "examiner").mkdir()
    write(run / "student/packet.json", packet)
    # The fixed plan contract contains types and choices, not an example solution.
    contract = {"schema":"pi-director-plan/1","fields":{
        "packet_sha256":"exact SHA256 of packet.json","skills":[{"id":"capability id","why":"text","limits":"text"}],
        "direction":"creative rationale","palette":{"background":"#RRGGBB","plinth":"#RRGGBB","accent":"#RRGGBB"},
        "shots":[{"id":"S01, S02, S03 in sequence","headline":"text","detail":"text","line":"text",
                  "purpose":"text","host_visible":"boolean","lens":"number 25..40",
                  "target":"packet target","move_id":"packet movement","key_intensity":"number 2..8",
                  "ambient_intensity":"number .5..2","rim_intensity":"number 0..5"}]},
        "revision_additional_fields":{"feedback_sha256":"exact feedback file hash","first_score_sha256":"exact first score hash"},
        "note":"Score criteria and prior answer keys are not carried."}
    if packet["engine_constraints"]["explicit_actions"]:
        contract["fields"]["shots"][0]["action"]="blank or exact customer CTA; choose which shots carry it"
    write(run / "student/plan-contract.json", contract)
    private = {"rubric":rubric,"salt":secrets.token_hex(32),"mode":label,
               "packet_sha256":sha(run/"student/packet.json"),"contract_sha256":sha(run/"student/plan-contract.json"),
               "runtime":code_pins()}
    write(run / "examiner/sealed.json", private)
    commit = sha(run/"examiner/sealed.json")
    write(run / "commitment.json", {"schema":"pi-director-commitment/1","sha256":commit,
                                     "mode":label,"packet_sha256":private["packet_sha256"]})
    return commit

def verify_seal(run, commitment):
    run = Path(run)
    require(isinstance(commitment,str) and len(commitment)==64, "Supply externally retained commitment")
    require(sha(run/"examiner/sealed.json")==commitment, "Examiner seal changed")
    seal=read(run/"examiner/sealed.json")
    require(sha(run/"student/packet.json")==seal["packet_sha256"] and
            sha(run/"student/plan-contract.json")==seal["contract_sha256"], "Student package changed")
    require(code_pins()==seal["runtime"], "Pinned runtime changed; start a new exam")
    return seal

def plan_recipe(packet, plan, packet_hash, revision):
    keys={"schema","packet_sha256","skills","direction","palette","shots"}
    if revision==2:
        keys |= {"feedback_sha256","first_score_sha256"}
    require(isinstance(plan,dict) and set(plan)==keys and plan["schema"]=="pi-director-plan/1" and
            plan["packet_sha256"]==packet_hash, "Invalid or stale director plan")
    require(text(plan["direction"],2000), "Explain creative direction")
    skills=plan["skills"]
    require(isinstance(skills,list) and 1 <= len(skills) <= len(SKILLS), "Select applicable capabilities")
    seen=set()
    for s in skills:
        require(isinstance(s,dict) and set(s)=={"id","why","limits"} and s["id"] in SKILLS and
                s["id"] not in seen and text(s["why"],900) and text(s["limits"],900), "Invalid capability rationale")
        seen.add(s["id"])
    shots=plan["shots"]
    require(isinstance(shots,list) and len(shots)==3 and all(isinstance(s,dict) for s in shots) and
            [s.get("id") for s in shots]==["S01","S02","S03"], "Require three shot slots")
    fields={"id","headline","detail","line","purpose","host_visible","lens","target","move_id",
            "key_intensity","ambient_intensity","rim_intensity"}
    explicit=packet["engine_constraints"].get("explicit_actions",False)
    if explicit: fields.add("action")
    for s in shots:
        if explicit:
            require(s.get("action") in ("",packet["brief"]["call_to_action"]),"Action must be blank or exact customer CTA")
        require(set(s)==fields and text(s["purpose"],1000) and type(s["host_visible"]) is bool and
                number(s["lens"],25,40) and s["target"] in packet["engine_constraints"]["targets"] and
                s["move_id"] in MOVES and number(s["key_intensity"],2,8) and
                number(s["ambient_intensity"],.5,2) and number(s["rim_intensity"],0,5),
                "Invalid explicit shot direction")
    brief=dict({k:packet["brief"][k] for k in BRIEF_FIELDS},schema="pi-commercial-brief/2",simulation=True,palette=plan["palette"],
               script=[{k:s[k] for k in ("id","headline","detail","line")} for s in shots])
    validate(brief)
    return brief

def cut(run, revision):
    require(type(revision) is int and revision in (1,2), "Only first cut and one revision")
    return Path(run)/f"cut-{revision}"

def direction_content(plan):
    # Notes, feedback digests, and a renamed purpose alone do not constitute a revised film.
    return {"palette":plan["palette"],"shots":[{k:v for k,v in s.items() if k!="purpose"} for s in plan["shots"]]}


def bind_plan(run, commitment, revision, plan):
    verify_seal(run,commitment)
    run=Path(run)
    if revision==2:
        verify_cut(run,commitment,1,scored=True)
        feedback=verify_feedback(run)
        require(plan.get("feedback_sha256")==sha(run/"feedback.json") and
                plan.get("first_score_sha256")==sha(cut(run,1)/"score.json"), "Revision must cite the frozen feedback and first score")
        require(canonical(direction_content(plan))!=canonical(direction_content(read(cut(run,1)/"plan.json"))), "Revision unchanged")
    recipe=plan_recipe(read(run/"student/packet.json"),plan,sha(run/"student/packet.json"),revision)
    folder=cut(run,revision)
    folder.mkdir()  # Exclusive: no replacing a first attempt.
    write(folder/"plan.json",plan)
    write(folder/"recipe.json",recipe)
    write(folder/"decision.json",{"commitment":commitment,"revision":revision,"plan_sha256":sha(folder/"plan.json"),
                                   "recipe_sha256":sha(folder/"recipe.json")})

def validate_plan_binding(run, commitment, revision):
    verify_seal(run,commitment)
    folder=cut(run,revision)
    record=read(folder/"decision.json")
    require(record=={"commitment":commitment,"revision":revision,"plan_sha256":sha(folder/"plan.json"),
                    "recipe_sha256":sha(folder/"recipe.json")}, "Frozen decision changed")
    plan=read(folder/"plan.json")
    require(plan_recipe(read(Path(run)/"student/packet.json"),plan,sha(Path(run)/"student/packet.json"),revision)==
            read(folder/"recipe.json"), "Recipe diverges from frozen plan")
    if revision==2:
        verify_cut(run,commitment,1,scored=True)
        verify_feedback(run)
        require(plan["feedback_sha256"]==sha(Path(run)/"feedback.json") and
                plan["first_score_sha256"]==sha(cut(run,1)/"score.json"), "First evaluation or feedback changed")
    return folder

def directed_project(recipe, plan, voices, atlas, revision):
    project=stage(recipe,voices,atlas,revision).model_dump(mode="json")
    for scene, shot in zip(project["scenes"],plan["shots"],strict=True):
        scene["scene"]=shot["purpose"]
        scene["scene_description"]=shot["purpose"]
        scene["camera"].update(lens=shot["lens"],target=shot["target"],movement=shot["move_id"],move_id=shot["move_id"])
        scene["lighting"].update(**{k:shot[k] for k in ("key_intensity","ambient_intensity","rim_intensity")})
        scene["characters"]=[{"id":"pi","action":"present","emotion":"warm"}] if shot["host_visible"] else []
        scene["expressions"]={"pi":{"cypher":expressive_cypher(voices[shot["id"]]["take"])}} if shot["host_visible"] else {}
        if "action" in shot:
            scene["screen_title"]["action"]=shot["action"]
    result=normalize_scene_language(project).model_dump(mode="json")
    require(result["validation"]["valid"],"Directed project invalid")
    return result

def render(run,commitment,revision,checkpoint):
    folder=validate_plan_binding(run,commitment,revision)
    require(sha(folder/"decision.json")==checkpoint,"Externally retained decision checkpoint mismatch")
    require(not (folder/"render-start.json").exists(), "Render already attempted; preserve that attempt")
    write(folder/"render-start.json",{"decision_sha256":sha(folder/"decision.json")})
    recipe=read(folder/"recipe.json")
    plan=read(folder/"plan.json")
    voices_path=folder/"voice-takes.json"
    subprocess.run(["node",str(ROOT/"pilot/tools/voice.mjs"),str(ROOT.parent/"character-studio/engine"),
                    str(folder/"recipe.json"),str(voices_path),"--flite"],check=True,timeout=180)
    atlas=ROOT/"pilot/assets/pi-256.png"
    require(sha(atlas)==PI_REFERENCE_SHA256,"Unexpected Pi atlas")
    project=directed_project(recipe,plan,read(voices_path),asset(atlas,"image/png"),revision)
    write(folder/"cut.json",project)
    render_project_mp4(project,width=1280,height=720,out_filename="cut.mp4",exports_dir=folder,
                       renders_dir=folder/"render-work",ground_truth=True,enable_tts=False)
    timing=verify_container(folder/"cut.mp4",project)
    files=["decision.json","plan.json","recipe.json","render-start.json","voice-takes.json",
           "cut.json","cut.mp4","cut.srt","cut.truth.jsonl"]
    write(folder/"render.json",{"decision_sha256":sha(folder/"decision.json"),"files":{f:sha(folder/f) for f in files},
                                "timing":timing,"scope":"native renderer and container timing; not independent visual grading"})

def verify_cut(run,commitment,revision,scored=False):
    folder=validate_plan_binding(run,commitment,revision)
    r=read(folder/"render.json")
    expected={"decision.json","plan.json","recipe.json","render-start.json","voice-takes.json",
              "cut.json","cut.mp4","cut.srt","cut.truth.jsonl"}
    require(set(r["files"])==expected and all(sha(folder/f)==r["files"][f] for f in expected) and
            r["decision_sha256"]==sha(folder/"decision.json"), "Cut artifact changed")
    if scored:
        s=read(folder/"score.json")
        require(s["render_sha256"]==sha(folder/"render.json") and
                s["movie_sha256"]==sha(folder/"cut.mp4"), "Score belongs to different cut")
        require(s["total"]==check_marks(s["marks"]), "Score arithmetic changed")
    return folder

def check_marks(marks):
    require(isinstance(marks,dict) and set(marks)==set(CRITERIA),"All five independent criteria required")
    for m in marks.values():
        require(isinstance(m,dict) and set(m)=={"points","evidence"} and type(m["points"]) is int and
                0 <= m["points"] <= 4 and text(m["evidence"],2500),"Each score must cite observed evidence and use 0..4")
    return sum(m["points"] for m in marks.values())

def inspect_cut(run,commitment,revision,checkpoint):
    """Read-only measurement, never an independent creative/quality grade."""
    folder=verify_cut(run,commitment,revision)
    require(sha(folder/"render.json")==checkpoint,"Externally retained render checkpoint mismatch")
    project=read(folder/"cut.json")
    atlas=ROOT/"pilot/assets/pi-256.png"
    require(sha(atlas)==PI_REFERENCE_SHA256,"Unexpected Pi atlas")
    expected=directed_project(read(folder/"recipe.json"),read(folder/"plan.json"),
                             read(folder/"voice-takes.json"),asset(atlas,"image/png"),revision)
    require(expected==project,"Editable native project differs from frozen direction")
    timing=verify_container(folder/"cut.mp4",project)
    require(timing==read(folder/"render.json")["timing"],"Re-measured media does not match cut")
    dimensions=json.loads(subprocess.check_output(["ffprobe","-v","error","-select_streams","v:0",
        "-show_entries","stream=width,height","-of","json",str(folder/"cut.mp4")]))
    require(dimensions.get("streams")==[{"width":1280,"height":720}],"Native commercial must be 1280x720")
    brief=read(Path(run)/"student/packet.json")["brief"]
    result=full_replay(project,folder/"cut.mp4",folder/"cut.truth.jsonl",
                       brief["product_plan"]["critical_parts"],timing["frames"])
    result["every_frame_consistent"]=result["passed_frames"]==timing["frames"]
    target=brief.get("co_visible_seconds")
    result["required_co_visible_seconds"]=target
    result["co_visibility_proxy_met"]=None if target is None else result["longest_co_visible_frames"]>=math.ceil(target*25)
    result["final_cta_title_hold_met"]=(project["scenes"][-1]["screen_title"]["action"]==brief["call_to_action"]
                                        and result["final_cta_frames"]>=math.ceil(2.5*25))
    verify_cut(run,commitment,revision)
    require(sha(folder/"render.json")==checkpoint,"Render changed during examination")
    return result


def score(run,commitment,revision,review,checkpoint):
    folder=verify_cut(run,commitment,revision)
    require(sha(folder/"render.json")==checkpoint,"Externally retained render checkpoint mismatch")
    require(isinstance(review,dict) and set(review)=={"reviewer","marks"} and text(review["reviewer"],100),
            "Provide examiner label and criterion evidence")
    if (folder/"score.json").exists():
        raise FileExistsError("First or revised score already recorded")
    native_replay=inspect_cut(run,commitment,revision,checkpoint)
    write(folder/"score.json",{"reviewer":review["reviewer"],"marks":review["marks"],"total":check_marks(review["marks"]),
                               "render_sha256":sha(folder/"render.json"),"movie_sha256":sha(folder/"cut.mp4"),
                               "native_replay":native_replay,
                               "scope":"operator-supplied review; same-renderer replay; independence requires external confirmation"})

def feedback(run,commitment,message,checkpoint):
    folder=verify_cut(run,commitment,1,scored=True)
    require(sha(folder/"score.json")==checkpoint,"Externally retained first-score checkpoint mismatch")
    require(text(message,5000),"Feedback required")
    write(Path(run)/"feedback.json",{"first_score_sha256":sha(folder/"score.json"),"message":message})

def verify_feedback(run):
    f=read(Path(run)/"feedback.json")
    require(f["first_score_sha256"]==sha(cut(run,1)/"score.json") and text(f["message"],5000),"Feedback binding changed")
    return f

def status(run,commitment):
    seal=verify_seal(run,commitment)
    result={"mode":seal["mode"],"first":None,"revision":None,"delivery":"not-confirmed",
            "graduation":"pending external independent examiner and live delivery"}
    for rev,key in ((1,"first"),(2,"revision")):
        folder=cut(run,rev)
        if not folder.exists():
            continue
        validate_plan_binding(run,commitment,rev)
        state={"phase":"decision-frozen","decision_checkpoint":sha(folder/"decision.json")}
        if (folder/"render-start.json").exists():
            state["phase"]="render-attempted"
        if (folder/"render.json").exists():
            verify_cut(run,commitment,rev)
            state.update(phase="rendered",render_checkpoint=sha(folder/"render.json"),movie_sha256=sha(folder/"cut.mp4"),timing=read(folder/"render.json")["timing"]) # scope retained
        if (folder/"score.json").exists():
            verify_cut(run,commitment,rev,scored=True)
            state.update(phase="scored",score=read(folder/"score.json")["total"],possible=20,score_checkpoint=sha(folder/"score.json"),native_replay=read(folder/"score.json")["native_replay"])
        result[key]=state
    if (Path(run)/"feedback.json").exists():
        verify_feedback(run)
        result["feedback_checkpoint"]=sha(Path(run)/"feedback.json")
    if (Path(run)/"delivery.json").exists():
        verify_cut(run,commitment,2,scored=True)
        # A saved receipt is only historical evidence, not a fresh live readback.
        d=read(Path(run)/"delivery.json")
        require(d["sha256"]==sha(cut(run,2)/"cut.mp4"),"Delivery artifact mismatch")
        result["delivery"]="recorded byte-match; verify live separately"
    if result["first"] and result["revision"] and "score" in result["first"] and "score" in result["revision"]:
        result["score_change"]=result["revision"]["score"]-result["first"]["score"]
    return result

def deliver(run,commitment,origin,checkpoint):
    import base64
    require(verify_seal(run,commitment)["mode"]=="graduation","Control rehearsal must never be delivered")
    folder=verify_cut(run,commitment,2,scored=True)
    require(sha(folder/"score.json")==checkpoint,"Externally retained final-score checkpoint mismatch")
    score_record=read(folder/"score.json")
    replay=score_record["native_replay"]
    require(replay.get("every_frame_consistent") is True and replay.get("co_visibility_proxy_met") is True and
            replay.get("final_cta_title_hold_met") is True,"Revision lacks complete frame, co-visibility or CTA technical gate")
    if (Path(run)/"delivery-attempt.json").exists():
        raise ValueError("Inspect prior delivery attempt; refusing duplicate upload")
    data=(folder/"cut.mp4").read_bytes()
    require(0<len(data)<=64_000_000,"Apex media limit")
    h=digest(data)
    require(h==score_record["movie_sha256"],"Movie changed after final score")
    write(Path(run)/"delivery-attempt.json",{"sha256":h,"origin":origin})
    payload={"kind":"video","surface":"opencinema","ext":"mp4","prompt":"Pi graduation: simulated client review",
             "provenance":"review candidate; independent graduation pending; sha256="+h,
             "dataBase64":base64.b64encode(data).decode("ascii")}
    receipt=submit(payload,h,origin) # Actual POST and GET of exact returned artifact, no injected transport.
    require(receipt["status"]=="byte-match" and receipt["sha256"]==h,"Live byte readback failed")
    write(Path(run)/"delivery.json",receipt)
    return receipt

def cli():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("run",type=Path)
    p.add_argument("action",choices=["init","plan","render","inspect","score","feedback","status","deliver"])
    p.add_argument("--commitment")
    p.add_argument("--checkpoint",help="Externally retained checkpoint of the prior phase")
    p.add_argument("--revision",type=int,default=1)
    p.add_argument("--brief",type=Path)
    p.add_argument("--rubric",type=Path)
    p.add_argument("--mode",choices=["control","graduation"],default="control")
    p.add_argument("--input",type=Path)
    p.add_argument("--apex",default="http://127.0.0.1:5189")
    a=p.parse_args()
    run=a.run.resolve()
    if a.action=="init":
        print(init(run,read(a.brief),read(a.rubric),a.mode))
        return
    c=a.commitment
    if a.action=="plan": bind_plan(run,c,a.revision,read(a.input))
    elif a.action=="render": render(run,c,a.revision,a.checkpoint)
    elif a.action=="inspect": print(json.dumps(inspect_cut(run,c,a.revision,a.checkpoint),indent=2)); return
    elif a.action=="score": score(run,c,a.revision,read(a.input),a.checkpoint)
    elif a.action=="feedback": feedback(run,c,a.input.read_text(encoding="utf8"),a.checkpoint)
    elif a.action=="deliver": print(json.dumps(deliver(run,c,a.apex,a.checkpoint),indent=2))
    print(json.dumps(status(run,c),indent=2))
if __name__=="__main__":
    cli()
