'use strict';
const {test}=require('node:test'), assert=require('node:assert/strict');
const {mkdtempSync,writeFileSync,rmSync,mkdirSync}=require('node:fs');
const {join,resolve,sep}=require('node:path');
const {execFileSync}=require('node:child_process');
const {DatabaseSync}=require('node:sqlite');
const {LANES,sha,manifest,validateManifest,state,evaluate}=require('../pilot/tools/convergence_gate.cjs');
const ids=Object.keys(LANES);
const git=(repo,...args)=>execFileSync('git',['-C',repo,...args],{encoding:'utf8',stdio:['ignore','pipe','pipe']}).trim();
function fixture(t){
 const scratch=resolve(__dirname,'../data/convergence-tests');mkdirSync(scratch,{recursive:true});const root=mkdtempSync(join(scratch,'run-')),repo=join(root,'repo');let d;
 t.after(()=>{if(d)d.close();assert.ok(resolve(root).startsWith(scratch+sep));rmSync(root,{recursive:true,force:true});});mkdirSync(repo);
 git(repo,'init','-q'); git(repo,'config','user.name','Test');git(repo,'config','user.email','test@example.invalid');
 const paths={};
 for(const id of ids){const path=id+'.txt';writeFileSync(join(repo,path),'candidate evidence '+id+'\n');paths[id]=[path];}
 git(repo,'add','.');git(repo,'commit','-qm','test evidence');
 const pin=git(repo,'rev-parse','HEAD'), m=manifest(repo,pin,paths), seal=validateManifest(repo,m);
 const dbpath=join(root,'relay.sqlite');d=new DatabaseSync(dbpath);
 d.exec('CREATE TABLE events(id TEXT,rev INTEGER,data TEXT,PRIMARY KEY(id,rev));CREATE TABLE pickups(id TEXT,rev INTEGER,name TEXT,seen TEXT,PRIMARY KEY(id,rev,name));');

 const marker='candidate='+pin+'; manifest_sha256='+seal.digest;
 const insert=e=>d.prepare('INSERT INTO events VALUES(?,?,?)').run(e.id,e.rev,JSON.stringify(e));
 const pick=(id,rev,name)=>d.prepare('INSERT INTO pickups VALUES(?,?,?,?)').run(id,rev,name,'2026-12-21T17:50:00Z');
 const update=(id,rev,fn)=>{const row=d.prepare('SELECT data FROM events WHERE id=? AND rev=?').get(id,rev);const e=JSON.parse(row.data);fn(e);d.prepare('UPDATE events SET data=? WHERE id=? AND rev=?').run(JSON.stringify(e),id,rev);};
 for(const id of ids){
  const owner=LANES[id], reviewer=owner==='FourthWall'?'ChatGPT':'FourthWall',nonce='synthetic-'+id;
  insert({id,rev:1,op:'assign',actor:'ChatGPT',owner,state:'Building',text:'objective'});
  pick(id,1,owner);
  const offer={id,rev:2,op:'offer',actor:owner,owner,to:reviewer,state:'Review',nonce,text:'Test evidence\n'+marker};
  offer.digest=sha(JSON.stringify([id,2,owner,reviewer,offer.text,nonce]));insert(offer);pick(id,2,reviewer);
  insert({id,rev:3,op:'accept',actor:reviewer,owner:reviewer,state:'Verified',nonce,digest:offer.digest,offerRevision:2,text:'Independent synthetic acceptance\n'+marker});
 }
 return {repo,pin,m,seal,dbpath,d,insert,pick,update,paths,report:()=>evaluate(state(dbpath),seal),marker};
}
test('positive: six received, independently accepted, pin-bound lanes are eligible for owner review',t=>{
 const f=fixture(t),r=f.report();assert.equal(r.verdict,'eligible_for_owner_review');assert.equal(r.pickups,6);assert.equal(r.eligible,6);
});
test('plain snapshot cannot certify candidate',t=>{const f=fixture(t);assert.equal(evaluate(state(f.dbpath),null).verdict,'hold');});
test('missing lane holds release',t=>{const f=fixture(t);f.d.prepare('DELETE FROM events WHERE id=?').run(ids[0]);assert.equal(f.report().verdict,'hold');});
test('assignment and pickup alone never certify completion',t=>{const f=fixture(t);f.d.prepare('DELETE FROM events WHERE id=? AND rev>1').run(ids[0]);assert.equal(f.report().verdict,'hold');});
test('missing builder receipt rejects even an accepted event',t=>{const f=fixture(t);f.d.prepare('DELETE FROM pickups WHERE id=? AND rev=1').run(ids[0]);assert.equal(f.report().verdict,'hold');});
test('missing reviewer receipt holds release',t=>{const f=fixture(t);f.d.prepare('DELETE FROM pickups WHERE id=? AND rev=2').run(ids[0]);assert.equal(f.report().verdict,'hold');});
test('stale or returned review holds release',t=>{const f=fixture(t);f.update(ids[0],3,e=>{e.op='return';e.state='Returned';e.owner=LANES[ids[0]];});assert.equal(f.report().verdict,'hold');});
test('altered nonce, digest or actor is rejected',t=>{const f=fixture(t);f.update(ids[0],3,e=>{e.nonce='tampered'});assert.equal(f.report().verdict,'hold');});
test('acceptance without exact manifest marker holds',t=>{const f=fixture(t);f.update(ids[0],3,e=>{e.text='Accepted a different manifest'});assert.equal(f.report().verdict,'hold');});
test('wrong owner close cannot manufacture approval',t=>{const f=fixture(t);f.insert({id:ids[0],rev:4,op:'close',actor:'Devin',owner:'FourthWall',state:'Closed'});assert.equal(f.report().verdict,'hold');});
test('working-tree edits cannot change committed evidence',t=>{const f=fixture(t);writeFileSync(join(f.repo,f.paths[ids[0]][0]),'modified checkout');assert.deepEqual(validateManifest(f.repo,f.m),f.seal);});
test('tampered manifest digest refused',t=>{const f=fixture(t);f.m.lanes[ids[0]][0].sha256='0'.repeat(64);assert.throws(()=>validateManifest(f.repo,f.m),/digests/);});
test('untracked, path traversal and duplicate files are refused',t=>{const f=fixture(t);const paths=structuredClone(f.paths);paths[ids[0]]=['../outside.txt'];assert.throws(()=>manifest(f.repo,f.pin,paths),/Unsafe/);paths[ids[0]]=['missing.txt'];assert.throws(()=>manifest(f.repo,f.pin,paths),/tracked/);paths[ids[0]]=paths[ids[1]];assert.throws(()=>manifest(f.repo,f.pin,paths),/reused/);});
test('a new candidate cannot inherit old review markers',t=>{const f=fixture(t);writeFileSync(join(f.repo,f.paths[ids[0]][0]),'new committed bytes');git(f.repo,'add','.');git(f.repo,'commit','-qm','changed');const pin=git(f.repo,'rev-parse','HEAD');const seal=validateManifest(f.repo,manifest(f.repo,pin,f.paths));assert.equal(evaluate(state(f.dbpath),seal).verdict,'hold');});
