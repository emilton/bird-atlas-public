"""Build the home engine from the exact source recorded by the native Pi kit.

Run station-lab/bootstrap.sh first, then install Zig0.14.1 as described in
station-lab/README.md when cross-compiling from Apple silicon.
"""
from pathlib import Path
import hashlib,json,os,shlex,subprocess,sys
root=Path.cwd();lab=root/'station-lab';repo=root/'birdnet-go';dest=root/'output/engine-linux-amd64-2185590';dest.mkdir(exist_ok=True)
sys.path.insert(0,str(lab));import lab as station
source=station.source_info(repo)
expected=json.loads((lab/'.cache/pi-build/linux-arm64/build.json').read_text())
assert source==expected['source'],'Native and home engine sources differ'
zig=lab/'.cache/pi-build/cross/ziglang/zig'
cache=lab/'.cache/pi-build'
env=dict(os.environ,GOENV='off',GOWORK='off',GOTOOLCHAIN='local',GOTELEMETRY='off',GOCACHE=str(lab/'.cache/build'),GOPATH=str(lab/'.cache/gopath'),GOFLAGS='',CGO_ENABLED='1',GOOS='linux',GOARCH='amd64',GOPROXY='off',GOSUMDB='off',GOVCS='*:off',CC=shlex.quote(str(zig))+' cc -target x86_64-linux-gnu.2.36',CXX=shlex.quote(str(zig))+' c++ -target x86_64-linux-gnu.2.36',ZIG_GLOBAL_CACHE_DIR=str(cache/'zig-cache'),ZIG_LOCAL_CACHE_DIR=str(cache/'zig-local'))
go=station.sdk_dir()/'bin/go'
if station.target()=='linux-amd64':
 env.pop('CC',None);env.pop('CXX',None)
elif not zig.is_file():
 raise ValueError('Install the pinned Zig cross compiler using station-lab/README.md.')
subprocess.run([str(go),'build','-p=3','-mod=readonly','-tags='+station.TAGS,'-ldflags=-s -w -X main.version='+source['commit'][:12]+'-local','-overlay',str(cache/'overlay-linux-arm64.json'),'-o',str(dest/'birdnet-go'),'.'],cwd=repo,env=env,check=True)
assert station.source_info(repo)==source
meta={**expected,'target':'linux-amd64','binaries':{'birdnet-go':station.digest(dest/'birdnet-go')}}
(dest/'build.json').write_text(json.dumps(meta,indent=2)+'\n')
sys.path.insert(0,str(root/'station-container'))
from check_bundle import ENGINE_FILES
record={'source':source,'onnxruntime':expected['onnxruntime'],'model':'BirdNET 2.4','precision':'INT8','backend':'ONNX','architectureBinaries':{'linux-arm64':expected['binaries']['birdnet-go'],'linux-amd64':meta['binaries']['birdnet-go']},'files':{n:station.digest(p) for n,p in ENGINE_FILES.items()}}
(root/'station-container/engine.json').write_text(json.dumps(record,indent=2)+'\n')
print(dest,meta['binaries'],flush=True)
