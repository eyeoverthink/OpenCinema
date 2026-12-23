"""Persistent local identity, Academy and simulated storefront records."""
from argparse import ArgumentParser
from datetime import datetime, timezone
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS profiles(id TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS storefront(actor TEXT PRIMARY KEY, details TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ledger(actor TEXT, entry TEXT, delta INTEGER NOT NULL,
                                  PRIMARY KEY(actor, entry));
CREATE TABLE IF NOT EXISTS memory(actor TEXT, entry TEXT, note TEXT NOT NULL,
                                  PRIMARY KEY(actor, entry));
CREATE TABLE IF NOT EXISTS inventory(actor TEXT, item TEXT, details TEXT NOT NULL,
                                     PRIMARY KEY(actor,item));
CREATE TABLE IF NOT EXISTS productions(actor TEXT, job TEXT, revision INTEGER, status TEXT NOT NULL,
                                       evidence TEXT NOT NULL, PRIMARY KEY(actor,job,revision));
CREATE TABLE IF NOT EXISTS education(actor TEXT, skill TEXT, status TEXT NOT NULL,
                                    evidence TEXT NOT NULL, PRIMARY KEY(actor,skill,evidence));
"""

def read(p):
    return json.loads(p.read_bytes())


def same(path, expected):
    if sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f"Evidence no longer matches {path.name}.")


def register(db, folder, brief):
    reviews = [read(folder / f"exam-r{revision}.json") for revision in (1, 2, 3)]
    for report in reviews:
        base = folder / f"commercial-r{report['revision']}"
        same(base.with_suffix(".json"), report["project_sha256"])
        same(base.with_suffix(".mp4"), report["movie_sha256"])
        same(base.with_suffix(".truth.jsonl"), report["truth_sha256"])
    job = brief["id"]
    actor = "pi"
    voice = "Microsoft David Desktop"
    profile = {"id": actor, "name": "Pi", "profession": "Commercial director",
               "appearance": "Fedora, warm brown complexion, trimmed goatee",
               "voice": voice, "curriculum": "Creative Academy commercial production",
               "promotion": "Independent human sign-off pending", "mode": "simulation"}
    offer = {"name": "Pi Commercial Studio", "listing": "Original 15-second commercial",
             "price_credits": 40, "fulfillment": "MP4 with captions, editable OpenCinema project and one revision",
             "mode": "simulation", "sales": 0, "currency": "studio credits"}
    costs = (("brief", -4), ("first-cut", -12), ("revision", -8), ("mix-fix", -4))
    if sum(-delta for _, delta in costs) > brief["budget_credits"]:
        raise ValueError("Job budget exhausted.")
    db.executescript(SCHEMA)
    db.execute("BEGIN IMMEDIATE")
    try:
        db.execute("INSERT OR IGNORE INTO profiles VALUES (?,?)", (actor, json.dumps(profile)))
        db.execute("INSERT OR IGNORE INTO storefront VALUES (?,?)", (actor, json.dumps(offer)))
        db.execute("INSERT OR IGNORE INTO ledger VALUES (?,?,?)", (actor, "opening", 100))
        for entry, delta in costs:
            db.execute("INSERT OR IGNORE INTO ledger VALUES (?,?,?)", (actor, job + ":" + entry, delta))
        balance = db.execute("SELECT SUM(delta) FROM ledger WHERE actor=?", (actor,)).fetchone()[0]
        if balance < 0:
            raise ValueError("Insufficient studio credits.")
        for item, details in [
            ("pi-256", "16-cell Fraymus expression atlas"),
            ("voice", voice + " local speech"),
            ("portrait-stage", "Approved Pi Blender portrait room"),
            ("commercial-tool", "Brief → local voice → editable OpenCinema project → MP4"),
            ("examiner", "Read-only decoded-media and renderer-evidence checks"),
        ]:
            db.execute("INSERT OR IGNORE INTO inventory VALUES (?,?,?)", (actor, item, details))
        for review in reviews:
            db.execute("INSERT OR IGNORE INTO productions VALUES (?,?,?,?,?)",
                       (actor, job, review["revision"], review["verdict"], json.dumps(review)))
        if reviews[-1]["verdict"] == "pass" and all(reviews[-1]["checks"].values()):
            for skill in ("Compile and animate an expression track", "Produce a voiced commercial", "Revise against an examination"):
                db.execute("INSERT OR IGNORE INTO education VALUES (?,?,?,?)",
                           (actor, skill, "Technical checks passed", reviews[-1]["movie_sha256"]))
        db.execute("INSERT OR IGNORE INTO memory VALUES (?,?,?)",
                   (actor, job + ":revision", "Preserve product framing and hold the market call to action on the final card."))
        db.commit()
    except BaseException:
        db.rollback()
        raise


def register_product(db, folder, brief, voice_source):
    """Append a passed local simulation without claiming a sale or altering past jobs."""
    from product_plan import validate
    validate(brief)
    report=read(folder/'exam-r3.json')
    for ext,key in (('json','project_sha256'),('mp4','movie_sha256'),('truth.jsonl','truth_sha256')):
        same(folder/f'commercial-r3.{ext}',report[key])
    if report['verdict']!='pass' or len(report['checks'])!=8 or not all(v is True for v in report['checks'].values()):
        raise ValueError('Cannot register a failed product examination')
    actor='pi'; job=brief['id']; cost=16
    if brief['budget_credits']<cost:
        raise ValueError('Simulated job budget exhausted')
    profile={"id":actor,"name":"Pi","profession":"Commercial director","appearance":"Fedora, warm brown complexion, trimmed goatee",
             "voice":"Microsoft David Desktop","curriculum":"Creative Academy commercial production",
             "promotion":"Independent human sign-off pending","mode":"simulation"}
    offer={"name":"Pi Commercial Studio","listing":"Original product concept commercial","price_credits":40,
           "fulfillment":"MP4, captions, editable OpenCinema project and one revision","mode":"simulation","sales":0,"currency":"studio credits"}
    db.executescript(SCHEMA)
    db.execute("BEGIN IMMEDIATE")
    try:
        db.execute("INSERT OR IGNORE INTO profiles VALUES (?,?)",(actor,json.dumps(profile)))
        db.execute("INSERT OR IGNORE INTO storefront VALUES (?,?)",(actor,json.dumps(offer)))
        db.execute("INSERT OR IGNORE INTO ledger VALUES (?,?,?)",(actor,"opening",100))
        old=db.execute("SELECT evidence FROM productions WHERE actor=? AND job=? AND revision=3",(actor,job)).fetchone()
        if old and json.loads(old[0])!=report:
            raise ValueError("Job already registered with different evidence")
        for entry,delta in (("brief",-4),("first-cut",-12)):
            db.execute("INSERT OR IGNORE INTO ledger VALUES (?,?,?)",(actor,job+":"+entry,delta))
        if db.execute("SELECT SUM(delta) FROM ledger WHERE actor=?",(actor,)).fetchone()[0]<0:
            raise ValueError("Insufficient simulated studio credits")
        db.execute("INSERT OR IGNORE INTO productions VALUES (?,?,?,?,?)",(actor,job,3,report["verdict"],json.dumps(report)))
        for skill in ("Build a bounded geometry-derived product stage","Challenge rendered framing with missing-product control"):
            db.execute("INSERT OR IGNORE INTO education VALUES (?,?,?,?)",(actor,skill,"Local technical checks passed; independent examination pending",report["movie_sha256"]))
        db.execute("INSERT OR IGNORE INTO memory VALUES (?,?,?)",(actor,job+":lesson","Frame presenter and product separately; preserve explicit product geometry and exact brief. Alternate voice does not replace Pi's identity."))
        db.execute("INSERT OR IGNORE INTO inventory VALUES (?,?,?)",(actor,"product-plan-v2","Data-driven bounded box-part concept stage; local technical candidate"))
        db.execute("INSERT OR IGNORE INTO inventory VALUES (?,?,?)",(actor,job+":voice",voice_source.get("voice",voice_source["kind"])))
        db.commit()
    except BaseException:
        db.rollback()
        raise


def snapshot(db):
    row = db.execute("SELECT data FROM profiles WHERE id='pi'").fetchone()
    return {
        "profile": json.loads(row[0]),
        "storefront": json.loads(db.execute("SELECT details FROM storefront WHERE actor='pi'").fetchone()[0]),
        "balance_credits": db.execute("SELECT SUM(delta) FROM ledger WHERE actor='pi'").fetchone()[0],
        "ledger": [{"entry": e, "delta_credits": d} for e,d in db.execute("SELECT entry,delta FROM ledger WHERE actor='pi' ORDER BY rowid")],
        "inventory": dict(db.execute("SELECT item, details FROM inventory WHERE actor='pi'")),
        "memory": dict(db.execute("SELECT entry, note FROM memory WHERE actor='pi'")),
        "education": [{"skill": s, "status": r, "evidence": h} for s,r,h in db.execute("SELECT skill,status,evidence FROM education WHERE actor='pi'")],
        "production_history": [json.loads(report) for report, in db.execute("SELECT evidence FROM productions WHERE actor='pi' ORDER BY rowid")],
    }


def storefront(s, folder):
    def items(entries):
        return "".join(f"<li>{escape(str(item))}</li>" for item in entries)
    shops = s["storefront"]
    state = s["profile"]
    accounts = [f'{e["entry"].split(":")[-1].replace("-", " ").title()} · {e["delta_credits"]:+d} credits' for e in s["ledger"]]
    checks = [f'{s["skill"]} · {s["status"]}' for s in s["education"]]
    decisions = [f'Cut {p["revision"]} · {p["verdict"].capitalize()} · {p["customer_evaluation"]["decision"]}' for p in s["production_history"]]
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Pi Commercial Studio</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#10221e;color:#f6eddb;font:16px/1.5 system-ui}}main{{max-width:1140px;margin:auto;padding:5vw}}
h1,h2{{font-family:Georgia,serif;font-weight:500;margin:0}}h1{{font-size:clamp(36px,7vw,86px);line-height:1.05}}h2{{font-size:30px}}
header,article{{padding:28px;border:1px solid #526b5a;background:#192e27;border-radius:12px}}header{{margin-bottom:20px}}
p{{margin:10px 0}}small,strong,a{{color:#ffc18f}}a{{text-underline-offset:4px}}video{{width:100%;border-radius:8px;background:#091410}}
.grid{{display:grid;gap:18px;grid-template-columns:repeat(auto-fit,minmax(min(290px,100%),1fr))}}ul{{padding-inline-start:22px}}
.showcase{{display:grid;grid-template-columns:1.7fr 1fr;gap:24px;margin-bottom:18px}}@media(max-width:720px){{.showcase{{grid-template-columns:1fr}}}}
</style><main><header><small>Creative Academy · Simulated storefront</small><h1>{escape(shops["name"])}</h1><p>{escape(state["profession"])} · {escape(state["promotion"])}</p></header>
<section class="showcase"><video controls preload="metadata" poster="commercial-poster.jpg" src="commercial-r3.mp4"></video><article><h2>{escape(shops["listing"])}</h2>
<p>{escape(shops["fulfillment"])}</p><strong>{shops["price_credits"]} studio credits</strong><p>{shops["sales"]} recorded sales</p>
<p><a href="commercial-r3.json">Editable film</a> · <a href="exam-r3.json">Examination</a></p></article></section>
<section class="grid"><article><h2>Operating budget</h2><p><strong>{s["balance_credits"]} credits available</strong></p><ul>{items(accounts)}</ul></article>
<article><h2>Academy record</h2><ul>{items(checks)}</ul><p>{escape(state["promotion"])}</p></article>
<article><h2>Inventory</h2><ul>{items(s["inventory"].values())}</ul></article>
<article><h2>Production history</h2><ul>{items(decisions)}</ul></article>
<article><h2>Pi's memory</h2><ul>{items(s["memory"].values())}</ul></article></section>
</main></html>"""


def main():
    cli = ArgumentParser()
    cli.add_argument("--db", type=Path, default=Path("data/pi-commercial.sqlite3"))
    cli.add_argument("--folder", type=Path, default=Path("exports/pi-director"))
    cli.add_argument("--brief", type=Path, default=Path("pilot/brief.json"))
    args = cli.parse_args()
    args.db.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(args.db) as db:
        register(db, args.folder, read(args.brief))
        state = snapshot(db)
    state["exported_at"] = datetime.now(timezone.utc).isoformat()
    (args.folder / "pi-business.json").write_text(json.dumps(state, indent=2), encoding="utf8")
    (args.folder / "storefront.html").write_text(storefront(state, args.folder), encoding="utf8")
    print(f"Pi has {state['balance_credits']} simulated credits and {len(state['education'])} technical passes.")


if __name__ == "__main__":
    main()
