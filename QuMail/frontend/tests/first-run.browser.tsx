import {createRoot} from 'react-dom/client';
import {FirstRun} from '../src/components/FirstRun';
import copy from '../src/lib/firstRun.en.json';

const root = createRoot(document.getElementById('root')!);
const stage = (s:string)=> document.body.dataset.stage=s;
const wait = ()=>new Promise(resolve=>setTimeout(resolve,60));
const has = (s:string)=>document.body.textContent!.includes(s);
function check(value:unknown) { if (!value) throw new Error('state assertion'); }
async function click(label:string) {
  const button = [...document.querySelectorAll('button')].find(b=>b.textContent!.trimStart().startsWith(label));
  check(button && !button.disabled);
  button!.click();
  await wait();
}
function fill(selector:string, value:string) {
  const input = document.querySelector<HTMLInputElement>(selector)!;
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value')!.set!.call(input,value);
  input.dispatchEvent(new Event('input',{bubbles:true}));
}
async function tick() {
  document.querySelector<HTMLInputElement>('input[type=checkbox]')!.click();
  await wait();
}
let stored:any = {};
let settings:any = {};
let enrolled=true;
let sign='cancel';
let fail='';
let calls=0;
let count=0;
const server='https://group.example';
const meta={clientId:'demo.apps.googleusercontent.com',name:'<plain>',checksum:'0000-0000-0000-0000'};
window.pywebview={api:{
  getSettings:async()=>settings,
  saveSettings:async patch=>{settings={...settings,...patch};return {success:true};},
  groupSetup:async(action,d)=>{
    if(fail) return {success:false,message:fail};
    if(action==='status')return {success:true,...stored};
    if(action==='paste')return {success:true,...meta,server,handle:'fake'};
    if(action==='save'){calls++;stored={configured:true,server:d.skip?null:d.server};}
    if(action==='invite')return {success:true,...meta,invitation:'mock'};
    return {success:true,ready:enrolled,clientId:meta.clientId};
  },
  cancelGoogleAuth:async()=>({success:true}),
  googleAuth:async()=>sign==='wait'?new Promise(()=>{}):sign==='ok'?{success:true,account:{email:'test@example.invalid'}}:
    {success:false,message:copy.errors[sign]},
} as any};
async function mount(settingsMode=false){
  root.render(<FirstRun key={++count} settingsMode={settingsMode} signedIn={settingsMode}
    language="hi" onClose={()=>{}} onSignIn={async()=>{}} onReset={()=>{}}
    onCompose={()=>{}} onTour={()=>{}}/>);
  await wait();await wait();
}
const visited=new MutationObserver(()=>{
  const state=document.querySelector('dialog')?.getAttribute('data-screen');
  if(state)document.body.setAttribute('data-seen-'+state,'yes');
});
visited.observe(document.body,{attributes:true,childList:true,subtree:true,attributeFilter:['data-screen']});
async function run(){
  stage('welcome');await mount();
  check(has(copy.welcome));check(has(copy.group));
  stage('join');await click(copy.join);await click("I don't have one");check(document.querySelector('textarea')?.value===copy.request);
  await click('Back');await click(copy.paste);
  stage('invalid-code');fail=copy.errors.code;fill('input','invalid');await click('Review invitation');check(has(fail));
  stage('review');fail='';fill('input','fake');await click('Review invitation');
  check(has(meta.name)&&has(meta.checksum)&&!document.querySelector('plain'));
  check(document.querySelector<HTMLButtonElement>('button.primary')?.disabled);
  await tick();await click('Confirm details');
  stage('address');check(calls===0);check(document.querySelector<HTMLInputElement>('input')!.value===server);
  fail=copy.errors.unreachable;await click('Check and continue');check(has(fail));
  fail='';await click('Check and continue');check(calls===1);
  stage('consent');check(has(copy.warning));check(document.querySelector<HTMLButtonElement>('button.primary')?.disabled);
  await tick();
  Object.defineProperty(navigator,'onLine',{configurable:true,value:false});
  await click('Sign in with Google');check(has(copy.errors.offline));
  Object.defineProperty(navigator,'onLine',{configurable:true,value:true});
  sign='wait';await click('Try again');
  stage('waiting');await click('Cancel sign-in');check(has(copy.errors.cancel));
  for(const key of ['timeout','partial','missing','generic']){
    stage(key);sign=key;await click('Try again');check(has(copy.errors[key]));
  }
  stage('policy');await click('Help with Google sign-in');
  for (const key of ['tester','organization','limit','partial'])check(has(copy.errors[key]));
  await click('Back');sign='ok';enrolled=false;await click('Sign in with Google');
  check(has(copy.errors.enrollment));check(!has(copy.first));
  enrolled=true;await click('Retry joining');check(has(copy.first));
  stage('manual');stored={};await mount();await click(copy.join);await click(copy.manual);
  fill('input[name=clientId]',meta.clientId);fill('input[name=secret]','mock');await click('Review details');
  await click('Confirm details');await click('Skip for now');await tick();await click('Sign in with Google');check(has(copy.signed));
  stage('settings');await mount(true);await click('Replace Google setup');await click('Cancel');
  await click('Remove Google setup');await click('Cancel');await click('Invite your members');
  stage('share');await click('Show invitation code');check(has(meta.checksum));await click('Hide code');
  check(!document.querySelector('textarea'));
  stage('guide');stored={};await mount();await click(copy.admin);
  for(let i=0;i<4;i++){
    stage('chapter-'+i);check(has(copy.chapters[i].title));await tick();
    if(i===1){await mount();await click(copy.admin);check(document.querySelector<HTMLInputElement>('input')!.checked);}
    if(i===3){
      fail=copy.errors.web;await click(copy.file);check(has(fail));fail='';
      await click(copy.file);await click('Confirm details');
    }else await click('Next');
  }
  stage('publish');check(has(copy.publish));await click('Open group server guide');
  check(has(copy.serverSteps[0]));await click('Back');await click('Share');check(has(copy.safety));
  stage('errors');stored={};await mount();await click(copy.join);
  for(const message of [copy.errors.invalid,'No file selected. Nothing changed.']){
    fail=message;await click(copy.file);check(has(message));
  }
  fail='';await click('Back');await click(copy.admin);
  fail='We couldn’t open your browser. Check your default browser and try again.';
  await click('Open Audience');check(has(fail));
  stage('complete');
}
run().catch(()=>{ /* Only the non-sensitive stage name leaves the browser. */ });
