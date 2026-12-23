const assert=require("node:assert/strict");
const { chromium }=require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const target=new URL(process.env.COMPANION_TEST_URL);
assert.ok(target.protocol==='http:' && ['127.0.0.1','localhost'].includes(target.hostname) && target.port && target.searchParams.get('project')==='chill-b-audit-gait','Use only a disposable isolated loopback fixture');
(async()=>{
const browser=await chromium.launch({headless:true,args:['--enable-unsafe-swiftshader','--use-gl=angle','--use-angle=swiftshader']});
try{
const page=await browser.newPage({viewport:{width:1440,height:1000}});
await page.route('**/*', route=>{
 const u=new URL(route.request().url());
 return (u.origin===target.origin || ['data:','blob:'].includes(u.protocol)) ? route.continue() : route.abort();
});
await page.goto(target.href);
await page.getByText('Gait not played here',{exact:true}).waitFor();
const renderTab=page.getByRole('button',{name:'Render',exact:true});
const notes=[];
for(const width of [320,390,1440]){
 await page.setViewportSize({width,height:width===1440?1000:844});
 const dims=await page.evaluate(()=>({width:innerWidth,scroll:document.documentElement.scrollWidth}));
 assert.equal(dims.width,width,'Viewport must match the requested CSS width');
 assert.equal(dims.scroll,width,'Scene / Cam must not overflow at '+width+'px');
 await renderTab.focus();
 assert.equal(await renderTab.evaluate(el=>el===document.activeElement),true,'Render tab must have keyboard focus');
 await page.keyboard.press('Enter');
 const max=page.getByLabel('Max Seconds');
 await max.waitFor({state:'visible'});
 await max.focus();
 const focus=await max.evaluate(el=>el===document.activeElement);
 const clickable=await page.getByRole('button',{name:'Render Native MP4'}).isEnabled();
 const renderScroll=await page.evaluate(()=>document.documentElement.scrollWidth);
 assert.equal(renderScroll,width,'Render panel must not overflow at '+width+'px');
 assert.equal(focus,true,'Max Seconds must accept focus at '+width+'px');
 assert.equal(clickable,true,'Native export must be enabled at '+width+'px');
 notes.push({...dims, keyboardEnterOnRenderTab:true, keyboardMaxSecondsFocus:focus, renderEnabled:clickable,renderScroll});
 await page.getByRole('button',{name:'Scene / Cam'}).click();
 await page.getByText('Gait not played here',{exact:true}).waitFor();
}
console.log('VIEWPORTS '+JSON.stringify(notes));
await renderTab.click();
await page.getByLabel('Max Seconds').fill('1');
await page.getByLabel('Export renderer ground truth').check();
await page.getByRole('button',{name:'Render Native MP4'}).click();
await page.getByText('Matches open project — checked at export',{exact:true}).waitFor({timeout:90000});
const first=await page.getByRole('link',{name:'Download MP4',exact:true}).getAttribute('href');
await page.getByLabel('Max Seconds').fill('2');
await page.getByText(/Previous render.*export settings changed/).waitFor();
assert.equal(await page.getByRole('link',{name:'Download previous MP4',exact:true}).getAttribute('href'), first);
await page.getByRole('link',{name:'Download previous ground truth',exact:true}).waitFor();
await page.getByRole('button',{name:'Render Native MP4'}).click();
await page.getByText('Matches open project — checked at export',{exact:true}).waitFor({timeout:90000});
assert.notEqual(await page.getByRole('link',{name:'Download MP4',exact:true}).getAttribute('href'),first);
const other=await (await page.request.get(new URL('/api/projects/chill-b-audit-other',process.env.COMPANION_TEST_URL).href)).json();
await page.getByLabel('Open project',{exact:true}).setInputFiles({name:'second-disposable.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(other.project))});
await page.getByRole('link',{name:'Download MP4',exact:true}).waitFor({state:"hidden"});
await page.getByText('Gait not played here',{exact:true}).waitFor({state:'hidden'});
console.log('PASS: settings stale; retained original href and previous truth link; new encode restores match; opening a different project clears old artifact.');
}finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
