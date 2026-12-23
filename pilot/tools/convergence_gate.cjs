'use strict';
// Read-only convergence gate. No writes to Relay, source repos, runtime data, or remote services.
const fs = require('node:fs');
const crypto = require('node:crypto');
const { DatabaseSync } = require('node:sqlite');
const { execFileSync } = require('node:child_process');

const LANES = Object.freeze({
  IntegrateAtlas13: 'Devin',
  IntegrateGait13: 'devin-hulking-fibula',
  IntegrateAcademy13: 'GPT-5283',
  IntegrateReview13: 'FourthWall',
  IntegrateCompanion13: 'Chill-B',
  IntegrateCore13: 'ChatGPT',
});
const sha = b => crypto.createHash('sha256').update(b).digest('hex');
const check = (x,m) => { if (!x) throw Error(m); };
const commitRE = /^(?:[a-f0-9]{40}|[a-f0-9]{64})$/;
const hashRE = /^[a-f0-9]{64}$/;
const labelRE = /^[a-zA-Z][a-zA-Z0-9_-]{0,38}$/;
const git = (repo,args) => execFileSync('git',['-C',repo,...args],
  {maxBuffer:32*1024*1024,windowsHide:true,stdio:['ignore','pipe','pipe']});
function pin(repo,commit) {
  check(commitRE.test(commit),'Candidate must be a full Git commit ID');
  const actual=git(repo,['rev-parse','--verify',commit+'^{commit}']).toString().trim();
  check(actual===commit,'Candidate is not the exact commit');
  return actual;
}
function blob(repo,commit,name) {
  check(typeof name==='string' && /^[a-zA-Z0-9._/-]+$/.test(name) && !name.startsWith('/') &&
    name.split('/').every(p=>p && p!=='.' && p!=='..'), 'Unsafe evidence path');
  // Only committed regular files: exclude symlinks, submodules, directories and worktree edits.
  const listed=git(repo,['ls-tree','-z',commit,'--',name]).toString().split('\0').filter(Boolean);
  check(listed.length===1,'Expected one tracked evidence file: '+name);
  const m=/^(100644|100755) blob ([a-f0-9]+)\t(.+)$/.exec(listed[0]);
  check(m && m[3]===name,'Not a regular committed file: '+name);
  const bytes=git(repo,['cat-file','blob',m[2]]);
  return sha(bytes);
}
function manifest(repo,commit,files) {
  pin(repo,commit);
  check(files && Object.keys(files).sort().join(',')===Object.keys(LANES).sort().join(','),
    'Provide exactly six lane file lists');
  const seen=new Set(), lanes={};
  for (const id of Object.keys(LANES)) {
    check(Array.isArray(files[id]) && files[id].length>0 && files[id].length<=32,'Missing or excessive lane evidence: '+id);
    lanes[id]=files[id].slice().sort().map(path=>{
      check(!seen.has(path),'Evidence path reused across lanes: '+path);
      seen.add(path); return {path,sha256:blob(repo,commit,path)};
    });
  }
  return {schema:'opencinema/convergence-1',candidate:commit,lanes};
}
function validateManifest(repo,m) {
  check(m && m.schema==='opencinema/convergence-1' && m.lanes,'Invalid manifest');
  const paths={};
  for (const [id,ls] of Object.entries(m.lanes)) {
    check(Array.isArray(ls) && ls.every(x=>x && hashRE.test(x.sha256)), 'Invalid evidence list: '+id);
    paths[id]=ls.map(x=>x.path);
  }
  const verified=manifest(repo,m.candidate,paths);
  check(JSON.stringify(m)===JSON.stringify(verified),
    'Manifest is not canonical or committed file digests do not match');
  return {verified,digest:sha(JSON.stringify(verified))};
}
function state(db) {
  const d=new DatabaseSync(db,{readOnly:true});
  try {
    d.exec('PRAGMA query_only=ON; BEGIN');
    // A single transaction prevents mixing revisions and pickup receipts across concurrent writers.
    const histories={}, pickups=new Map();
    const rows=d.prepare('SELECT id,rev,data FROM events ORDER BY id,rev').all();
    for (const r of rows) {
      if (!(Object.hasOwn(LANES,r.id))) continue;
      const e=JSON.parse(r.data);
      check(e.id===r.id && e.rev===r.rev,'Relay row metadata mismatch: '+r.id);
      (histories[r.id]??=[]).push(e);
    }
    for (const r of d.prepare('SELECT id,rev,name,seen FROM pickups').all()) {
      if (Object.hasOwn(LANES,r.id)) pickups.set(JSON.stringify([r.id,r.rev,r.name]),r.seen);
    }
    d.exec('COMMIT');
    return {histories,pickups};
  } finally { d.close(); }
}
function pickup(s,e,name) { return s.pickups.get(JSON.stringify([e.id,e.rev,name]))||null; }
function laneReport(s,id,marker) {
  const h=s.histories[id]||[],expected=LANES[id],reasons=[];
  if (!h.length) return {id,expected,state:'MISSING',reasons:['Missing assignment']};
  const a=h[0],last=h.at(-1);
  const initialGood=a.op==='assign' && a.state==='Building' && ['ChatGPT','Vaughn'].includes(a.actor) && a.owner===expected;
  let valid=initialGood, previous=a,accepted=null;
  for(let i=1;i<h.length;i++){
    const e=h[i];
    if(e.rev!==i+1 || e.id!==id || previous.state==='Closed'){valid=false; break;}
    if(e.op==='dispatch'){
      valid &&= e.state==='Building' && (e.actor==='Vaughn' ||
        (e.actor===previous.owner && ['Building','Returned'].includes(previous.state))) && e.owner===expected;
      accepted=null;
    } else if(e.op==='offer'){
      const digest=sha(JSON.stringify([id,e.rev,e.actor,e.to,e.text,e.nonce]));
      valid &&= e.state==='Review' && previous.state!=='Review' && e.owner===expected &&
        e.actor===expected && typeof e.to==='string' && labelRE.test(e.to) &&
        e.to.toLowerCase()!==expected.toLowerCase() && typeof e.nonce==='string' && digest===e.digest;
      accepted=null;
    } else if(e.op==='return'||e.op==='accept'){
      const isAccept=e.op==='accept';
      valid &&= previous.state==='Review' && previous.to===e.actor && e.actor!==expected &&
        e.digest===previous.digest && e.nonce===previous.nonce && e.offerRevision===previous.rev &&
        e.state===(isAccept?'Verified':'Returned') && e.owner===(isAccept?e.actor:expected);
      accepted=isAccept?{offer:previous,receipt:e}:null;
    } else if(e.op==='close'){
      valid &&= previous.state==='Verified' && e.state==='Closed' && e.actor==='Vaughn' && e.owner===previous.owner;
    } else valid=false;
    previous=e;
  }
  valid &&= a.rev===1 && h.every(e=>e.id===id);
  if(!valid) reasons.push('Invalid or unexpectedly reassigned Relay event chain');
  const readAt=pickup(s,last,last.to||last.owner);
  // Preserve distinction: inbox access is a label-scoped receipt, not participant authentication or completion.
  const builderPicked=h.some(e=>e.owner===expected && ['Building','Returned'].includes(e.state) && pickup(s,e,expected));
  if(!builderPicked) reasons.push('No builder pickup receipt');
  if(!accepted || !['Verified','Closed'].includes(last.state)) reasons.push('No current independent acceptance');
  const reviewPicked=accepted?pickup(s,accepted.offer,accepted.receipt.actor):null;
  if(accepted&&!reviewPicked) reasons.push('No independent reviewer pickup receipt');
  if(marker && accepted && (!accepted.offer.text.split(/\r?\n/).includes(marker)||!accepted.receipt.text.split(/\r?\n/).includes(marker)))
    reasons.push('Offer and acceptance do not bind the exact candidate + manifest');
  return {id,expected,revision:last.rev,state:last.state,owner:last.owner,reviewer:last.to||accepted?.receipt.actor||null,
    readAt,builderPicked,reviewPicked,receiptReady:valid&&!!builderPicked&&!!accepted&&!!reviewPicked&&reasons.length===0,eligible:!!marker&&valid&&!!builderPicked&&!!accepted&&!!reviewPicked&&reasons.length===0,
    reasons};
}
function evaluate(s,seal) {
  const marker=seal?'candidate='+seal.verified.candidate+'; manifest_sha256='+seal.digest:null;
  const lanes=Object.keys(LANES).map(id=>laneReport(s,id,marker));
  // A plain snapshot can NEVER pass the release gate.
  return {schema:'opencinema/convergence-report-1',candidate:seal?.verified.candidate||null,
    manifest_sha256:seal?.digest||null,verdict:seal&&lanes.every(x=>x.eligible)?'eligible_for_owner_review':'hold',
    pickups:lanes.filter(x=>x.builderPicked).length,accepted:lanes.filter(x=>['Verified','Closed'].includes(x.state)).length,
    eligible:lanes.filter(x=>x.eligible).length,total:lanes.length,lanes,
    scope:'Label-scoped Relay receipts and committed file hashes only; no identity authentication, actual test replay, deployment authorization, or live service proof.'};
}
function main(args) {
  const [mode,...rest]=args;
  check(['snapshot','seal','check'].includes(mode),'Use snapshot <relay.sqlite> | seal <repo> <full-commit> <lane-files.json> | check <relay.sqlite> <repo> <manifest.json>');
  check(rest.length===({snapshot:1,seal:3,check:3}[mode]),'Incorrect arguments');
  if(mode==='seal') {
    const m=manifest(rest[0],rest[1],JSON.parse(fs.readFileSync(rest[2],'utf8')));
    console.log(JSON.stringify(m,null,2)); return;
  }
  const s=state(rest[0]);
  const seal=mode==='check'?validateManifest(rest[1],JSON.parse(fs.readFileSync(rest[2],'utf8'))):null;
  const result=evaluate(s,seal);
  console.log(JSON.stringify(result,null,2));
  if(mode==='check'&&result.verdict==='hold') process.exitCode=2;
}
if(require.main===module){try{main(process.argv.slice(2));}catch(e){console.error('Release gate refused: '+e.message);process.exitCode=1;}}
module.exports={LANES,sha,pin,blob,manifest,validateManifest,state,evaluate};
