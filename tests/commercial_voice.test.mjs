import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { recordedWavs, decodeWav, buildVoiceTakes } from '../pilot/tools/voice.mjs';
const brief=JSON.parse(readFileSync(new URL('../pilot/brief.json',import.meta.url),'utf8'));
const project=JSON.parse(readFileSync(new URL('../../deliverables/pi-director/commercial-r3.json',import.meta.url),'utf8'));
test('recorded scenes match approved exact dialogue and voice; real WAVs decode',()=>{
  const sources=recordedWavs(brief,project);
  assert.equal(Object.keys(sources).length,3);
  for(const wav of Object.values(sources)) assert.ok(decodeWav(wav).pcm.length>0);
});
test('changed dialogue, speaker, duplicate IDs and malformed data are refused',()=>{
  for(const apply of [p=>p.scenes[0].dialogue+='?',p=>p.scenes[0].speaker_id='decoy',p=>p.scenes.push(p.scenes[0]),p=>p.scenes[0].voice_wav+='!']){
    const modified=structuredClone(project);apply(modified);
    assert.throws(()=>recordedWavs(brief,modified));
  }
});
test('truncated real wav is refused',()=>{
  const wav=recordedWavs(brief,project).S01;
  assert.throws(()=>decodeWav(wav.subarray(0,wav.length-1)));
});
test('real acoustic analysis replays all three archived recordings without synthesis',async()=>{
  const takes=await buildVoiceTakes(new URL('../../character-studio/engine',import.meta.url).pathname.replace(/^\/(?=[A-Z]:)/i,''),brief,project);
  assert.equal(Object.keys(takes).length,3);
  for(const take of Object.values(takes)){
    assert.equal(take.source.kind,'approved-recorded-project');
    assert.match(take.source.sha256,/^[a-f0-9]{64}$/);
    assert.ok(take.source.samples>0);
  }
});
