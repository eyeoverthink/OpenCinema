"""A bounded data-driven product stage. No inference of unseen geometry, physical claims or sales."""
import math
import re
from produce import block, expressive_cypher
from opencinema.schema import normalize_scene_language, check_project_id

SCHEMA = "pi-commercial-brief/2"

def require(condition, message):
    if not condition:
        raise ValueError(message)

def text(value, maximum):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= maximum

def color(value):
    return isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value) is not None

def number(value, lo, hi):
    return type(value) in (int, float) and math.isfinite(value) and lo <= value <= hi

def validate(brief):
    require(isinstance(brief, dict) and brief.get("schema") == SCHEMA and brief.get("simulation") is True,
            "Expected a version 2 simulated commercial brief")
    require(set(brief) == {"schema","id","simulation","client","product","audience","offer","call_to_action",
                           "constraint","budget_credits","palette","product_plan","script"}, "Unexpected brief fields")
    for name, maximum in (("id", 61),("client",32),("product",48),("audience",250),("offer",250),
                          ("call_to_action",40),("constraint",650)):
        require(text(brief.get(name), maximum), f"Invalid {name}")
    check_project_id(brief["id"]+"-r3")
    require(type(brief.get("budget_credits")) is int and 16 <= brief["budget_credits"] <= 100,
            "Require a simulated 16-100 studio-credit budget")
    palette = brief["palette"]
    require(isinstance(palette, dict) and set(palette)=={"background","plinth","accent"} and
            all(color(c) for c in palette.values()), "Invalid palette")
    plan = brief["product_plan"]
    require(isinstance(plan, dict) and set(plan)=={"parts","critical_parts"}, "Invalid product plan")
    parts = plan["parts"]
    require(isinstance(parts,list) and 1 <= len(parts) <= 12, "Require 1-12 bounded box parts")
    ids = set()
    for part in parts:
        require(isinstance(part,dict) and set(part)=={"id","name","position","size","color","glow"}, "Invalid product part")
        pid = part["id"]
        require(isinstance(pid,str) and re.fullmatch(r"product-[a-z0-9-]{1,40}",pid) and pid not in ids, "Invalid or duplicate product ID")
        ids.add(pid)
        require(text(part["name"],80) and color(part["color"]) and number(part["glow"],0,.8), "Invalid part appearance")
        pos,size = part["position"],part["size"]
        require(isinstance(pos,list) and isinstance(size,list) and len(pos)==len(size)==3 and
                all(number(v,.02,1.35) for v in size), "Invalid product size")
        require(all(number(v,*limits) for v,limits in zip(pos,((.2,1.9),(.68,1.95),(.04,.9)),strict=True)), "Invalid product position")
        require(all(lo <= p-s/2 and p+s/2 <= hi for p,s,(lo,hi) in zip(pos,size,((.1,1.95),(.67,2.0),(-.2,1.05)),strict=True)), "Product outside review stage envelope")
    critical=plan["critical_parts"]
    require(isinstance(critical,list) and all(isinstance(x,str) for x in critical) and
            1 <= len(critical) <= len(ids) and len(set(critical))==len(critical) and set(critical)<=ids, "Invalid critical parts")
    script=brief["script"]
    require(isinstance(script,list) and len(script)==3 and all(isinstance(s,dict) for s in script) and
            [s.get("id") for s in script]==["S01","S02","S03"], "Require introduce, product, CTA shots")
    for shot in script:
        require(set(shot)=={"id","headline","detail","line"} and text(shot["headline"],48) and
                text(shot["detail"],48) and text(shot["line"],240), "Invalid shot content")
    require(brief["product"].casefold() in script[1]["headline"].casefold(), "Pack shot must state the specified product name")

def product_objects(brief):
    return [block(p["id"], p["name"], p["position"], p["size"], p["color"], glow=p["glow"])
            for p in brief["product_plan"]["parts"]]

def stage(brief, voices, atlas, revision=3):
    validate(brief)
    palette=brief["palette"]
    pi={"id":"pi","name":"Pi","role":"Commercial director and presenter",
        "appearance":"Fedora, trimmed goatee, warm brown complexion","wardrobe":"Charcoal fedora",
        "voice":next(iter(voices.values()))["source"].get("voice","Authorized recording or local synthesis"),
        "base_position":[.22,0,.10],"expression_atlas":{"png":atlas,"height_m":1.30,"center_y_m":1.65}}
    objects=[
        block("wall","Studio cyclorama",[-.16,1.6,-1.55],[12,5.3,.08],palette["background"]),
        block("plinth","Concept display plinth",[1.0,.28,.40],[1.8,.78,1],palette["plinth"]),
        block("pack-shot-aim","Pack shot aim",[-.19,1.10,-1.67],[.01,.01,.01],palette["background"]),
        *product_objects(brief)]
    for i in range(3):
        objects.append(block(f"accent-{i}","Studio accent",[-1.65+i*.82,1.7,-1.37],[.035,3.6,.04],palette["accent"],glow=.12))
    scenes=[]
    for i,s in enumerate(brief["script"]):
        v=voices[s["id"]]
        duration=math.ceil((v["take"]["duration"]+250)/40)/25
        scenes.append({"id":s["id"],"scene":("Introduce the concept","Product reveal","Call to action")[i],
            "duration":duration,"world":{"environment":"noir_studio","volumetric_fog":False},
            "characters":[{"id":"pi","action":"present","emotion":"warm"}] if i!=1 else [],
            "camera":{"target":"pack-shot-aim" if i==1 else "wall","lens":[31,26,29][i],"move_id":"static_shot"},
            "lighting":{"style":"cool studio with warm accents","key_intensity":6.2,"ambient_intensity":1.4,
                        "rim_intensity":3.8,"key_pos":[2.1,5.1,5.2]},
            "speaker_id":"pi","dialogue":s["line"],"voice_wav":v["voice_wav"],
            "screen_title":{"brand":brief["client"].upper(),"headline":s["headline"],"detail":s["detail"],
                            "action":brief["call_to_action"] if i==2 else ""},
            "expressions":{"pi":{"cypher":expressive_cypher(v["take"])}} if i!=1 else {}})
    result=normalize_scene_language({"schema_version":"opencinema/v1","project_id":check_project_id(f'{brief["id"]}-r{revision}'),
        "title":f'{brief["client"]} | {brief["product"]}',"logline":brief["offer"],"fps":25,"resolution":"720p",
        "grade_preset":"neutral_rec709","characters":[pi],"objects":objects,"scenes":scenes})
    require(12 <= result.total_duration_s <= 20 and result.scenes[-1].duration >= 2.5, "Voice take outside required 12-20s duration or final CTA hold")
    return result
