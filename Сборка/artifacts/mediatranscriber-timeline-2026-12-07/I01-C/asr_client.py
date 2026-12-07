#!/usr/bin/python3
"""I01-C unprivileged client. Uses the accepted I01-A preparation and renderer.
The session capability is read from stdin, never an argument or log.
"""
import contextlib, fcntl, hashlib, json, os, re, signal, subprocess, sys, threading, time, uuid
from pathlib import Path
HOME=Path.home(); A=HOME/'MediaTranscriber/I01'; sys.path.insert(0,str(A))
import mediatranscriber as mt
PIN='3feaf86e6db7bd89b3d5072e79eb1f705c62e98b7aab33bf7effa0322da78b85'
REMOTE_STATUS='/run/mbip-asr/status.json'; CAP=re.compile(r'[0-9a-f]{64}'); ID=re.compile(r'[0-9a-f]{32}')
ACTIONS={'asr-enter --drained','asr-heartbeat','asr-run','asr-cancel','asr-leave-q27','asr-leave-inkling','asr-leave-flash'}

def verify_A():
    if mt.digest(A/'mediatranscriber.py')!=PIN:raise mt.Blocked('I01-A source differs from accepted baseline')
def call(action,token='',attempt=None,timeout=25):
    if action not in ACTIONS:raise mt.Blocked('unknown controller action')
    data=''
    if action!='asr-enter --drained':
        if not CAP.fullmatch(token):raise mt.Blocked('missing ASR session capability')
        data=token
        if attempt is not None:
            if not ID.fullmatch(attempt):raise mt.Blocked('invalid attempt')
            data+=' '+attempt
        data+='\n'
    # A controller tick uses the same nonblocking MBIP lock as session commands.
    # Only the exact refusal BEFORE acquiring that lock proves no action occurred.
    # Never repeat an ambiguous transport failure, timeout, busy guard or worker result.
    contention='MBIP_REFUSED '+action.split()[0]+': Another operator transition holds the local lock'
    deadline=time.monotonic()+12
    while True:
        remaining=deadline-time.monotonic()
        p=subprocess.run(mt.SSH+['sudo -n /usr/local/sbin/mbip-backend '+action],input=data,text=True,capture_output=True,timeout=timeout)
        if p.returncode==0:return p.stdout.strip()
        if (action!='asr-heartbeat' and p.returncode==1 and not p.stdout.strip()
                and p.stderr.strip()==contention and remaining>0
                and time.monotonic()<deadline):
            time.sleep(min(0.25,max(0,deadline-time.monotonic())))
            if time.monotonic()<deadline:continue
        raise mt.Blocked((p.stderr or p.stdout or 'MBIP refused').strip()[:600])
def status():
    s=subprocess.check_output(mt.SSH+['if test -f '+REMOTE_STATUS+'; then cat '+REMOTE_STATUS+'; else printf \'{"phase":"LLM"}\\n\'; fi'],text=True,timeout=15)
    r=json.loads(s);return r

def session_ready(session):
    s=status()
    if s.get('session')!=session or s.get('phase')!='ASR_READY':raise mt.Blocked('ASR session is not ready: '+str(s.get('phase')))
    return s

def remote_result(a):
    p='/var/lib/ailab-i01c/results/'+a.id+'.json'
    r=subprocess.run(mt.SSH+['if test -f '+p+'; then cat '+p+'; else printf \'{}\\n\'; fi'],text=True,capture_output=True,timeout=15)
    if r.returncode:raise mt.Blocked('result proof unavailable')
    return json.loads(r.stdout)

def validate_proof(proof,a,session,boot):
    if proof.get('id')!=a.id or proof.get('session')!=session or proof.get('boot')!=boot or proof.get('status')!='ASR_READY':
        raise mt.Blocked('server did not confirm completed attempt and safe ASR_READY')
def fetch_candidate(a,m):
    for name in ('complete.json','segments.jsonl','W.log','telemetry.jsonl'):
        subprocess.run(mt.SCP+['llm:'+a.remote+'/'+name,str(a.work/name)],check=True,timeout=120)
    rows=mt.validate_result(m,mt.readjson(a.work/'complete.json'),a.work/'segments.jsonl')
    mt.atomic(a.work/'candidate.md',mt.markdown(m,rows));a.log('CANDIDATE_SHA256='+mt.digest(a.work/'candidate.md'));return rows

def publish(a,m,rows,proof,session,boot):
    validate_proof(proof,a,session,boot)
    # Revalidate source identity before committing the complete verified candidate.
    _,j=mt.load_job(a.yaml)
    media=Path(j['source']['path']) if j['source']['type']!='youtube' else next(a.work.glob('youtube.media.*'))
    if mt.digest(a.yaml)!=m['yaml_sha256'] or mt.digest(media)!=m['source_sha256']:raise mt.InputError('source or YAML changed after staging')
    candidate=a.work/'candidate.md';data=mt.markdown(m,rows)
    if not candidate.is_file() or candidate.read_bytes()!=data:raise RuntimeError('candidate changed')
    with (a.run/'publish.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX);a.check()
        mt.atomjson(a.run/'server-proof.json',proof)
        mt.atomjson(a.run/'publish-intent.json',{'id':a.id,'sha256':mt.digest(candidate)})
        mt.atomic(a.job/'transcript.md',data)
        a.state('SUCCESS','ASR_READY_CONFIRMED',sha256=mt.digest(a.job/'transcript.md'))

def stage_operational(a,m):
    # Reuse accepted I01-A transport and manifest, but do not stage executable code.
    free=int(a.capture(mt.SSH+["df -B1 --output=avail "+mt.REMOTE+" | tail -1"],"remote-space").read_text().strip())
    if free<m["audio_bytes"]*2+128*1024**2:raise mt.InputError("insufficient server space")
    if not ID.fullmatch(a.id) or a.remote!=mt.REMOTE+"/"+a.id:raise mt.Blocked("invalid attempt path")
    a.cmd(mt.SSH+["umask 077; mkdir -- "+a.remote])
    for f in (a.work/"audio.wav",a.work/"manifest.json"):
        a.cmd(mt.SCP+[str(f),"llm:"+a.remote+"/"+f.name])
    a.cmd(mt.SSH+["cd "+a.remote+" && chmod 600 audio.wav manifest.json && /usr/bin/python3 -IB /opt/ailab/mediatranscriber/worker.py verify"])
    a.state("PREPARED")
    a.log("Operational worker staging verified; no E01/E02 runtime dependency.")

def run_job(path,token,session):
    verify_A();p,j=mt.load_job(path);s=session_ready(session);boot=s['boot']
    with mt.joblock(p.parent):
        if (p.parent/'active.json').exists():
            old,prev=mt.current(p)
            if prev['state'] not in mt.TERMINAL and not mt.reconcile(old):raise mt.Blocked('previous attempt is unresolved; inspect status')
        a=mt.Attempt(p,uuid.uuid4().hex);stop=threading.Event();thread=None;started=False;candidate=False;proof={}
        def cancel_handler(signum,frame):
            # Set local flag; preparation and publish use the existing cancellation checks.
            mt.atomic(a.run/'cancel',b'cancel\n');raise mt.Cancelled('local cancel')
        oldterm=signal.signal(signal.SIGTERM,cancel_handler);oldint=signal.signal(signal.SIGINT,cancel_handler)
        def beat():
            while not stop.is_set():
                try:
                    subprocess.run(mt.SSH+['touch '+a.remote+'/heartbeat'],timeout=8,check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                except Exception:pass
                stop.wait(5)
        try:
            m=mt.prepare_audio(j,a);stage_operational(a,m);a.log('I01-C: staged; using admitted ASR session, not legacy operator window')
            session_ready(session);a.check();subprocess.run(mt.SSH+['touch '+a.remote+'/heartbeat'],check=True,timeout=10)
            thread=threading.Thread(target=beat,daemon=True);thread.start()
            a.state('ASR_PENDING','ASR_SESSION',session=session,boot=boot);started=True;call('asr-run',token,a.id);a.state('ASR_RUNNING','ASR_SESSION',session=session,boot=boot)
            end=time.monotonic()+31*60
            while time.monotonic()<end:
                a.check();proof=remote_result(a)
                if proof:break
                remote=status()
                if remote.get('session')!=session or remote.get('phase')=='RECOVERY_REQUIRED':raise mt.Blocked('ASR session changed or recovery required')
                time.sleep(2)
            if not proof:raise mt.Blocked('server terminal proof missing')
            a.log('SERVER_TERMINAL '+str(proof.get('status')))
            if proof.get('status')!='ASR_READY':
                a.state('CANCELLED' if proof.get('status')=='CANCELLED' else 'FAILED','SERVER_RECOVERY');return 5 if proof.get('status')=='CANCELLED' else 4
            rows=fetch_candidate(a,m);candidate=True;publish(a,m,rows,proof,session,boot);return 0
        except (mt.Cancelled,KeyboardInterrupt):
            mt.atomic(a.run/'cancel',b'cancel\n')
            try:call('asr-cancel',token)
            except Exception:a.log('server cancel not acknowledged; lease watchdog remains authoritative')
            a.state('CANCELLED','SERVER_RECOVERY');return 5
        except Exception as e:
            a.log(repr(e))
            if started and not proof:
                # No retry of the GPU attempt; request own cancellation and retain diagnostics.
                try:call('asr-cancel',token)
                except Exception:pass
                # If decoding already completed, preserve a valid candidate, never publish without proof.
                try:fetch_candidate(a,mt.readjson(a.work/'manifest.json'));candidate=True
                except Exception:pass
                a.state('RECOVERY_REQUIRED','UNCONFIRMED',candidate=candidate,session=session,boot=boot);return 6
            if isinstance(e,mt.InputError):a.state('INPUT_ERROR','UNCHANGED');return 2
            a.state('FAILED','ASR_READY_CONFIRMED' if proof.get('status')=='ASR_READY' else 'UNCHANGED',candidate=candidate);return 4
        finally:
            stop.set()
            if thread:thread.join(timeout=10)
            signal.signal(signal.SIGTERM,oldterm);signal.signal(signal.SIGINT,oldint)

def recover(path):
    verify_A();p,j=mt.load_job(path)
    with mt.joblock(p.parent):
        a,s=mt.current(p)
        if mt.reconcile(a):return 0
        if s.get('state') in mt.TERMINAL:return 0
        if not s.get('session') or not s.get('boot'):raise mt.Blocked('attempt is not an I01-C recoverable attempt')
        proof=remote_result(a)
        if proof.get('status')=='ASR_READY' and not (a.run/'cancel').exists():
            m=mt.readjson(a.work/'manifest.json');rows=fetch_candidate(a,m);publish(a,m,rows,proof,s['session'],s['boot']);return 0
        server=status()
        if server.get('session')==s['session'] and server.get('phase')!='LLM':raise mt.Blocked('server still owns this session; wait for recovery')
        if server.get('phase')!='LLM':raise mt.Blocked('another session or unknown state; no change')
        a.state('CANCELLED' if (a.run/'cancel').exists() or proof.get('status')=='CANCELLED' else 'FAILED','SERVER_SESSION_CLOSED',reason='no valid success proof; previous transcript retained');return 4

def main():
    os.umask(0o077);verb=sys.argv[1] if len(sys.argv)>1 else ''
    try:
        if verb=='status' and len(sys.argv)==2:print(json.dumps(status()));return 0
        if verb=='enter' and len(sys.argv)==2:print(call('asr-enter --drained'));return 0
        if verb in ('heartbeat','cancel','leave-q27','leave-inkling','leave-flash') and len(sys.argv)==2:
            print(call('asr-'+verb,sys.stdin.read(80).strip()));return 0
        if verb=='recover' and len(sys.argv)==3:return recover(sys.argv[2])
        if verb=='transcribe' and len(sys.argv)==4 and ID.fullmatch(sys.argv[2]):return run_job(sys.argv[3],sys.stdin.read(80).strip(),sys.argv[2])
        raise mt.Blocked('invalid ASR client command')
    except Exception as e:print('ASR_CLIENT_REFUSED '+str(e)[:600],file=sys.stderr);return 3
if __name__=='__main__':sys.exit(main())
