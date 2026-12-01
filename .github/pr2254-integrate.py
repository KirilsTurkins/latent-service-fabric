from pathlib import Path
import sys,json,hashlib,copy,ast,pprint,subprocess,re
root=Path('/mnt/data/lsf');sys.path.insert(0,str(root))
from tools import security_npm_sources as sources, security_attest as attest, security_dotnet_minimatch as dotnet,security_setup_go as go,security_upload_artifact as upload,security_download_artifact as download,security_deploy_pages as deploy
modules=[sources,attest,dotnet,go,upload,download,deploy]
# Import original control data before changing current bindings.
module_globals={m.__name__:copy.deepcopy({k:v for k,v in vars(m).items() if k.isupper() and isinstance(v,(str,dict,list,tuple,int))}) for m in modules}
def original(path):return subprocess.check_output(['git','show','HEAD:'+path],cwd=root)
def identity(raw):return {'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest(),'gitBlob':hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()}
def save(path,data):path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(data,indent=2)+'\n')
results=json.load(open('/mnt/data/pr2254-collected/results.json'))
final=Path('/mnt/data/pr2254-final-inputs');results['lsf-attest']=json.loads((final/'attest-result.json').read_text())
repo_dirs={name:(final/name if name=='lsf-attest' else Path('/mnt/data/pr2254-collected/repos')/name) for name in results}
wrappers=json.loads((final/'wrapper-results.json').read_text())
for name in wrappers:repo_dirs[name]=final/name
base_actions=json.loads(original('.github/security/actions.json'))
sha_map={row['evidence']['base']:row['evidence']['publishedRevision'] for row in results.values()}
sha_map.update({row['base']:row['publishedRevision'] for row in wrappers.values()})
profile_map={'glob-13.0.6-lsf-abort-bounds-v1':'glob-13.0.6-lsf-abort-ignore-bounds-v2'}
def replace(value):
 for old,new in (sha_map|profile_map).items():value=value.replace(old,new)
 return value
id_map={};changes={};protected=set()
def install(path,raw,old_path=None):
 old_path=old_path or path
 try: old=original(old_path)
 except subprocess.CalledProcessError:old=None
 if old is not None:id_map[identity(old)['sha256']]=identity(raw)
 p=root/path;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(raw);protected.add(path)
 if path!=old_path:(root/old_path).unlink(missing_ok=True)
 changes[old_path]=path
new_actions=copy.deepcopy(base_actions)
for reference,row in list(new_actions['actions'].items()):
 name=row['repository'].split('/')[-1]
 if name not in repo_dirs:continue
 candidate=repo_dirs[name]
 for item in row['files']:
  old_path=item['snapshot'];source=replace(item['source']);path=replace(old_path)
  raw=(candidate/source).read_bytes();install(path,raw,old_path)
  item.update(snapshot=path,source=source,sha256=identity(raw)['sha256'],source_sha256=identity(raw)['sha256'])
 row['metadata']=next(item for item in row['files'] if item['source']==row['metadata']['source'])
 row['revision']=replace(row['revision']);new_actions['actions'].pop(reference);new_actions['actions'][replace(reference)]=row
install('.github/security/actions/checkout-source/installed-verifier.mjs.snapshot',(repo_dirs['lsf-checkout']/'.lsf-source/verify-installed-deepmerge.mjs').read_bytes())
build_paths={
 'lsf-checkout':'.github/security/actions/checkout-source/fork-build.json',
 'lsf-cache':'.github/security/actions/cache/dependency-rebuild.json',
 'lsf-bytecodealliance-actions':'.github/security/actions/bytecodealliance-actions/fork-build.json',
 **{'lsf-'+name:'.github/security/actions/'+name+'-minimatch/fork-build.json' for name in ['setup-python','setup-java','setup-node','setup-dotnet','setup-go']},
 **{'lsf-'+name:'.github/security/actions/'+name+'-source/fork-build.json' for name in ['attest','upload-artifact','download-artifact','deploy-pages']},
}
for name,row in results.items():
 assert row['conclusion']=='success' and len(row['jobs'])==1 and row['jobs'][0]['conclusion']=='success',name
 record=copy.deepcopy(row['evidence']);path=build_paths[name]
 for source,bound in record['files'].items():assert identity((repo_dirs[name]/source).read_bytes())==bound,(name,source)
 try: previous=json.loads(original(path))
 except subprocess.CalledProcessError:
  previous={'schema':0,'repository':record['repository'],'publishedRevision':record['base'],'scope':'Prior reviewed action pin; no new execution claim.'}
 record.update(previousEvidence=previous,job=row['jobs'][0]['id'],jobConclusion='success',evidenceRevision=row['evidenceRevision'])
 current=[r for r in new_actions['actions'].values() if r['repository']==record['repository']]
 record['sourceFiles']={item['source']:record['files'][item['source']] for action in current for item in action['files']}
 record['outputs']={path:bound for path,bound in record['files'].items() if path.startswith('dist/')}
 raw=(json.dumps(record,indent=2)+'\n').encode();install(path,raw)
for name,row in wrappers.items():
 path='.github/security/actions/'+('attest-source/wrapper-build.json' if name=='lsf-attest-build-provenance' else 'upload-pages-artifact/wrapper-build.json')
 if name=='lsf-attest-build-provenance':row['previousEvidence']=json.loads(original(path))
 row['verificationConclusion']='success'
 install(path,(json.dumps(row,indent=2)+'\n').encode())
for module,variable,name in [(sources,'MINIMATCH_RUNTIME','lsf-setup-python'),(sources,'JAVA_MINIMATCH_RUNTIME','lsf-setup-java'),(sources,'NODE_MINIMATCH_RUNTIME','lsf-setup-node'),(dotnet,'RUNTIME','lsf-setup-dotnet'),(go,'RUNTIME','lsf-setup-go'),(upload,'RUNTIME','lsf-upload-artifact'),(download,'RUNTIME','lsf-download-artifact'),(deploy,'RUNTIME','lsf-deploy-pages'),(attest,'RUNTIME','lsf-attest')]:
 for path,bound in module_globals[module.__name__][variable].items():
  source=bound.get('source',path);id_map[bound['sha256']]=identity((repo_dirs[name]/source).read_bytes())
policy=json.loads(original('.github/security/action-source-repairs.json'))
id_map[policy['runtime_bundle']['sha256']]=identity((repo_dirs['lsf-checkout']/policy['runtime_bundle']['source']).read_bytes())
old_integrity=next(p['archiveIntegrity'] for p in module_globals[attest.__name__]['PACKAGES'] if p['name']=='glob' and p['version']=='13.0.6')
new_integrity=next(p['archiveIntegrity'] for p in json.loads((repo_dirs['lsf-attest']/'.lsf-source/attest-source-files.json').read_text())['packages'] if p['name']=='glob' and p['version']=='13.0.6')
profile_map[old_integrity]=new_integrity
def transform(value):
 if isinstance(value,str):
  value=replace(value)
  if value in id_map:return id_map[value]['sha256']
  return value
 if isinstance(value,tuple):
  if len(value)==4 and isinstance(value[0],str) and value[0].startswith('.github/security/') and isinstance(value[1],int):
   path=replace(value[0]);bound=identity((root/path).read_bytes());return (path,bound['bytes'],bound['sha256'],bound['gitBlob'])
  return tuple(transform(v) for v in value)
 if isinstance(value,list):return [transform(v) for v in value]
 if isinstance(value,dict):
  out={transform(k):transform(v) for k,v in value.items()}
  if isinstance(value.get('snapshot'),str):
   bound=identity((root/out['snapshot']).read_bytes())
   for key in ('bytes','sha256','gitBlob','source_sha256'):
    if key in value:out[key]=bound['sha256'] if key=='source_sha256' else bound[key]
  elif value.get('sha256') in id_map:
   for key in ('bytes','sha256','gitBlob'):
    if key in value:out[key]=id_map[value['sha256']][key]
  return out
 return value
save(root/'.github/security/actions.json',new_actions);protected.add('.github/security/actions.json')
for path in (root/'.github/security').glob('*.json'):
 if str(path.relative_to(root)) in protected:continue
 if path.name=='xml-security-rebuilds.json':continue
 data=json.loads(path.read_text());updated=transform(data)
 if path.name=='action-source-repairs.json':
  updated['assets']['build']['source']='https://github.com/KirilsTurkins/lsf-checkout/actions/runs/'+str(results['lsf-checkout']['id'])
 for val in (updated.get('assets') or {}).values():
  if isinstance(val,dict) and val.get('source','').startswith('https://github.com/') and '/actions/runs/' in val['source']:
   repo=val['source'].split('/')[4]
   if repo in results:val['source']='https://github.com/KirilsTurkins/'+repo+'/actions/runs/'+str(results[repo]['id'])
 if updated!=data:save(path,updated)
for module in modules:
 path=Path(module.__file__);text=path.read_text();lines=text.splitlines(keepends=True);offset=[0]
 for line in lines:offset.append(offset[-1]+len(line))
 edits=[]
 for node in ast.parse(text).body:
  if not isinstance(node,ast.Assign) or len(node.targets)!=1 or not isinstance(node.targets[0],ast.Name):continue
  name=node.targets[0].id
  if name not in module_globals[module.__name__] or name.startswith('ARTIFACT_'):continue
  old=module_globals[module.__name__][name];new=transform(old)
  if new!=old:
   edits.append((offset[node.value.lineno-1]+node.value.col_offset,offset[node.value.end_lineno-1]+node.value.end_col_offset,pprint.pformat(new,width=110,sort_dicts=False)))
 for start,end,value in reversed(edits):text=text[:start]+value+text[end:]
 path.write_text(text)
for name in subprocess.check_output(['git','ls-files'],cwd=root,text=True).splitlines():
 path=root/name
 if not path.is_file() or name in protected or name.startswith('.github/security/actions/'):continue
 try:text=path.read_text()
 except UnicodeError:continue
 updated=text
 for old,new in sha_map.items():updated=updated.replace(old,new)
 if updated!=text:path.write_text(updated)
assert not any('buf-setup-action' in reference for reference in new_actions['actions'])
p=root/'.github/security/inventory.json';inventory=json.loads(p.read_text());inventory['manifests']=[e for e in inventory['manifests'] if not e['path'].startswith('.github/security/actions/buf-setup-action/')];save(p,inventory)
for p in (root/'.github/security/actions/buf-setup-action').iterdir():p.unlink()
(root/'.github/security/actions/buf-setup-action').rmdir()
index={}
for name,row in results.items():
 record=json.loads((root/build_paths[name]).read_text())
 refs=[ref for ref,action in new_actions['actions'].items() if action['repository']==record['repository']]
 index[name]={'references':refs,'snapshot':build_paths[name],**identity((root/build_paths[name]).read_bytes())}
save(Path('/mnt/data/dependency-rebuild-index.json'),index)
save(Path('/mnt/data/integration-identities.json'),{'sha_map':sha_map,'identity_map':id_map,'build_paths':build_paths})
print('Integrated',len(results),'action candidates and',len(wrappers),'composites; snapshots',len(changes))
