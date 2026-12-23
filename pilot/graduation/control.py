"""Reproduce the known-product technical control; never a Pi graduation entry."""
import argparse
import json
from pathlib import Path
import exam

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("output",type=Path)
    a=p.parse_args()
    r=a.output.resolve()
    original=exam.read(exam.ROOT/"pilot/brief-002.json")
    brief={k:original[k] for k in exam.BRIEF_FIELDS}
    brief["id"]="director-control-03"
    c=exam.init(r,brief,{k:"Technical rehearsal only; no independent assessment" for k in exam.CRITERIA},"control")
    plan={"schema":"pi-director-plan/1","packet_sha256":exam.sha(r/"student/packet.json"),
          "direction":"Coordinator-authored control, alternate shot styling; NOT Pi's decision",
          "skills":[{"id":"native-camera","why":"Prove alternate framing and camera rebake","limits":"No independent aesthetic score"}],
          "palette":original["palette"],
          "shots":[dict(s,purpose="Control shot "+str(i+1),host_visible=i!=0,lens=[26,29,27][i],target="wall",
                        move_id=["static_shot","dolly_out","static_shot"][i],key_intensity=6.2,
                        ambient_intensity=1.4,rim_intensity=3.8) for i,s in enumerate(original["script"])]}
    exam.bind_plan(r,c,1,plan)
    folder=exam.cut(r,1)
    exam.render(r,c,1,exam.sha(folder/"decision.json"))
    project=exam.read(folder/"cut.json")
    assert [s["camera"]["lens"] for s in project["scenes"]]==[26,29,27]
    assert [bool(s["characters"]) for s in project["scenes"]]==[False,True,True]
    assert project["scenes"][1]["camera"]["move_id"]=="dolly_out"
    print(json.dumps(exam.status(r,c),indent=2))
if __name__=="__main__":
    main()
