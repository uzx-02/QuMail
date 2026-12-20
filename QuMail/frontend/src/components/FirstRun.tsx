import { useEffect, useRef, useState } from 'react';
import { ArrowRight, Check, ChevronLeft, KeyRound, ShieldCheck, Users } from 'lucide-react';
import { api } from '../lib/api';
import { firstRunCopy } from '../lib/i18n';
import type { LanguageOption } from '../types';
import './FirstRun.css';

type Screen = 'loading'|'welcome'|'join'|'paste'|'manual'|'request'|'review'|'server'|
  'signin'|'waiting'|'result'|'guide'|'share'|'settings'|'leave'|'replace'|'help'|'serverGuide';
type Setup = {
  success?: boolean; message?: string; notice?: string; clientId?: string; configured?: boolean;
  server?: string; name?: string; checksum?: string; handle?: string; ready?: boolean;
  invitation?: string; signedOut?: boolean;
};
type Props = {
  settingsMode: boolean; signedIn: boolean; language?: LanguageOption;
  onClose: () => void; onSignIn: (email: string, name?: string, provider?: string) => Promise<void>;
  onCompose: () => void; onTour: () => void; onReset: () => void;
  onExperimental?: () => void;
};
type Progress = { chapter: number; done: string[] };
const progressKey = 'firstRunGuideV1';

export async function groupRequest(action: string, data: Record<string, unknown> = {}): Promise<Setup> {
  try {
    const result = await window.pywebview?.api?.groupSetup(action, data);
    if (result) return result;
  } catch { /* Do not expose bridge arguments or exception text. */ }
  return {success: false, message: 'Open the Windows app to finish setup.'};
}

export function FirstRun({settingsMode, signedIn, language, onClose, onSignIn, onCompose, onTour, onReset, onExperimental}: Props) {
  const c = firstRunCopy(language);
  const [page, setPage] = useState<Screen>('loading');
  const [previous, setPrevious] = useState<Screen>('welcome');
  const [status, setStatus] = useState<Setup>({});
  const [review, setReview] = useState<Setup>({});
  const [invite, setInvite] = useState<Setup>({});
  const [server, setServer] = useState('');
  const [name, setName] = useState('');
  const [confirmed, setConfirmed] = useState(false);
  const [accepted, setAccepted] = useState(false);
  const [admin, setAdmin] = useState(false);
  const [replace, setReplace] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [ready, setReady] = useState(false);
  const [progress, setProgress] = useState<Progress>({chapter: 0, done: []});
  const dialog = useRef<HTMLDialogElement>(null);
  const title = useRef<HTMLHeadingElement>(null);
  const attempt = useRef(0);
  const timer = useRef<number | undefined>(undefined);
  const writing = useRef(Promise.resolve(true));
  const chapter = c.chapters[progress.chapter];
  const isChecked = (key: string) => progress.done.includes(key);
  const canClose = signedIn || page === 'result';

  function go(next: Screen) {
    setError(''); setNotice(''); setInvite({}); setPage(next);
  }
  function saveProgress(next: Progress) {
    setProgress(next);
    localStorage.setItem(progressKey, JSON.stringify(next));
    writing.current = writing.current.then(() => api.saveSettings({[progressKey]:next}));
  }
  function mark(key: string, checked = true) {
    const done = progress.done.filter(k => k !== key);
    if (checked) done.push(key);
    saveProgress({...progress, done});
  }
  useEffect(() => {
    let live = true;
    const modal = dialog.current!;
    modal.showModal();
    Promise.all([groupRequest('status'), api.getSettings()]).then(([info, settings]) => {
      if (!live) return;
      const stored = JSON.parse(localStorage.getItem(progressKey) || 'null') || settings[progressKey];
      if (stored && Number.isInteger(stored.chapter) && c.chapters[stored.chapter] && Array.isArray(stored.done))
        setProgress(stored);
      setStatus(info); setServer(info.server || ''); setName(info.name || '');
      go(settingsMode ? 'settings' : info.configured ? 'signin' : 'welcome');
      setError(info.notice || info.message || '');
    }).catch(() => { if (live) go('welcome'); });
    return () => {
      live = false; modal.close(); attempt.current++;
      if (timer.current) { clearTimeout(timer.current); void api.cancelGoogleAuth(); }
      void groupRequest('cancel');
    };
  }, []);
  useEffect(() => {
    title.current?.focus();
    if (dialog.current) dialog.current.scrollTop = 0;
  }, [page, progress.chapter]);
  useEffect(() => {
    if (!invite.invitation) return;
    const hide = () => setInvite({});
    const id = window.setTimeout(hide, 60000);
    document.addEventListener('visibilitychange', hide);
    return () => { clearTimeout(id); document.removeEventListener('visibilitychange', hide); };
  }, [invite]);

  async function request(action:string, data:Record<string,unknown> = {}) {
    if (busy) return;
    setBusy(true); setError(''); setNotice('');
    const r = await groupRequest(action, data);
    setBusy(false);
    if (!r.success) { setError(r.message || c.errors.invalid); return; }
    return r;
  }
  async function inspect(method:'paste'|'file'|'manual'|'address', data:Record<string,unknown> = {}) {
    const result = await request(method, data);
    if (!result) return;
    setReview(result); setConfirmed(false);
    setServer(result.server || ''); setName(result.name || '');
    go(method === 'address' ? 'server' : 'review');
  }
  async function finishSetup(skip:boolean) {
    const result = await request('save', {handle:review.handle, server:server.trim(), skip, confirmed, replace});
    if (!result) return;
    const info = await groupRequest('status');
    setStatus(info); setServer(info.server || ''); setReview({}); setReplace(false);
    if (result.signedOut) { onReset(); return; }
    if (admin) {
      saveProgress({chapter:4,done:[...new Set([...progress.done,'import'])]});
      go('guide');
      if (signedIn && info.server) {
        const enrollment = await request('enroll');
        if (!enrollment?.ready) { setError(c.errors.enrollment); return; }
        setNotice('This device has joined the group.');
      } else setNotice('Google setup saved.');
      return;
    }
    if (signedIn && info.server) { await resultPage(info); return; }
    go('signin');
  }
  async function resultPage(info: Setup) {
    setReady(false);
    go('result');
    if (info.server) {
      setBusy(true);
      const enrolled = await groupRequest('enroll');
      setReady(!!enrolled.ready); setBusy(false);
      if (!enrolled.ready) setError(c.errors.enrollment);
    }
  }
  function stop(message:string) {
    attempt.current++;
    clearTimeout(timer.current); timer.current = undefined;
    void api.cancelGoogleAuth();
    go('signin'); setError(message);
  }
  async function login() {
    if (!status.configured) {setError(c.errors.missing); return;}
    if (!navigator.onLine) {setError(c.errors.offline); return;}
    const id = ++attempt.current;
    go('waiting');
    timer.current = window.setTimeout(() => stop(c.errors.timeout), 300000);
    try {
      const r = await api.signInWithGoogle();
      if (id !== attempt.current) return;
      clearTimeout(timer.current); timer.current = undefined;
      if (!r.success || !r.account) {
        go('signin'); setError(r.message || c.errors.generic); return;
      }
      setBusy(true);
      await onSignIn(r.account.email, r.account.displayName, r.account.provider);
      setBusy(false);
      if (admin) {
        mark('tested'); go('guide'); setNotice('Google sign-in worked.'); return;
      }
      await resultPage(status);
    } catch {
      if (id === attempt.current) {setBusy(false); go('signin'); setError(c.errors.generic);}
    }
  }
  async function copy(value:string) {
    try {
      await navigator.clipboard.writeText(value);
      setNotice('Copied.'); setError('');
    } catch { setError('Select the text and copy it manually.'); }
  }
  function back() {
    if (busy) return;
    if (page === 'result' && signedIn) {onClose(); return;}
    if (page === 'waiting') {stop(c.errors.cancel); return;}
    if (page === 'help' || page === 'request') {go(previous); return;}
    if (page === 'review' || page === 'server') {
      void groupRequest('cancel'); setReview({});
      go(admin ? 'guide' : page === 'server' && signedIn ? 'settings' : 'join'); return;
    }
    if (page === 'paste' || page === 'manual') {go('join'); return;}
    if (page === 'share' || page === 'serverGuide' || (page === 'signin' && admin)) {go('guide'); return;}
    if (page === 'leave' || page === 'replace') {go('settings');return;}
    if (page === 'settings' && signedIn) {onClose(); return;}
    setAdmin(false); setReplace(false);
    go(settingsMode ? 'settings' : 'welcome');
  }
  function help(next:'help'|'request') {setPrevious(page);go(next);}
  const titles: Record<Screen,string> = {
    loading:'Opening setup…', welcome:'QuMail', join:c.connect, paste:c.paste, manual:c.manual,
    request:'Ask your group admin', review:'Review your setup', server:'Confirm your group server address',
    signin:'Sign in to Gmail', waiting:'Finish signing in in your browser.', result:ready ? 'Protected mail is ready' : 'Signed in',
    guide:chapter.title, share:c.share, settings:'Group setup', leave:'Leave this group?', replace:'Replace Google setup?',
    help:'Help with Google sign-in', serverGuide:'Set up your group server',
  };
  const mustCheck = Boolean(review.server && review.checksum);
  const button = (label:string, click:()=>unknown, primary=false, disabled=false) =>
    <button type="button" className={primary?'primary':''} disabled={busy || disabled} onClick={click}>{label}</button>;
  const external = (id:string, label:string) =>
    <button type="button" disabled={busy} onClick={()=>request('open',{page:id})}>{label} ↗<small>Opens in your browser</small></button>;
  const details = (s:Setup) => <dl>
    {s.name && <><dt>Group</dt><dd>{s.name}</dd></>}
    <dt>Client ID</dt><dd>{s.clientId}</dd>
    <dt>{c.server}</dt><dd>{s.server || 'No group server address yet'}</dd>
    {s.checksum && <><dt>Confirmation code</dt><dd className="check">{s.checksum}</dd></>}
  </dl>;
  const warning = <aside><p>{c.warning}</p><details><summary>Show Google steps</summary><p>{c.steps}</p></details></aside>;
  const leave = async () => {
    if (!await request('leave')) return;
    saveProgress({chapter:0,done:[]}); await writing.current;
    onReset();
  };
  return <dialog data-screen={page} className="first-run" ref={dialog} aria-labelledby="setup-title"
    onCancel={event=>{event.preventDefault();back();}} onKeyDown={e=>e.stopPropagation()}>
    <header><span><ShieldCheck size={20}/> Research preview</span>
      {canClose && !busy && page!=='waiting' && button('Close',onClose)}</header>
    <main>
      {page==='guide' && <small>Chapter {progress.chapter+1} of 5 · {progress.done.length} completed tasks</small>}
      {['join','server','signin'].includes(page) && !admin && <small>Step {['join','server','signin'].indexOf(page)+1} of 3</small>}
      <h1 id="setup-title" tabIndex={-1} ref={title}>{titles[page]}</h1>
      {error && <div role="alert">{error}</div>}
      {notice && <p role="status">{notice}</p>}
      {page==='welcome' && <>
        <p>{c.welcome}<br/>{c.protect}<br/>{c.need}</p>
        <details><summary>What is a group?</summary><p>{c.group}</p></details>
        <button className="choice primary" onClick={()=>go('join')}><Users/><span>{c.join}<small>I have setup details from someone I trust.</small></span><ArrowRight/></button>
        <button className="choice" onClick={()=>{setAdmin(true);go('guide');}}><KeyRound/><span>{c.admin}<small>I’m setting this up for myself or others.</small></span><ArrowRight/></button>
        {status.configured && button('Use saved setup',()=>go('signin'))}
        {onExperimental && button('Experimental accounts',onExperimental)}
      </>}
      {page==='join' && <>
        <p>Use the invitation code your group admin sent you. Never enter your Gmail password here.</p>
        {button(c.paste,()=>go('paste'),true)}
        {button(c.file,()=>inspect('file'))}
        {button(c.manual,()=>go('manual'))}
        {button("I don't have one",()=>help('request'))}
        <aside>{c.safety}</aside>
      </>}
      {page==='request' && <>
        <textarea aria-label="Request to your admin" readOnly value={c.request}/>
        {button('Copy message',()=>copy(c.request),true)}
      </>}
      {(page==='paste'||page==='manual') && <form autoComplete="off" onSubmit={e=>{
        e.preventDefault();
        const data = Object.fromEntries(new FormData(e.currentTarget).entries());
        e.currentTarget.reset();
        void inspect(page,data);
      }}>
        {page==='paste' ? <label>Paste the whole code once.<input name="code" type="password" required autoComplete="off" spellCheck={false}/></label>
          : <><label>Client ID<input name="clientId" required spellCheck={false}/></label>
            <label>Client secret<input name="secret" type="password" required autoComplete="new-password"/></label></>}
        <button className="primary" disabled={busy}>{page==='paste'?'Review invitation':'Review details'}</button>
        {error && button('Request another code',()=>help('request'))}
      </form>}
      {page==='review' && <>
        {details(review)}
        <p>{admin ? 'Check the Client ID against the Desktop app you created in Google Cloud.' :
          'Confirm these details with your admin through a channel you trust. A valid code doesn’t prove who sent it.'}</p>
        {mustCheck && <><aside>{c.why}</aside><label><input type="checkbox" checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}/>{c.check}</label></>}
        {button('Confirm details',()=>admin?finishSetup(true):go('server'),true,mustCheck&&!confirmed)}
        {button('Cancel',back)}
      </>}
      {page==='server' && <>
        <p>QuMail uses this address to find the keys that protect your messages.</p>
        <label>{c.server}<small>{c.helper}</small>
          <input type="url" spellCheck={false} readOnly={mustCheck} value={server} onChange={e=>setServer(e.target.value)}/></label>
        <p>Check this address with your admin. Continuing contacts this server without sending your account details.</p>
        {button('Check and continue',()=>finishSetup(false),true,!server.trim())}
        <p>{c.skip}</p>{button('Skip for now',()=>finishSetup(true))}
      </>}
      {page==='signin' && <>
        <p>Google will open in your browser. Google will ask for broad access to your Gmail, including permission to read, send and permanently delete mail.</p>
        {warning}
        <p>{status.server ? 'After sign-in, QuMail will share your email address, device ID, public keys and proof of sign-in with '+status.server+'.' : 'No group server address yet'}</p>
        <label><input type="checkbox" checked={accepted} onChange={e=>setAccepted(e.target.checked)}/>I have read and agree to the <a href="/terms-and-conditions.html" target="_blank" rel="noopener noreferrer">Terms &amp; Conditions</a> and <a href="/privacy-policy.html" target="_blank" rel="noopener noreferrer">Privacy Policy</a>.</label>
        {!accepted && <small>Please read the terms and privacy policy before deciding whether to continue.</small>}
        {button(error?'Try again':'Sign in with Google',login,true,!accepted)}
        {button('Change setup',()=>go('settings'))}
        {!status.server && button('Add group server address',()=>inspect('address'))}
        {button('Help with Google sign-in',()=>help('help'))}
      </>}
      {page==='waiting' && <>{button('Cancel sign-in',()=>stop(c.errors.cancel))}</>}
      {page==='help' && <>
        {warning}
        <p>Google didn’t accept this setup? Check both Google sign-in details with your organizer.</p>
        {button('Review setup',()=>go('settings'))}
        <p>Permission expired? Sign in again to reconnect Gmail.</p>
        <p>Account not on the tester list? {c.errors.tester}</p>
        {button('Copy request',()=>copy('Please add my Gmail address as a tester.'))}
        <p>Work or school account blocked? {c.errors.organization}</p>
        {button('Choose another account',()=>go(status.configured?'signin':'join'))}
        <p>100-user limit reached? {c.errors.limit}</p>
        {button('Copy message for admin',()=>copy(c.errors.limit))}
        <p>{c.errors.partial}</p>
        {button('Try again',()=>go(status.configured?'signin':'join'))}
      </>}
      {page==='result' && <>
        {busy ? <p role="status">Connecting this device to your group…</p> : ready ? <>
          <p>{c.first}</p><p>Before sharing private information, compare key details with your recipient by phone.</p>{button('Compose',onCompose,true)}{button('Show me around',onTour)}
        </> : status.server ? button('Retry joining',()=>resultPage(status),true) :
          <><p>{c.signed}</p>{button('Add group server address',()=>inspect('address'),true)}</>}
        {button('Open inbox',onClose)}
      </>}
      {page==='settings' && <>
        {status.notice && <aside>{status.notice}</aside>}
        {status.configured ? <>
          {details(status)}
          {!status.server && button('Add group server address',()=>inspect('address'),true)}
          {button('Replace Google setup',()=>go('replace'))}
          {button('Remove Google setup',()=>go('leave'))}
          {button('Leave group and join another',()=>go('leave'))}
          {external('manage','Manage Google Permissions')}
        </> : <><p>{c.errors.missing}</p>{button('Add Google setup',()=>{setReplace(true);setAdmin(false);go('join');},true)}</>}
        {button('Open group setup guide',()=>{setAdmin(true);go('guide');})}
        {status.configured && button('Invite your members',()=>{setAdmin(true);go('share');})}
      </>}
      {(page==='leave'||page==='replace') && <>
        <p>This affects every account in this Windows profile. Your saved mail, keys, trusted contacts and drafts stay here. Check Outbox before changing groups.</p>
        <p>Leaving signs you out locally and removes the active Google setup and group server address. It does not revoke Google access or delete records from your group server.</p>
        {page==='leave' ? button('Leave and sign out',leave,true) : button('Replace and sign out',()=>{setReplace(true);setAdmin(false);go('join');},true)}
        {button('Cancel',back)}
      </>}
      {page==='guide' && <>
        <p>{c.adminIntro}</p><p>Check the project name at the top of each Google page.</p>
        <progress max={5} value={progress.chapter+1} aria-label="Guide chapter"/>
        {progress.chapter===4 && <>
          <p>{status.configured?'Google setup saved.':'Import your Windows sign-in file first.'}</p>
          {button('Test Google sign-in',()=>{setAccepted(false);go('signin');},true,!status.configured)}
          {isChecked('tested') && <p><Check/>Google sign-in worked.</p>}
          <p>{c.publish}</p><aside>{c.limits}</aside>
        </>}
        {chapter.items.map(([id,label,description])=>{
          const key = progress.chapter+'-'+id;
          return <section key={key}><p>{description}</p>{external(id,label)}
            <label><input type="checkbox" checked={isChecked(key)} onChange={e=>mark(key,e.target.checked)}/>I’ve done this</label></section>;
        })}
        {progress.chapter===2 && <>
          <p>{c.permission}</p>
          {c.scopes.map(s=><section key={s}><code>{s}</code>
            <button aria-label={'Copy scope '+s} onClick={()=>copy(s)}>Copy scope</button></section>)}
        </>}
        {progress.chapter===3 && <>
          {status.configured && <>{details(status)}{button('Replace Google setup',()=>go('replace'))}</>}
          {!status.configured && button(c.file,()=>inspect('file'),true)}
        </>}
        {progress.chapter===4 && <>
          <label><input type="radio" name="publish" checked={isChecked('published')} onChange={()=>saveProgress({...progress,done:[...progress.done.filter(k=>k!=='trial'),'published']})}/>I published it</label>
          <label><input type="radio" name="publish" checked={isChecked('trial')} onChange={()=>saveProgress({...progress,done:[...progress.done.filter(k=>k!=='published'),'trial']})}/>Run a short trial</label>
          {button('Open group server guide',()=>go('serverGuide'))}
          {status.server ? <p>{status.server}</p> : button('Add group server address',()=>inspect('address'),false,!status.configured)}
        </>}
        <footer>{progress.chapter>0 && button('Previous chapter',()=>saveProgress({...progress,chapter:progress.chapter-1}))}
          {progress.chapter<4 ? button('Next',()=>saveProgress({...progress,chapter:progress.chapter+1}),true) :
            button('Share',()=>go('share'),true,!status.configured)}
        </footer>
        {button('Save and close',()=>{setAdmin(false);go(settingsMode?'settings':'welcome');})}
        {button('Start over',()=>{if(window.confirm('Reset checklist progress only?')) saveProgress({chapter:0,done:[]});})}
      </>}
      {page==='serverGuide' && <ol>{c.serverSteps.map(step=><li key={step}>{step}</li>)}</ol>}
      {page==='share' && <>
        {!isChecked('published') && <p>For a trial, add each member as a tester before sharing.</p>}
        <aside>{c.safety}</aside>
        <p>{c.why} Signed invitations are planned. Check the confirmation code together by phone.</p>
        {details(status)}
        {!status.server && <p>Members will need your group server address before they can send protected messages.</p>}
        <label>Group name (optional, 40 characters)<input value={name} onChange={e=>{setName(e.target.value);setInvite({});}}/></label>
        {invite.invitation ? <>
          <strong>Confirmation code</strong><p className="check">{invite.checksum}</p>
          <textarea aria-label="Invitation code" readOnly spellCheck={false} value={invite.invitation}/>
          {button('Copy invitation code',()=>copy(invite.invitation!),true)}
          {button('Hide code',()=>setInvite({}))}
          <p>Send it privately. Tell members which developer email to expect. Clear your clipboard and its history when finished.</p>
        </> : button('Show invitation code',async()=>{const r=await request('invite',{name});if(r)setInvite(r);},true)}
        {button('Edit details',()=>go('settings'))}
        {button('Finish',()=>{if(signedIn)onClose();else{setAdmin(false);go('signin');}})}
      </>}
      {busy && <p aria-busy="true" role="status">Please wait…</p>}
      {page!=='welcome' && page!=='waiting' && page!=='result' && page!=='loading' && <footer>
        <button disabled={busy} onClick={back}><ChevronLeft size={16}/> Back</button>
        {page!=='help' && page!=='request' && button('Help',()=>help('help'))}
      </footer>}
    </main>
  </dialog>;
}
