"""Read public build artifacts and isolation observations from an exact owned user."""
import json
import os
from pathlib import Path, PurePosixPath
import re
import shlex

if __package__:
    from .dev_packaged_process import MAX_COMMANDS, BinaryTransfer, Command, digest, read_json, require
else:
    from dev_packaged_process import MAX_COMMANDS, BinaryTransfer, Command, digest, read_json, require

# This observer never loads application recipes or credential contents. It runs
# as the selected workspace user, and exports only the three public build files.
OBSERVER = r'''
import hashlib,json,os,pwd,re,stat,sys
from pathlib import Path
name,mode,*options=sys.argv[1:]
assert (re.fullmatch(r'test-packaged-(rust(?:-failure|-clock|-watch|-expiry|-unknown|-newcomer)?|c|java|dotnet|go|typescript)',name)
        or (name=='test-tx-c-wsl' and mode=='artifact'))
account=pwd.getpwuid(os.getuid()); assert os.getuid()!=0
root=Path(account.pw_dir)/'.lsf-dev'/name
def document(path):
    assert path.is_file() and not path.is_symlink() and path.stat().st_size<=262144
    return json.loads(path.read_bytes())
assert document(root/'owner.json')['id']==name
if mode=='audit':
    credential=root/'runtime/config/client/client.json'
    info=credential.lstat()
    assert stat.S_ISREG(info.st_mode) and info.st_nlink==1 and info.st_uid==os.getuid() and info.st_mode&0o077==0
    snapshots=list((root/'snapshots').iterdir());assert len(snapshots)<=4
    names=[entry['path'] for item in snapshots for entry in document(item/'snapshot.json')['files']]
    assert not any('.env' in Path(item).parts or '.ssh' in Path(item).parts for item in names)
    assert all(not (item/'app/.env').exists() for item in snapshots)
    result={'uid':os.getuid(),'gid':os.getgid(),'user':account.pw_name,'kernel':os.uname().release,
        'architecture':os.uname().machine,'osRelease':Path('/etc/os-release').read_text()[:8192],
        'privateCredentialMode':stat.S_IMODE(info.st_mode),'credentialContentsRead':False,
        'sourceCredentialExcluded':True,'snapshotFiles':len(names)}
    if options:
        other=options[0];assert (re.fullmatch(r'lsfd-[a-f0-9]{12}',other)
            or {other,account.pw_name}=={'lsfqa','lsfremote'}) and other!=account.pw_name
        try:list((Path('/home')/other).iterdir())
        except PermissionError:result['otherWorkspaceHomeDenied']=True
        else:raise AssertionError('other workspace home readable')
elif mode=='install-progress':
    result={'user':account.pw_name,'toolSelectionPresent':(root/'tool-selection.json').is_file(),'assets':[]}
    cache=root/'assets'
    if cache.exists():
        assert not cache.is_symlink()
        slots=list(cache.iterdir());assert len(slots)<=8
        for slot in slots:
            assert re.fullmatch(r'[a-f0-9]{64}',slot.name) and not slot.is_symlink()
            manifest=document(slot/'transfer.json');assert len(manifest['files'])<=64
            files=[]
            for entry in manifest['files']:
                name=entry['path'];parts=name.split('/')
                assert len(parts)==2 and parts[0] in {'release','trust'} and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._+-]*',parts[1])
                path=slot/name;assert not path.is_symlink() and not path.parent.is_symlink()
                assert type(entry['size']) is int and 0<=entry['size']<=1073741824
                actual=None
                if path.exists():
                    info=path.lstat();assert stat.S_ISREG(info.st_mode) and info.st_nlink==1
                    actual=info.st_size
                files.append({'name':name,'expectedBytes':entry['size'],'actualBytes':actual})
            result['assets'].append({'identity':slot.name,'complete':(slot/'complete.json').is_file(),'files':files})
elif mode=='journal':
    journal=document(root/'operations.json');pending=journal['pending']
    result={'pending':None if pending is None else {'id':pending['id'],'kind':pending['kind']},
        'history':[{'id':row['id'],'kind':row['kind']} for row in journal['history']]}
elif mode=='rust-source':
    attempt,=options;assert re.fullmatch(r'[a-f0-9]{32}',attempt)
    receipt=document(root/'last-build.json')['receipt'];assert receipt['attempt']==attempt
    path=root/'builds'/attempt/'source/app/src/lib.rs'
    for parent in (path,*path.parents):
        assert not parent.is_symlink()
        if parent==root:break
    info=path.lstat();assert stat.S_ISREG(info.st_mode) and info.st_nlink==1 and 0<info.st_size<=131072
    raw=path.read_bytes()
    result={'sha256':'sha256:'+hashlib.sha256(raw).hexdigest(),'bytes':len(raw),
        'crlfLines':raw.count(b'\r\n'),'bareLfLines':raw.count(b'\n')-raw.count(b'\r\n')}
elif mode=='artifact':
    key,attempt=options;assert key in {'component','capsule','contracts'} and re.fullmatch(r'[a-f0-9]{32}',attempt)
    receipt=document(root/'last-build.json')['receipt'];assert receipt['attempt']==attempt
    descriptor=document(root/'project.json')['descriptor'];relative=descriptor['artifacts'][key]
    assert relative and not relative.startswith('/') and all(p not in {'','.','..'} for p in relative.split('/'))
    parent=root/'builds'/attempt/'source';path=parent
    for part in relative.split('/'):
        path=path/part;assert not path.is_symlink()
    info=path.lstat();assert stat.S_ISREG(info.st_mode) and info.st_nlink==1 and 0<info.st_size<=(16777216 if key=='component' else 1048576)
    with path.open('rb') as stream:
        assert os.path.samestat(info,os.fstat(stream.fileno()))
        raw=stream.read(info.st_size+1)
    assert len(raw)==info.st_size and 'sha256:'+hashlib.sha256(raw).hexdigest()==receipt['artifacts'][key]
    sys.stdout.buffer.write(raw)
    sys.exit(0)
else:raise AssertionError('closed observer operation')
print(json.dumps(result,sort_keys=True))
'''


def guest_argv(api, item, guest):
    config = read_json(api.state / item['workspace'] / 'backend.json')
    if config['kind'] == 'wsl2':
        require(config['user'] == item['user'] and re.fullmatch(r'LSF-Dev-[a-f0-9]{16}', config['distribution'])
                and re.fullmatch(r'lsfd-[a-f0-9]{12}', item['user']), 'owned-wsl-observer-target')
        return [Path(os.environ['SystemRoot']) / 'System32/wsl.exe', '--distribution', config['distribution'],
                '--user', item['user'], '--exec', *guest]
    elif config['kind'] == 'linux':
        require(os.name == 'posix' and config['python'] == '/usr/local/bin/python3.13', 'owned-linux-observer-target')
        return guest
    else:
        require(config['kind'] == 'ssh' and config['user'] == item['user'] in {'lsfremote', 'lsfqa'}
                and config['host'] == '127.0.0.1' and config['port'] == 2222
                and config['ssh'] == '/usr/bin/ssh', 'owned-loopback-ssh-observer-target')
        for field in ('identityFile', 'knownHosts'):
            # The observer always invokes /usr/bin/ssh on Linux, even when
            # its command construction is checked on a Windows runner.
            require(isinstance(config[field], str) and PurePosixPath(config[field]).is_absolute()
                    and '..' not in PurePosixPath(config[field]).parts and not any(c in config[field] for c in ('"', '\\', '%', '${'))
                    and not any(ord(c) < 32 or ord(c) == 127 for c in config[field]), 'literal-ssh-observer-path')
        return [config['ssh'], '-F', '/dev/null', '-T', '-a', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
                '-o', 'IdentitiesOnly=yes', '-o', 'ForwardAgent=no', '-o', 'ClearAllForwardings=yes',
                '-o', 'PermitLocalCommand=no', '-o', 'ProxyCommand=none', '-o', 'ConnectTimeout=10',
                '-o', 'ConnectionAttempts=1', '-o', 'GlobalKnownHostsFile=/dev/null',
                '-o', 'IdentityAgent=none', '-o', 'PreferredAuthentications=publickey',
                '-o', 'UserKnownHostsFile="' + config['knownHosts'] + '"',
                '-o', 'IdentityFile="' + config['identityFile'] + '"',
                '-p', '2222', item['user'] + '@127.0.0.1', ' '.join(shlex.quote(part) for part in guest)]


def observe(api, item, mode, *arguments):
    require(len(api.report['commands']) < MAX_COMMANDS - 24, 'qualification-command-count-limit')
    argv = guest_argv(api, item, ['/usr/local/bin/python3.13', '-I', '-B', '-c', OBSERVER,
        item['workspace'], mode, *arguments])
    command = Command(argv, api.root, api.env)
    try:
        require(command.finish(30) == 0, 'owned-guest-public-observation-failed')
        result = json.loads(command.raw())
        if mode in {'audit', 'install-progress'}:
            require(result['user'] == item['user'], 'guest-observer-user-mismatch')
        return result
    finally:
        try:
            command.abort_controller()
        finally:
            api.report['commands'].append({**command.receipt(), 'purpose': 'read-only-owned-guest-observation'})


def installation_progress(api, workspace):
    backend = read_json(api.state / workspace / 'backend.json')
    user = backend.get('user')
    if backend['kind'] == 'linux':
        import pwd
        user = pwd.getpwuid(os.getuid()).pw_name
    return observe(api, {'workspace': workspace, 'user': user}, 'install-progress')


def export(api, item, *, suffix=''):
    project = Path(item['project'])
    descriptor = read_json(project / 'latent.project.json')
    require(suffix in {'', '-revision-b'}, 'closed-public-artifact-export-slot')
    root = api.root / (item['workspace'] + '-public-artifacts' + suffix)
    root.mkdir(mode=0o700)
    retained = {}
    for key in ('component', 'capsule', 'contracts'):
        relative = descriptor['artifacts'][key]
        require(not Path(relative).is_absolute() and '..' not in Path(relative).parts, 'public-artifact-path')
        target = root / relative
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        require(len(api.report['commands']) < MAX_COMMANDS - 24, 'qualification-command-count-limit')
        argv = guest_argv(api, item, ['/usr/local/bin/python3.13', '-I', '-B', '-c', OBSERVER,
                                      item['workspace'], 'artifact', key, item['build']['attempt']])
        maximum = 16777216 if key == 'component' else 1048576
        with target.open('xb') as stream:
            child = BinaryTransfer(argv, api.root, api.env, destination=stream, maximum=maximum,
                                   purpose='export-public-' + key)
            try:
                require(child.finish(30) == 0 and child.bytes > 0, 'owned-guest-public-observation-failed')
                require('sha256:' + child.checksum.hexdigest() == item['build']['artifacts'][key],
                        'public-artifact-export-digest')
            finally:
                try:
                    child.abort_controller()
                finally:
                    api.report['commands'].append(child.receipt())
        expected = item['build']['artifacts'][key]
        require(digest(target) == expected, 'public-artifact-export-digest')
        retained[key] = {'sha256': expected, 'size': child.bytes}
    return {'directory': str(root), 'files': retained, 'source': 'exact-owned-build-read-only-export'}
