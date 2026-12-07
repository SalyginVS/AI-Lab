#!/usr/bin/python3
"""I01-A: local preparation, verified staging and publication after operator window."""
import argparse, contextlib, datetime, fcntl, hashlib, json, math, os, re, shutil, subprocess, sys, time, uuid, wave
from pathlib import Path
import yaml
BASE=Path.home()/"MediaTranscriber"
CODE=BASE/"I01"
JOBS=BASE/"jobs"
REMOTE="/srv/ai-test/MediaTranscriber-I01"
PROFILE="whisper-large-v3-fp16/v1"
REV="edaa852ec7e145841d8ffdb056a99866b5f0a478"
SSH=["ssh","-T","-o","BatchMode=yes","-o","StrictHostKeyChecking=yes","llm"]
SCP=["scp","-q","-o","BatchMode=yes","-o","StrictHostKeyChecking=yes"]
LANG={"ru":{"ru","rus"},"uk":{"uk","ukr"},"en":{"en","eng"}}
TERMINAL={"SUCCESS","INPUT_ERROR","FAILED","CANCELLED","BLOCKED"}
class InputError(Exception): pass
class Cancelled(Exception): pass
class Blocked(Exception): pass

class Loader(yaml.SafeLoader):
    def compose_node(self,parent,index):
        if self.check_event(yaml.AliasEvent): raise InputError("YAML aliases unsupported")
        return super().compose_node(parent,index)
def unique_mapping(loader,node):
    result={}
    for k,v in node.value:
        key=loader.construct_object(k)
        if not isinstance(key,str) or key in result: raise InputError("invalid or duplicate YAML key")
        result[key]=loader.construct_object(v)
    return result
Loader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,unique_mapping)

def digest(p):
    with Path(p).open("rb") as f: return hashlib.file_digest(f,"sha256").hexdigest()
def atomic(p,data):
    p=Path(p); tmp=p.with_name("."+p.name+"."+uuid.uuid4().hex)
    try:
        with tmp.open("xb") as f: f.write(data); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,p)
        fd=os.open(p.parent,os.O_RDONLY|os.O_DIRECTORY)
        try: os.fsync(fd)
        finally: os.close(fd)
    finally: tmp.unlink(missing_ok=True)
def atomjson(p,obj): atomic(p,(json.dumps(obj,ensure_ascii=False,indent=2)+"\n").encode())
def readjson(p): return json.loads(Path(p).read_text(encoding="utf-8"))
def stamp(): return datetime.datetime.now(datetime.timezone.utc).isoformat()

def load_job(path):
    p=Path(path).expanduser().resolve(strict=True)
    if not p.is_file() or p.parent==JOBS.resolve() or not p.parent.is_relative_to(JOBS.resolve()):
        raise InputError("YAML must be in an individual folder under ~/MediaTranscriber/jobs")
    if p.stat().st_size>65536: raise InputError("YAML too large")
    try: j=yaml.load(p.read_text(encoding="utf-8"),Loader=Loader)
    except yaml.YAMLError as e: raise InputError("invalid YAML") from e
    if not isinstance(j,dict) or set(j)-{"version","source","language","audio_stream"} or type(j.get("version")) is not int or j["version"]!=1:
        raise InputError("schema: version: 1, source, language, optional audio_stream")
    if not isinstance(j.get("language"),str) or j["language"] not in LANG:
        raise InputError("initial I01-A language codes: ru, uk, en")
    s=j.get("source")
    if not isinstance(s,dict) or s.get("type") not in ("video","audio","youtube"): raise InputError("invalid source type")
    typ=s["type"]; key="url" if typ=="youtube" else "path"
    if set(s)!={"type",key} or not isinstance(s[key],str) or not s[key]: raise InputError("one source required")
    if "audio_stream" in j and (type(j["audio_stream"]) is not int or j["audio_stream"]<0):
        raise InputError("audio_stream must be a nonnegative absolute index")
    if typ=="youtube":
        if not re.fullmatch(r"https://(?:(?:www\.)?youtube\.com/watch\?v=|youtu\.be/)[A-Za-z0-9_-]{11}",s["url"]):
            raise InputError("use canonical single-video HTTPS URL")
    else:
        try: media=(p.parent/s[key]).resolve(strict=True)
        except OSError as e: raise InputError("source missing") from e
        if not media.is_file(): raise InputError("source is not a regular file")
        s["path"]=str(media)
    return p,j

def choose_stream(meta,j):
    audio=[s for s in meta["streams"] if s.get("codec_type")=="audio"]
    if j["source"]["type"] in ("video","youtube") and not any(s.get("codec_type")=="video" for s in meta["streams"]):
        raise InputError("no video stream")
    if not audio: raise InputError("no audio stream")
    if "audio_stream" in j:
        for s in audio:
            if s["index"]==j["audio_stream"]: return s
        raise InputError("explicit index does not identify audio")
    if len(audio)==1: return audio[0]
    match=[s for s in audio if s.get("tags",{}).get("language","").lower() in LANG[j["language"]]]
    if len(match)==1: return match[0]
    default=[s for s in match if s.get("disposition",{}).get("default")==1]
    if len(default)==1: return default[0]
    raise InputError("ambiguous audio; specify audio_stream: "+json.dumps(
        [{"index":s["index"],"tags":s.get("tags",{}),"default":s.get("disposition",{}).get("default")} for s in audio],ensure_ascii=False))

class Attempt:
    def __init__(self,p,id):
        self.yaml=p; self.job=p.parent; self.id=id
        self.run=self.job/"runs"/id; self.work=self.job/".work"/id; self.remote=REMOTE+"/"+id
        self.run.mkdir(mode=0o700,parents=True,exist_ok=True); self.work.mkdir(mode=0o700,parents=True,exist_ok=True)
    def log(self,msg):
        with (self.run/"run.log").open("a",encoding="utf-8") as f:
            f.write(stamp()+" "+msg+"\n"); f.flush(); os.fsync(f.fileno())
        print(msg,flush=True)
    def state(self,status,recovery="UNCHANGED",**extra):
        d={"id":self.id,"state":status,"recovery":recovery,"time":stamp(),**extra}
        atomjson(self.run/"state.json",d); atomjson(self.job/"active.json",d); self.log(status+" recovery="+recovery)
    def check(self):
        if (self.run/"cancel").exists(): raise Cancelled("cancel requested")
    def cmd(self,args,out=None):
        self.check()
        with (self.run/"process.log").open("ab") as err:
            p=subprocess.Popen(args,stdout=out,stderr=err,start_new_session=True)
            try:
                while p.poll() is None: self.check(); time.sleep(.2)
            except BaseException:
                p.terminate()
                try: p.wait(timeout=5)
                except subprocess.TimeoutExpired: p.kill(); p.wait()
                raise
            if p.returncode: raise RuntimeError(f"{Path(args[0]).name}: rc={p.returncode}; see process.log")
    def capture(self,args,name):
        p=self.work/name
        with p.open("wb") as f: self.cmd(args,f)
        return p

@contextlib.contextmanager
def joblock(job):
    with (job/".job.lock").open("a") as f:
        try: fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError: raise Blocked("job already running")
        yield

def download_youtube(j,a):
    exe=shutil.which("yt-dlp")
    if not exe: raise InputError("yt-dlp unavailable; use an authorized local export")
    url=j["source"]["url"]; video_id=url.rsplit("=",1)[-1].rsplit("/",1)[-1]
    opts=[exe,"--ignore-config","--no-playlist","--no-cookies","--no-cookies-from-browser","--no-cache-dir"]
    meta=readjson(a.capture(opts+["--skip-download","--dump-single-json",url],"youtube-info.json"))
    if meta.get("id")!=video_id or meta.get("_type")=="playlist" or meta.get("is_live") or meta.get("was_live"):
        raise InputError("single non-live video required")
    if meta.get("availability") not in ("public","unlisted"):
        raise InputError("source access not confirmed; no restriction bypass")
    # Only an explicitly labelled original-language progressive audiovisual format.
    candidates=[f for f in meta.get("formats",[]) if f.get("vcodec") not in (None,"none") and f.get("acodec") not in (None,"none")
        and str(f.get("language","")).lower() in LANG[j["language"]] and "original" in str(f.get("format_note","")).lower()
        and f.get("protocol") in ("http","https") and not f.get("has_drm")]
    if not candidates: raise InputError("original-language continuous format not verified; use local authorized export")
    chosen=max(candidates,key=lambda f:f.get("tbr") or 0); fid=chosen.get("format_id","")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+",fid): raise InputError("invalid format ID")
    a.cmd(opts+["-f",fid,"-o",str(a.work/"youtube.media.%(ext)s"),url])
    files=list(a.work.glob("youtube.media.*"))
    if len(files)!=1 or files[0].suffix in (".part",".ytdl"): raise InputError("download incomplete")
    return files[0],float(meta["duration"]),video_id

# Conservative repair policy: small positive sample-exact gaps only.
TIMELINE_MAX_GAP_SECONDS = .002
TIMELINE_MAX_TOTAL_SECONDS = .010

def timeline_padding(frames,sr,first):
    """Map decoded frame coordinates to original sample positions; never trim."""
    cursor=decoded=0; pads=[]; total_pad=0
    for f in frames:
        pts=float(f["best_effort_timestamp_time"]); n=int(f["nb_samples"])
        exact=(pts-first)*sr; target=round(exact)
        if abs(exact-target)>max(.0000011*sr,1e-6):
            raise InputError("TIMELINE_UNVERIFIED: non-sample-aligned correction")
        gap=target-cursor
        if gap<0 or gap>round(sr*TIMELINE_MAX_GAP_SECONDS):
            raise InputError("TIMELINE_UNVERIFIED: overlap or excessive gap")
        if gap:
            total_pad+=gap
            if total_pad>round(sr*TIMELINE_MAX_TOTAL_SECONDS):
                raise InputError("TIMELINE_UNVERIFIED: excessive total correction")
            pads.append((decoded,gap))
        cursor=target+n; decoded+=n
    return pads,decoded,total_pad

def padded_audio(a,ffmpeg,media,idx,sr,frames,first,wav):
    pads,decoded,added=timeline_padding(frames,sr,first)
    if not pads: raise InputError("TIMELINE_UNVERIFIED: unexplained discontinuity")
    # Native-rate mono float PCM: downmix as usual, without resampling or trimming.
    # Exact insertion is performed before the normal 16 kHz conversion.
    raw=a.work/"timeline-native.f32"; fixed=a.work/"timeline-padded.f32"
    if shutil.disk_usage(a.work).free<(decoded*2+added)*4+128*1024**2:
        raise InputError("insufficient disk space for timeline correction")
    a.cmd([ffmpeg,"-nostdin","-v","error","-xerror","-i",str(media),"-map","0:"+str(idx),
           "-vn","-sn","-dn","-ac","1","-ar",str(sr),"-c:a","pcm_f32le","-f","f32le","-n",str(raw)])
    if raw.stat().st_size!=decoded*4:
        raise InputError("TIMELINE_UNVERIFIED: native decoded sample count")
    with raw.open("rb") as src, fixed.open("xb") as dst:
        cursor=0
        for boundary,gap in pads+[(decoded,0)]:
            remaining=(boundary-cursor)*4
            while remaining:
                a.check(); chunk=src.read(min(remaining,1024*1024))
                if not chunk: raise InputError("TIMELINE_UNVERIFIED: short native PCM")
                dst.write(chunk); remaining-=len(chunk)
            dst.write(bytes(gap*4)); cursor=boundary
        if src.read(1): raise InputError("TIMELINE_UNVERIFIED: excess native PCM")
    if fixed.stat().st_size!=(decoded+added)*4:
        raise InputError("TIMELINE_UNVERIFIED: padded sample count")
    a.log("TIMELINE_NORMALIZED "+json.dumps({"policy":"positive-sample-exact-v1","rate":sr,
        "offset_seconds":first,"decoded_samples":decoded,"inserted_samples":added,
        "gaps":[{"decoded_sample":b,"inserted_samples":g} for b,g in pads]}))
    a.cmd([ffmpeg,"-nostdin","-v","error","-xerror","-f","f32le","-ar",str(sr),"-ac","1",
           "-i",str(fixed),"-ac","1","-ar","16000","-c:a","pcm_s16le","-n",str(wav)])
    raw.unlink(); fixed.unlink()
    return added

def prepare_audio(j,a):
    a.state("PREPARING"); src=j["source"]
    youtube=None
    if src["type"]=="youtube":
        media,youtube_seconds,youtube=download_youtube(j,a)
    else: media=Path(src["path"])
    source_sha=digest(media); yaml_sha=digest(a.yaml)
    a.log("source="+str(media)+" sha256="+source_sha+" language="+j["language"])
    ffprobe=shutil.which("ffprobe"); ffmpeg=shutil.which("ffmpeg")
    if not ffprobe or not ffmpeg: raise InputError("ffmpeg/ffprobe missing")
    meta=readjson(a.capture([ffprobe,"-v","error","-show_format","-show_streams","-of","json",str(media)],"probe.json"))
    s=choose_stream(meta,j); idx=s["index"]; fmt=meta["format"]
    try: origin=float(fmt.get("start_time",0)); duration=float(fmt["duration"]); sr=int(s["sample_rate"])
    except (ValueError,KeyError,TypeError) as e: raise InputError("TIMELINE_UNVERIFIED: duration or sample rate") from e
    if not math.isfinite(duration) or duration<=0 or not math.isfinite(origin) or abs(origin)>.0001 or sr<=0:
        raise InputError("TIMELINE_UNVERIFIED: unsupported origin/duration")
    if "start_time" not in fmt and fmt.get("format_name") not in ("wav","flac"):
        raise InputError("TIMELINE_UNVERIFIED: missing container origin")
    if youtube is not None:
        video=[v for v in meta["streams"] if v.get("codec_type")=="video"]
        if len(video)!=1 or abs(float(video[0].get("start_time","nan")))>0.0001 or abs(duration-youtube_seconds)>1.0:
            raise InputError("TIMELINE_UNVERIFIED: YouTube export origin/duration")
        if not math.isfinite(float(video[0].get("start_time","nan"))):
            raise InputError("TIMELINE_UNVERIFIED: YouTube video start")
    if duration*32000>=4_000_000_000: raise InputError("PCM exceeds validated RIFF range")
    if shutil.disk_usage(a.work).free<duration*32000*3+128*1024**2: raise InputError("insufficient disk space")
    frames=readjson(a.capture([ffprobe,"-v","error","-select_streams",str(idx),"-show_frames",
        "-show_entries","frame=best_effort_timestamp_time,nb_samples","-of","json",str(media)],"frames.json")).get("frames",[])
    first=end=None; total=0; discontinuity=False
    for f in frames:
        try: pts=float(f["best_effort_timestamp_time"]); n=int(f["nb_samples"])
        except (ValueError,KeyError,TypeError) as e: raise InputError("TIMELINE_UNVERIFIED: missing decoded coordinates") from e
        if not math.isfinite(pts) or n<=0: raise InputError("TIMELINE_UNVERIFIED: bad frame")
        if first is None: first=pts
        if end is not None and abs(pts-end)>max(.0001,2/sr): discontinuity=True
        end=pts+n/sr; total+=n
    if first is None or first<-.0001 or end>duration+.15: raise InputError("TIMELINE_UNVERIFIED: frame bounds")
    wav=a.work/"audio.wav"
    added=0
    if discontinuity:
        added=padded_audio(a,ffmpeg,media,idx,sr,frames,first,wav)
    else:
        a.cmd([ffmpeg,"-nostdin","-v","error","-xerror","-i",str(media),"-map","0:"+str(idx),
               "-vn","-sn","-dn","-ac","1","-ar","16000","-c:a","pcm_s16le","-n",str(wav)])
    with wave.open(str(wav),"rb") as w:
        if (w.getnchannels(),w.getsampwidth(),w.getframerate(),w.getcomptype())!=(1,2,16000,"NONE"): raise RuntimeError("bad PCM")
        count=w.getnframes(); consumed=0
        while chunk:=w.readframes(65536): consumed+=len(chunk)
        if consumed!=count*2: raise RuntimeError("truncated PCM")
    seconds=count/16000
    if count<=0 or abs(seconds-(total+added)/sr)>(.000125 if discontinuity else .15) or abs(seconds-(end-first))>(.000125 if discontinuity else .15): raise InputError("TIMELINE_UNVERIFIED: sample count")
    if digest(media)!=source_sha or digest(a.yaml)!=yaml_sha: raise InputError("source or YAML changed")
    m={"id":a.id,"profile":PROFILE,"revision":REV,"language":j["language"],"source_name":("youtube:"+youtube if youtube is not None else media.name),"source_sha256":source_sha,
       "yaml_sha256":yaml_sha,"source_seconds":duration,"audio_stream":idx,"offset":max(0.,first-origin),"audio_samples":count,
       "audio_seconds":seconds,"audio_sha256":digest(wav),"audio_bytes":wav.stat().st_size}
    atomjson(a.work/"manifest.json",m); a.log("PCM_VERIFIED "+json.dumps(m,ensure_ascii=False)); return m

def stage(a,m):
    free=int(a.capture(SSH+["df -B1 --output=avail "+REMOTE+" | tail -1"],"remote-space").read_text().strip())
    if free<m["audio_bytes"]*2+128*1024**2: raise InputError("insufficient server space")
    a.cmd(SSH+["umask 077; mkdir -- "+a.remote])
    for f in (a.work/"audio.wav",a.work/"manifest.json",CODE/"worker.py",CODE/"supervisor.py"):
        a.cmd(SCP+[str(f),"llm:"+a.remote+"/"+f.name])
    a.cmd(SSH+["cd "+a.remote+" && chmod 600 audio.wav manifest.json worker.py supervisor.py && /usr/bin/python3 -I worker.py verify"])
    a.state("PREPARED"); a.log("Automatic GPU admission disabled. Awaiting owner-approved operator window.")

def hms(x):
    n=int(x); return f"{n//3600:02d}:{n//60%60:02d}:{n%60:02d}"
def escape_md(s): return re.sub(r"([\\\x60*_{}\[\]<>#|~])",r"\\\1",s.replace("\r"," ").replace("\n"," "))
def validate_result(m,c,path):
    for k in ("id","profile","revision","audio_sha256","audio_samples","language"):
        if c.get(k)!=m[k]: raise RuntimeError("result identity mismatch: "+k)
    if c.get("eof") is not True or c.get("segments_sha256")!=digest(path): raise RuntimeError("incomplete or corrupt result")
    rows=[]; prev=0.
    with path.open(encoding="utf-8",errors="strict") as f:
        for line in f:
            r=json.loads(line); a=r.get("start"); b=r.get("end"); t=r.get("text")
            if type(a) not in (float,int) or type(b) not in (float,int) or not math.isfinite(a) or not math.isfinite(b) or a<prev or a<0 or b<a or b>m["audio_seconds"]+.02 or not isinstance(t,str) or not t.strip():
                raise RuntimeError("invalid segment sequence or bounds")
            prev=a; rows.append(r)
    if len(rows)!=c.get("segments_count") or not rows: raise RuntimeError("empty or incomplete ASR; review required")
    return rows
def markdown(m,rows):
    out=["# Стенограмма","","Источник: "+escape_md(m["source_name"])+" · дорожка "+str(m["audio_stream"])+" · основной язык "+m["language"],
         "Длительность: "+hms(math.ceil(m["source_seconds"]))+" · время от начала источника · границы приблизительные",
         "Профиль: "+PROFILE+" · попытка: "+m["id"],""]
    for r in rows:
        start=math.floor(r["start"]+m["offset"]); end=math.ceil(min(m["source_seconds"],r["end"]+m["offset"]))
        out.append("["+hms(start)+"–"+hms(end)+"] "+escape_md(r["text"].strip()))
    return ("\n".join(out)+"\n").encode()
def publish(a,m,rows):
    data=markdown(m,rows); candidate=a.work/"candidate.md"; atomic(candidate,data)
    with (a.run/"publish.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX); a.check()
        atomjson(a.run/"publish-intent.json",{"id":a.id,"sha256":digest(candidate)})
        atomic(a.job/"transcript.md",data)
        a.state("SUCCESS","CONFIRMED",sha256=digest(a.job/"transcript.md"))
def reconcile(a):
    intent=a.run/"publish-intent.json"; target=a.job/"transcript.md"
    if intent.is_file() and target.is_file():
        x=readjson(intent)
        if x.get("id")==a.id and digest(target)==x.get("sha256"):
            a.state("SUCCESS","CONFIRMED",sha256=x["sha256"]); return True
    return False
def current(p):
    pointer=p.parent/"active.json"
    if not pointer.is_file(): raise InputError("no attempt")
    s=readjson(pointer)
    if not re.fullmatch(r"[0-9a-f]{32}",s["id"]): raise InputError("invalid attempt ID")
    return Attempt(p,s["id"]),s
def finish(a):
    ctl="/run/mediatranscriber-i01-a-"+a.id
    m=readjson(a.work/"manifest.json")
    rows=None
    # Preserve a structurally valid candidate even when restoration is unconfirmed.
    try:
        for name in ("complete.json","segments.jsonl","W.log","telemetry.jsonl"):
            subprocess.run(SCP+["llm:"+a.remote+"/"+name,str(a.work/name)],check=True,timeout=120)
        rows=validate_result(m,readjson(a.work/"complete.json"),a.work/"segments.jsonl")
        atomic(a.work/"candidate.md",markdown(m,rows))
        a.log("CANDIDATE_SHA256="+digest(a.work/"candidate.md"))
    except Exception as e: a.log("candidate unavailable: "+repr(e))
    try:
        cmd="test \"$(stat -c %u "+ctl+"/window.log)\" = 0 && test ! -e "+ctl+"/pending && cat "+ctl+"/window.log"
        log=subprocess.check_output(SSH+[cmd],timeout=15)
        atomic(a.run/"window.log",log)
        if b"ROLLBACK_SERVER_CONFIRMED" not in log: raise RuntimeError("no restoration marker")
        with (a.run/"pi-check.log").open("wb") as f:
            subprocess.run([str(Path.home()/".local/bin/ailab-pi"),"q27","--check"],stdout=f,stderr=subprocess.STDOUT,check=True,timeout=30)
    except Exception as e:
        a.log("restoration unconfirmed: "+repr(e)); a.state("RECOVERY_REQUIRED","UNCONFIRMED"); return 6
    if (a.run/"cancel").exists():
        a.state("CANCELLED","CONFIRMED"); return 5
    if b"ASR_EXIT 0" not in log or rows is None:
        a.state("FAILED","CONFIRMED"); return 4
    try:
        path,j=load_job(a.yaml)
        media=Path(j["source"]["path"]) if j["source"]["type"]!="youtube" else next(a.work.glob("youtube.media.*"))
        if digest(a.yaml)!=m["yaml_sha256"] or digest(media)!=m["source_sha256"]:
            raise InputError("source or YAML changed after staging")
        publish(a,m,rows); return 0
    except (Cancelled,KeyboardInterrupt):
        a.state("CANCELLED","CONFIRMED"); return 5
    except Exception as e:
        a.log(repr(e)); a.state("FAILED","CONFIRMED"); return 4
def main():
    os.umask(0o077); p=argparse.ArgumentParser()
    p.add_argument("action",choices=["run","prepare","operator","status","cancel","finish"]); p.add_argument("yaml")
    args=p.parse_args()
    try:
        path,j=load_job(args.yaml)
        if args.action=="status":
            a,s=current(path)
            try:
                with joblock(path.parent):
                    if s["state"] not in TERMINAL and reconcile(a): s=readjson(path.parent/"active.json")
            except Blocked: pass
            print(json.dumps(s,ensure_ascii=False,indent=2)); return 0
        if args.action=="cancel":
            a,s=current(path)
            with (a.run/"publish.lock").open("a") as lock:
                fcntl.flock(lock,fcntl.LOCK_EX)
                if reconcile(a) or s["state"] in TERMINAL: print("attempt already terminal"); return 0
                atomic(a.run/"cancel",b"cancel\n")
            try:
                subprocess.run(SSH+["test ! -d "+a.remote+" || touch "+a.remote+"/cancel"],timeout=10,check=True)
            except Exception: a.log("remote cancellation not confirmed")
            if s["state"]=="PREPARED":
                try:
                    with joblock(path.parent):
                        if readjson(path.parent/"active.json")["state"]=="PREPARED":
                            a.state("CANCELLED","UNCHANGED")
                except Blocked: pass
            return 5
        with joblock(path.parent):
            if args.action=="run": raise Blocked("I01-A operator window only; automatic admission disabled")
            if args.action=="operator":
                a,s=current(path)
                if s["state"]!="PREPARED": raise Blocked("no prepared attempt")
                from operator_window import start
                return start(a)
            if args.action=="finish":
                a,s=current(path)
                if reconcile(a): return 0
                if s["state"] not in ("WINDOW_RUNNING","RECOVERY_REQUIRED"): raise Blocked("no pending operator window")
                return finish(a)
            if (path.parent/"active.json").exists():
                old,s=current(path)
                if s["state"] not in TERMINAL and not reconcile(old): raise Blocked("previous attempt not terminal")
            a=Attempt(path,uuid.uuid4().hex)
            try:
                m=prepare_audio(j,a); stage(a,m); print("ATTEMPT_ID="+a.id); return 3
            except (Cancelled,KeyboardInterrupt): a.state("CANCELLED"); return 5
            except InputError as e: a.log(str(e)); a.state("INPUT_ERROR"); return 2
            except Exception as e: a.log(repr(e)); a.state("FAILED"); return 4
    except (InputError,OSError) as e: print("INPUT_ERROR: "+str(e),file=sys.stderr); return 2
    except Blocked as e: print("BLOCKED: "+str(e),file=sys.stderr); return 3
    except Exception as e: print("FAILED: "+repr(e),file=sys.stderr); return 4
if __name__=="__main__": sys.exit(main())
