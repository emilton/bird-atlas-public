const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const {JSDOM}=require('jsdom');
const html=fs.readFileSync(__dirname+'/../settings.html','utf8');
const source=fs.readFileSync(__dirname+'/../thermal-settings.js','utf8');
const flush=async()=>{for(let i=0;i<3;i++)await new Promise(setImmediate);};
async function page({embedded=false,hub=false,supported=true,conflict=false}={}){
 const dom=new JSDOM(html,{url:'http://bird-atlas-2.local/birds/atlas/settings.html',runScripts:'outside-only'});
 const w=dom.window,d=w.document,sections=new Map(),calls=[];
 let mode={embedded},saved={enabled:true,target_c:65};
 w.AbortSignal=AbortSignal;
 w.birdAtlasMode={hub,ready:Promise.resolve(),read:()=>mode};
 w.birdAtlasModeDraft=()=>mode;
 w.birdAtlasSettings={register:(name,section)=>sections.set(name,section)};
 w.fetch=async()=>({ok:true,headers:{get:()=> 'revision-a'},json:async()=>({...saved,supported,runtime:{state:'Monitoring temperature'}})});
 w.birdAtlasSettingsRequest=async(url,options)=>{
  calls.push({url,...options});
  if(conflict)return {ok:false,json:async()=>({error:'Temperature settings changed in another window.'})};
  saved=JSON.parse(options.body);return {ok:true,headers:{get:()=> 'revision-b'},json:async()=>saved};
 };
 w.eval(source);await flush();
 return {w,d,sections,calls,section:sections.get('Temperature control'),mode:value=>{mode={embedded:value};w.dispatchEvent(new w.Event('bird-atlas-mode-draft'));},close:()=>w.close()};
}
test('thermal controls appear only on a supported embedded Pi and preserve the saved draft',async()=>{
 const p=await page();try{
  assert.equal(p.d.getElementById('thermal-settings').hidden,true);
  p.mode(true);assert.equal(p.d.getElementById('thermal-settings').hidden,false);
  p.d.getElementById('thermal-target').value='60';assert.equal(p.section.changed(),true);
  assert.equal(p.calls.length,0);p.section.validate();await p.section.save();
  assert.equal(p.calls[0].url,'/api/thermal');assert.equal(JSON.parse(p.calls[0].body).target_c,60);
  assert.equal(p.section.changed(),false);p.mode(false);
  assert.equal(p.d.getElementById('thermal-controls').disabled,true);
  assert.equal(p.d.getElementById('thermal-target').value,'60');
 }finally{p.close();}
});
test('home and unsupported stations keep thermal controls hidden',async()=>{
 for(const options of [{hub:true,embedded:true},{supported:false,embedded:true}]){
  const p=await page(options);try{assert.equal(p.d.getElementById('thermal-settings').hidden,true);assert.equal(p.calls.length,0);}finally{p.close();}
 }
});
test('invalid targets and real save conflicts retain an unsaved preference',async()=>{
 const p=await page({embedded:true,conflict:true});try{
  p.d.getElementById('thermal-target').value='81';assert.throws(()=>p.section.validate(),/45 to 80/);
  p.d.getElementById('thermal-target').value='60';await assert.rejects(p.section.save(),/another window/);
  assert.equal(p.section.changed(),true);
  p.mode(false);assert.throws(()=>p.section.validate(),/only in Embedded/);
 }finally{p.close();}
});
