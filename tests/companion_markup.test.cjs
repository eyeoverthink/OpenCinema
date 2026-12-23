// Render the production React export panel directly; no browser is implied.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const frontendRequire = require('node:module').createRequire(path.resolve(__dirname, '../frontend/package.json'));
const React = frontendRequire('react');
const {renderToStaticMarkup} = frontendRequire('react-dom/server');
const esbuild = frontendRequire('esbuild');
const bundled = esbuild.buildSync({entryPoints:[path.resolve(__dirname,'../frontend/src/components/RenderExportPanel.tsx')], bundle:true, write:false, format:'cjs', platform:'node', external:['react','react/jsx-runtime']});
const mod = {exports:{}};
new Function('require','module','exports',bundled.outputFiles[0].text)(frontendRequire, mod, mod.exports);
const {RenderExportPanel}=mod.exports;
const markup=props=>renderToStaticMarkup(React.createElement(RenderExportPanel,props));
const settings={maxDuration:10,groundTruth:true};
const artifact={videoUrl:'/exports/original.mp4',srtUrl:'/exports/original.srt',truthUrl:'/exports/original.jsonl',description:'Native root-motion proxy; scene clearance unverified.',receipt:{projectId:'pi',snapshot:'original',digest:'a'.repeat(64),kind:'native',serverMatch:'matched',settings}};
const props={artifact,projectId:'pi',snapshot:'original',settings};
test('actual React export panel explicitly labels all retained previous downloads',()=>{
  assert.match(markup(props),/Matches open project/);
  const edited=markup({...props,snapshot:'changed'});
  assert.match(edited,/role="status"/);assert.match(edited,/Previous render.*project edited since export/);
  for(const [ext,label] of [['mp4','MP4'],['srt','SRT'],['jsonl','ground truth']]){
    assert.ok(edited.includes(`href="/exports/original.${ext}"`));assert.ok(edited.includes(`Download previous ${label}`));
  }
  assert.match(edited,/aria-label="Previous rendered video"/);assert.match(edited,/clearance unverified/);
});
test('different render settings and server-change recheck mark the actual panel previous',()=>{
  assert.match(markup({...props,settings:{maxDuration:9,groundTruth:true}}),/Previous render.*settings changed/);
  assert.match(markup({...props,artifact:{...artifact,receipt:{...artifact.receipt,serverMatch:'changed'}}}),/Download previous MP4/);
});
test('another project or absent artifact does not expose exports or receipt text',()=>{
  assert.equal(markup({...props,projectId:'another'}),'');assert.equal(markup({...props,artifact:null}),'');
});
