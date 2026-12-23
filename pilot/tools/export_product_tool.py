"""Export the actual editable offline product tool, not merely instructions or a video.
The portable package excludes recordings, generated media, databases, private assets and answers.
"""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile
from product_plan import validate

ROOT=Path(__file__).resolve().parents[2]
WORKSPACE=ROOT.parent
TOOLS=("run_commercial.py","voice.mjs","produce.py","examine.py","product_plan.py",
       "product_exam.py","register.py","academy.py","apex_handoff.py","convergence_gate.cjs",
       "export_product_tool.py")
ENGINE=("package.json","src/motion.js","src/speech.js","tools/voice.mjs")

def export(recipe, out):
    recipe=Path(recipe); out=Path(out)
    raw=recipe.read_bytes(); validate(json.loads(raw))
    if out.exists(): raise FileExistsError("Use a fresh tool ZIP filename")
    files={f"opencinema/pilot/tools/{n}":(ROOT/"pilot/tools"/n).read_bytes() for n in TOOLS}
    files.update({f"character-studio/engine/{n}":(WORKSPACE/"character-studio/engine"/n).read_bytes() for n in ENGINE})
    for p in (ROOT/"backend/opencinema").rglob("*.py"):
        if not p.is_symlink(): files[p.relative_to(WORKSPACE).as_posix()]=p.read_bytes()
    for n in ("opencinema/backend/requirements.txt","opencinema/pilot/assets/pi-256.png",
              "opencinema/pilot/brief.json","opencinema/LICENSE"):
        files[n]=(WORKSPACE/n).read_bytes()
    files["opencinema/pilot/brief-002.json"]=raw
    files["START HERE.md"]=b'''# Pi Commercial Studio - portable product tool
This is the actual offline source runtime plus your selected recipe and the public Pi atlas.
Install Python requirements from opencinema/backend/requirements.txt, Node 20+ and FFmpeg/ffprobe with libflite.
From opencinema:
    python pilot/tools/run_commercial.py --brief pilot/brief-002.json --out exports/next --flite
    python pilot/tools/apex_handoff.py exports/next/production-receipt.json --commercial
    python pilot/tools/export_product_tool.py --recipe exports/next/recipe.json --out exports/my-tool.zip
Edit the bounded product geometry, palette and script in pilot/brief-002.json before running a new job.
The explicit Flite option is an alternate synthesized voice; use an authorized recording instead when appropriate.
Extract into a fresh directory. This package carries software and recipe, not installed dependencies, live services,
original audio, answer keys, physical verification or customer approval. Simulation only. Source review pending.
'''
    manifest={n:hashlib.sha256(data).hexdigest() for n,data in files.items()}
    files["SHA256.json"]=(json.dumps(manifest,sort_keys=True,indent=2)+"\n").encode()
    with zipfile.ZipFile(out,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=9) as z:
        for name,data in sorted(files.items()):
            info=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0));info.compress_type=zipfile.ZIP_DEFLATED
            z.writestr(info,data)
    with zipfile.ZipFile(out) as z:
        if z.testzip() is not None or any(hashlib.sha256(z.read(n)).hexdigest()!=h for n,h in manifest.items()):
            raise ValueError("Portable tool manifest failed")
    return {"status":"verified portable source tool","members":len(files),"sha256":hashlib.sha256(out.read_bytes()).hexdigest()}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--recipe",type=Path,required=True);p.add_argument("--out",type=Path,required=True)
    a=p.parse_args();print(json.dumps(export(a.recipe,a.out),indent=2))
