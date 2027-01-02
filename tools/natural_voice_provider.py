#!/usr/bin/env python3
"""Pinned CPU-only Qwen stock-voice provider. No reference recordings or paid API.
The persistent worker method originated in the user's Tutorial2 experiment; it
is reproduced here independently with the same publicly reviewed fixed source.
"""
from __future__ import annotations
import atexit, hashlib, json, os, pathlib, shutil, struct, subprocess, tarfile, time, urllib.request, selectors, signal
from pathlib import Path

EXPECTED=json.loads(r'''{"id":"Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice","speaker":"serena","license":"Apache-2.0 (original model); MIT (inference code)","engine_repository":"ServeurpersoCom/qwentts.cpp","engine_revision":"f7e9ad57e01b2fb6a3f55785d683e09a19cc0153","ggml_revision":"9b044a1dabb929ba14444fab3fdff5ddebe067ee","conversion_repository":"Serveurperso/Qwen3-TTS-GGUF","conversion_revision":"b7ee2e8c7459c3bea99da23e3d178125a7d1713c","talker":{"file":"qwen-talker-1.7b-customvoice-Q4_K_M.gguf","bytes":1182631296,"sha256":"cc328834a631bc08bf9f43e62fa23f8a1383d9b429864ce6690cfb172077fc4a"},"codec":{"file":"qwen-tokenizer-12hz-Q8_0.gguf","bytes":291150624,"sha256":"1883beeed99348fc35e23dd225e9082f93f6f8c109330a33d935baa8acdbfd94"},"seed":20270101,"max_new_tokens":1100,"sample_rate":24000,"reference_audio":false,"style":"用自然标准普通话。你在和坐在对面的同事解释一个真实业务例子，说得清楚、亲切。按意思连贯地讲，轻重有别，问句自然，不要朗诵或字字用力。"}''')
ALIGNER=json.loads(r'''{"id":"csukuangfj/sherpa-onnx-paraformer-zh-2023-09-14","revision":"def027084691107096b5ebba69785756d63de6c5","files":[{"file":"model.int8.onnx","bytes":243371218,"sha256":"f36a0433bcf096bd6d6f11b80a3ac8bed110bdca632fe0d731df8d1a84475945"},{"file":"tokens.txt","bytes":75756,"sha256":"59aba8873a2ed1e122c25fee421e25f283b63290efbde85c1f01a853d83cb6e6"}]}''')
ASR_NAME="sherpa-onnx-paraformer-zh-small-2024-03-09"
ASR_BYTES=77920048
ASR_SHA="da92b3db5218c5be53aad53e57d1b6e63e7fc98a0e054fbdd6dbe18e9c6b1450"

def require(v,why):
    if not v:raise ValueError(why)

def digest(path):
    h=hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda:f.read(1048576),b""):h.update(block)
    return h.hexdigest()

def verified(path,n,sha):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size==n and digest(path)==sha,"immutable provider object mismatch: "+path.name)

def pull(url,out,cap,size=None,sha=None):
    require(not out.exists() and url.startswith("https://"),"download path or URL")
    # Public artifacts only. No credential or service token is sent.
    cmd=["curl","--proto","=https","--proto-redir","=https","--fail","--silent","--show-error","--location","--retry","3","--max-time","600","--max-filesize",str(cap),url,"-o",str(out)]
    subprocess.run(cmd,check=True)
    require(out.is_file() and not out.is_symlink() and 0<out.stat().st_size<=cap,"download exceeds cap")
    if size is not None:verified(out,size,sha)

def safe_extract(archive,dest,cap):
    with tarfile.open(archive) as tar:
        members=tar.getmembers();require(sum(m.size for m in members)<cap,"oversized source expansion")
        require(all(not pathlib.PurePosixPath(m.name).is_absolute() and ".." not in pathlib.PurePosixPath(m.name).parts and (m.isfile() or m.isdir()) for m in members),"unsafe source member")
        tar.extractall(dest,members=members,filter="data")

def source_bundle(url,parent,name,cap):
    target=parent/name;arc=parent/(name+".tar.gz");dest=parent/(name+"-extract")
    pull(url,arc,cap);dest.mkdir()
    safe_extract(arc,dest,cap*8)
    rows=list(dest.iterdir());require(len(rows)==1 and rows[0].is_dir(),"source archive root")
    rows[0].rename(target);dest.rmdir();arc.unlink()
    return target

def validate_lock(cfg):
    require(cfg["provider"]==EXPECTED and cfg["aligner"]==ALIGNER and cfg["pause_policy"]==PAUSE_POLICY,"unreviewed voice or timing provider")

def prepare(root,cfg,destination):
    validate_lock(cfg);root=Path(root);destination=Path(destination)
    require(not destination.exists() and not destination.is_symlink(),"fresh provider destination required")
    destination.mkdir(parents=True)
    src=source_bundle("https://codeload.github.com/ServeurpersoCom/qwentts.cpp/tar.gz/"+EXPECTED["engine_revision"],destination,"src",400_000_000)
    ggml=source_bundle("https://codeload.github.com/ServeurpersoCom/ggml/tar.gz/"+EXPECTED["ggml_revision"],destination,"fixed-ggml",200_000_000)
    old=src/"ggml"
    if old.exists():
        require(old.is_dir() and not old.is_symlink() and not list(old.iterdir()),"unexpected ggml source")
        old.rmdir()
    ggml.rename(old)
    shutil.copyfile(root/"tools/natural_worker.cpp",src/"tools/natural_worker.cpp")
    with (src/"CMakeLists.txt").open("a",encoding="utf-8") as stream:
        stream.write("\nadd_executable(natural-voice tools/natural_worker.cpp)\ntarget_link_libraries(natural-voice PRIVATE qwen-core)\nlink_ggml_backends(natural-voice)\n")
    build=destination/"build"
    subprocess.run(["cmake","-S",str(src),"-B",str(build),"-DCMAKE_BUILD_TYPE=Release","-DGGML_NATIVE=ON","-DGGML_BUILD_TESTS=OFF","-DGGML_BUILD_EXAMPLES=OFF","-DGGML_BLAS=OFF"],check=True)
    subprocess.run(["cmake","--build",str(build),"--config","Release","--target","natural-voice","-j","4"],check=True)
    for key in ("talker","codec"):
        obj=EXPECTED[key];pull("https://huggingface.co/"+EXPECTED["conversion_repository"]+"/resolve/"+EXPECTED["conversion_revision"]+"/"+obj["file"],destination/obj["file"],obj["bytes"],obj["bytes"],obj["sha256"])
    align=destination/"aligner";align.mkdir()
    for obj in ALIGNER["files"]:
        pull("https://huggingface.co/"+ALIGNER["id"]+"/resolve/"+ALIGNER["revision"]+"/"+obj["file"],align/obj["file"],obj["bytes"],obj["bytes"],obj["sha256"])
    archive=destination/(ASR_NAME+".tar.bz2")
    pull("https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"+archive.name,archive,ASR_BYTES,ASR_BYTES,ASR_SHA)
    with tarfile.open(archive) as handle:
        entries=[m for m in handle.getmembers() if m.name in (ASR_NAME+"/tokens.txt",ASR_NAME+"/model.int8.onnx")]
        require(len(entries)==2 and all(m.isfile() for m in entries),"independent ASR archive files")
        handle.extractall(destination,members=entries,filter="data")
    archive.unlink()
    require((build/"natural-voice").is_file(),"persistent voice worker missing")
    print(json.dumps({"provider":EXPECTED["id"],"speaker":EXPECTED["speaker"],"models_hash_verified":True,"aligner_hash_verified":True,"independent_asr_hash_verified":True}),flush=True)

class PersistentVoice:
    def __init__(self,destination):
        import numpy as np
        self.np=np;self.closed=False
        env=dict(os.environ);env.update(OMP_NUM_THREADS="4",OPENBLAS_NUM_THREADS="1")
        self.process=subprocess.Popen([str(destination/"build/natural-voice"),str(destination/EXPECTED["talker"]["file"]),str(destination/EXPECTED["codec"]["file"]),EXPECTED["speaker"]],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=None,bufsize=0,env=env)
        self.selector=selectors.DefaultSelector();self.selector.register(self.process.stdout,selectors.EVENT_READ);atexit.register(self.abort)
    def receive(self,n,until):
        data=bytearray()
        while len(data)<n:
            remain=until-time.monotonic();require(remain>0,"voice segment generation timed out")
            require(self.selector.select(remain),"voice segment generation timed out")
            block=os.read(self.process.stdout.fileno(),n-len(data))
            require(bool(block),"voice worker exited without complete PCM frame")
            data.extend(block)
        return bytes(data)
    def __call__(self,text,context):
        require(not self.closed and isinstance(text,str) and text.strip() and not any(x in text for x in ("\r","\n","\0","\t")) and len(text.encode("utf-8"))<=2200,"invalid paragraph")
        start=time.monotonic()
        seed=context.get("seed",20270101)
        require(seed in (20270101,20270102,20270103),"unreviewed alternative seed")
        prefix=b"" if seed==20270101 else ("@seed="+str(seed)+"\t").encode("ascii")
        payload=prefix+text.encode("utf-8")+b"\n";self.process.stdin.write(payload);self.process.stdin.flush()
        until=start+900
        require(self.receive(4,until)==b"QPCM","unexpected persistent voice frame")
        n=struct.unpack("<I",self.receive(4,until))[0]
        require(2400<=n<=2170000,"invalid frame sample count")
        a=self.np.frombuffer(self.receive(n*2,until),dtype="<i2").astype(self.np.float32)/32768.
        require(self.np.isfinite(a).all() and self.np.max(self.np.abs(a))>.005,"non-finite or silent output")
        print(json.dumps({"continuous_segment_samples":int(n),"rtf":round((time.monotonic()-start)*24000/n,3)},ensure_ascii=False),flush=True)
        return a,24000
    def close(self):
        if self.closed:return
        self.closed=True;self.process.stdin.close()
        try:rc=self.process.wait(timeout=60)
        except subprocess.TimeoutExpired:
            self.process.kill();self.process.wait();raise
        finally:self.selector.close();self.process.stdout.close()
        require(rc==0,"voice worker nonzero exit")
    def abort(self):
        if not self.closed:
            self.closed=True;self.process.kill();self.process.wait();self.selector.close()

PAUSE_POLICY=json.loads(r'''{"id":"excess-near-silence-only-v1","frame_ms":10,"rms_dbfs_max":-48,"peak_dbfs_max":-38,"internal_trigger_ms":850,"edge_trigger_ms":550,"internal_keep_floor_ms":550,"internal_keep_ceiling_ms":800,"edge_keep_floor_ms":180,"edge_keep_ceiling_ms":450}''')

def reduce_excess_quiet(samples,rate):
    """Only shorten objectively very quiet long runs. Never remove voiced frames.
    Natural brief pauses need no editing; remaining long pauses retain differing lengths.
    """
    import numpy as np
    x=np.asarray(samples,dtype=np.float32);require(x.ndim==1 and np.isfinite(x).all(),"invalid raw speech")
    step=rate//100;full=len(x)//step;frames=x[:full*step].reshape(full,step)
    quiet=(np.sqrt(np.mean(frames.astype(np.float64)**2,axis=1))<=10**(-48/20)) & (np.max(np.abs(frames),axis=1)<=10**(-38/20))
    starts=np.flatnonzero(quiet & np.r_[True,~quiet[:-1]])
    ends=np.flatnonzero(quiet & np.r_[~quiet[1:],True])+1
    # Keep model-generated brief pauses and edge ambience. Only center of lengthy quiet runs is cut.
    cuts=[];records=[]
    for a,b in zip(starts,ends):
        a,b=int(a)*step,int(b)*step;d=(b-a)/rate;edge=a==0 or len(x)-b<step
        if d <= (.55 if edge else .85):continue
        desired=min(.45,max(.18,d*.40)) if edge else min(.80,max(.55,d*.62))
        target=int(desired*rate);remove=b-a-target
        if remove<=0:continue
        l=a+target//2;r=l+remove
        # Retained audio is sample-exact; removed section was below both quiet thresholds.
        cuts.append((l,r));records.append({"raw_start_sample":a,"raw_end_sample":b,"removed_start_sample":l,"removed_end_sample":r,"raw_seconds":round(d,4),"remaining_seconds":round(target/rate,4),"kind":"edge" if edge else "internal"})
    parts=[];p=0
    for l,r in cuts:
        parts.append(x[p:l]);p=r
    parts.append(x[p:]);out=np.concatenate(parts)
    return out,{"policy":PAUSE_POLICY,"input_samples":len(x),"output_samples":len(out),"removed_samples":len(x)-len(out),"removed_quiet_runs":records,"retained_audio_sample_exact":True}

def create(root,cfg,destination):
    from continuous_voice import raw_pairs
    import re
    require(cfg.get("pronunciation_policy")==json.loads(r'''{"id":"verified-v3-spoken-name-v1","remove_typographic_quotes":true,"SOAP":"S O A P","Redis":"R E D I S","redis_primary_seed":20270102,"caption_text_unchanged":true}'''),"unreviewed spoken name policy")
    def spoken_pairs(beat):
        def normalize(s):
            s=s.translate(str.maketrans("", "", "“”‘’「」『』"))
            s=re.sub(r"(?<![A-Za-z])SOAP(?![A-Za-z])","S O A P",s)
            return re.sub(r"(?<![A-Za-z])Redis(?![A-Za-z])","R E D I S",s)
        return [(caption,normalize(speech)) for caption,speech in raw_pairs(beat)]
    validate_lock(cfg);destination=Path(destination)
    for key in ("talker","codec"):
        obj=EXPECTED[key];verified(destination/obj["file"],obj["bytes"],obj["sha256"])
    for obj in ALIGNER["files"]:verified(destination/"aligner"/obj["file"],obj["bytes"],obj["sha256"])
    return PersistentVoice(destination),EXPECTED["id"],EXPECTED["speaker"],destination/"aligner",spoken_pairs
