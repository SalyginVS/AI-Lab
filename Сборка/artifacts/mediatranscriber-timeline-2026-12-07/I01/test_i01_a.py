import json, os, subprocess, tempfile, wave
from pathlib import Path
import yaml
import mediatranscriber as m
def reject(fn,kind):
    try: fn()
    except kind: return
    raise AssertionError("expected "+kind.__name__)
def test():
    root=Path(tempfile.mkdtemp(prefix="I01-fixture-",dir=m.JOBS))
    media=root/"проба с пробелом.wav"
    with wave.open(str(media),"wb") as w:
        w.setnchannels(1);w.setsampwidth(2);w.setframerate(16000);w.writeframes(b"\x00\x00"*32000)
    job=root/"job.yaml"; cfg={"version":1,"source":{"type":"audio","path":media.name},"language":"ru"}
    job.write_text(yaml.safe_dump(cfg,allow_unicode=True))
    before=m.digest(media); p,j=m.load_job(job)
    assert j["source"]["path"]==str(media); print("PASS relative Cyrillic path")
    a=m.Attempt(p,"a"*32); manifest=m.prepare_audio(j,a)
    assert manifest["audio_samples"]==32000 and manifest["offset"]==0 and m.digest(media)==before
    print("PASS actual WAV decode and unchanged source")
    good=job.read_bytes()
    job.write_text("version: 1\nversion: 1\nsource: {}\nlanguage: ru\n"); reject(lambda:m.load_job(job),m.InputError)
    job.write_text("version: 1\nsource: &x {type: audio, path: test}\nlanguage: *x\n"); reject(lambda:m.load_job(job),m.InputError)
    job.write_text(yaml.safe_dump(dict(cfg,language="xx"))); reject(lambda:m.load_job(job),m.InputError)
    job.write_bytes(good); print("PASS duplicate/alias/language rejection")
    meta={"streams":[{"index":0,"codec_type":"video"},{"index":1,"codec_type":"audio","tags":{"language":"rus"}},{"index":2,"codec_type":"audio","tags":{"language":"eng"}}]}
    assert m.choose_stream(meta,{"source":{"type":"video"},"language":"ru"})["index"]==1
    reject(lambda:m.choose_stream(meta,{"source":{"type":"video"},"language":"uk"}),m.InputError)
    reject(lambda:m.choose_stream(meta,{"source":{"type":"video"},"language":"ru","audio_stream":0}),m.InputError)
    print("PASS stream selection/ambiguity/explicit invalid index")
    multi=root/"две дорожки.mkv"
    subprocess.run(["ffmpeg","-nostdin","-v","error","-i",str(media),"-i",str(media),"-map","0:a","-map","1:a","-metadata:s:a:0","language=rus","-metadata:s:a:1","language=eng","-c:a","pcm_s16le",str(multi)],check=True)
    other={"version":1,"source":{"type":"audio","path":multi.name},"language":"en"}
    job.write_text(yaml.safe_dump(other,allow_unicode=True)); p,j=m.load_job(job)
    b=m.Attempt(p,"b"*32); mm=m.prepare_audio(j,b); assert mm["audio_stream"]==1 and mm["audio_samples"]==32000
    print("PASS actual multi-audio fixture")
    job.write_bytes(good); p,j=m.load_job(job)
    c=m.Attempt(p,"c"*32); c.run.joinpath("cancel").touch()
    reject(lambda:m.prepare_audio(j,c),m.Cancelled)
    print("PASS cancel prior to decode")
    with m.joblock(root): reject(lambda: test_lock(root),m.Blocked)
    print("PASS per-job concurrency lock")
    target=root/"transcript.md"; target.write_text("previous\n")
    f=a.work/"segments.jsonl"; f.write_text(json.dumps({"start":.1,"end":1.2,"text":" Повтор, повтор, нет, test_id."},ensure_ascii=False)+"\n")
    complete={k:manifest[k] for k in ("id","profile","revision","audio_sha256","audio_samples","language")}
    complete.update(eof=True,segments_count=1,segments_sha256=m.digest(f))
    rows=m.validate_result(manifest,complete,f)
    reject(lambda:m.validate_result(manifest,dict(complete,segments_sha256="bad"),f),RuntimeError)
    reject(lambda:m.validate_result(manifest,dict(complete,eof=False),f),RuntimeError)
    reject(lambda:m.validate_result(manifest,dict(complete,segments_count=2),f),RuntimeError)
    assert target.read_text()=="previous\n"
    a.run.joinpath("cancel").touch()
    reject(lambda:m.publish(a,manifest,rows),m.Cancelled)
    assert target.read_text()=="previous\n"; a.run.joinpath("cancel").unlink()
    print("PASS corrupt/incomplete result and cancelled publish preserve previous")
    m.publish(a,manifest,rows); assert "[00:00:00–00:00:02]" in target.read_text() and "test\\_id" in target.read_text()
    assert m.reconcile(a)
    print("PASS atomic publication and reconciliation (synthetic ASR payload only)")
    retry=m.Attempt(p,"d"*32); r=m.prepare_audio(j,retry)
    assert r["audio_sha256"]==manifest["audio_sha256"] and retry.id!=a.id
    print("PASS repeat from original under new ID")
    print("FIXTURE_PASS path="+str(root))
def test_lock(root):
    with m.joblock(root): raise AssertionError("lock improperly acquired")
def test_timeline_padding():
    def frames(gaps):
        p=0; result=[]
        for gap in gaps:
            p+=gap
            result.append({"best_effort_timestamp_time":format(p/48000,'.6f'),"nb_samples":960})
            p+=960
        return result
    assert m.timeline_padding(frames([0,48,0]),48000,0)==([(960,48)],2880,48)
    assert m.timeline_padding(frames([0,0]),48000,0)==([],1920,0)
    for gaps in ([0,-1],[0,97],[0]+[96]*6):
        reject(lambda: m.timeline_padding(frames(gaps),48000,0),m.InputError)
    print("TIMELINE_UNIT_PASS")

if __name__=="__main__":
    test()
    test_timeline_padding()

