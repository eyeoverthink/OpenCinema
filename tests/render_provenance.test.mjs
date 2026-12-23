import test from 'node:test';
import assert from 'node:assert/strict';
import { projectSnapshot, renderStatus } from '../frontend/src/renderProvenance.ts';

const project = {project_id:'pi', scene:{camera:'wide', cues:['A1','B2']}};
const snapshot = projectSnapshot(project);
const receipt = {projectId:'pi', snapshot, digest:'a'.repeat(64), kind:'native', serverMatch:'matched'};
test('native receipt matches only the exact open snapshot', () => {
  assert.match(renderStatus(receipt, 'pi', snapshot).label, /Matches open project/);
  const edited = {...project, scene:{...project.scene, camera:'close'}};
  assert.match(renderStatus(receipt, 'pi', projectSnapshot(edited)).label, /Previous render/);
  assert.equal(renderStatus(receipt, 'another', snapshot), null);
});
test('key order alone does not stale the artifact', () => {
  assert.equal(snapshot, projectSnapshot({scene:{cues:['A1','B2'],camera:'wide'},project_id:'pi'}));
});
test('server mismatch wins even when local project did not change', () => {
  assert.equal(renderStatus({...receipt,serverMatch:'changed'}, 'pi', snapshot).previous,true);
});
test('missing or unchecked receipts never imply verified revision', () => {
  assert.match(renderStatus({...receipt,digest:undefined}, 'pi', snapshot).label,/unverified/);
  assert.match(renderStatus({...receipt,serverMatch:'unchecked'}, 'pi', snapshot).label,/unverified/);
});
test('browser capture identifies declared project only', () => {
  assert.match(renderStatus({...receipt,kind:'browser'}, 'pi', snapshot).label,/declared project only/);
});

test('same project with different export settings is previous', () => {
  const r={...receipt,settings:{maxDuration:10,groundTruth:true}};
  assert.equal(renderStatus(r,'pi',snapshot,{maxDuration:9,groundTruth:true}).previous,true);
  assert.match(renderStatus(r,'pi',snapshot,{maxDuration:10,groundTruth:false}).label,/settings changed/);
  assert.equal(renderStatus(r,'pi',snapshot,{maxDuration:10,groundTruth:true}).previous,false);
});
test('malformed digest cannot imply a matching receipt', () => {
  for (const digest of ['fake','A'.repeat(64),'a'.repeat(63)]) {
    assert.match(renderStatus({...receipt,digest},'pi',snapshot).label,/unverified/);
  }
});
