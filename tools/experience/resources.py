"""Resource controls for the installed applications on isolated runner images."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from tools.dev_workflow.common import require

# The Linux image runs as one clean account. In WSL use only the workspace's
# unprivileged user. Sample the live resident set and own CPU ticks per Linux
# process, including the detached disposable supervisor. No arguments, process
# names, file contents or account identifiers leave this monitor.
SAMPLER = r"""
import json,os,select,sys,time
page=os.sysconf('SC_PAGE_SIZE')
hz=os.sysconf('SC_CLK_TCK')
uid=os.geteuid()
assert uid != 0
ticks={}
peak=0
reads=0
def observe():
    global reads,peak
    rss=0
    with os.scandir('/proc') as entries:
        for i,entry in enumerate(entries):
            if i>=32768:
                raise RuntimeError('process observation limit')
            if not entry.name.isdecimal() or int(entry.name)==os.getpid():
                continue
            try:
                if entry.stat(follow_symlinks=False).st_uid!=uid:
                    continue
                with open(entry.path+'/stat','rb') as f:
                    fields=f.read(4096).rsplit(b') ',1)[1].split()
            except (FileNotFoundError,ProcessLookupError,PermissionError):
                continue
            identity=entry.name,fields[19]
            ticks[identity]=int(fields[11])+int(fields[12])
            rss+=max(0,int(fields[21]))*page
            if len(ticks)>65536:
                raise RuntimeError('process retention limit')
    peak=max(peak,rss)
    reads+=1

observe()
base=sum(ticks.values())
print('ready',flush=True)
limit=time.monotonic()+1800
while not select.select([0],[],[],0.02)[0]:
    if time.monotonic()>=limit:
        raise TimeoutError
    observe()
observe()
print(json.dumps(dict(samples=reads,resident=peak,processes=len(ticks),
                      cpuNs=(sum(ticks.values())-base)*1000000000//hz)))
"""


def observer(app, workspace):
    if os.name == 'nt':
        # The authenticated fresh command has already proved ownership and
        # provisioned this private distribution. No registration or mutation.
        require(re.fullmatch(r'test-[a-f0-9]{24}', workspace), 'unexpected measurement workspace')
        wsl = json.loads((app.store / 'wsl.json').read_bytes())
        revision = app.store / 'revisions' / workspace / 'revision.json'
        name = json.loads(revision.read_bytes())['host'] if revision.is_file() else workspace
        user = wsl['workspaces'][name]
        distro = wsl['distribution']
        require(re.fullmatch(r'LSF-Dev-[a-f0-9]{16}', distro) and wsl['state'] == 'provisioned'
                and Path(wsl['directory']) == app.store / distro and user['state'] == 'ready'
                and user['owner']['workspace'] == name and re.fullmatch(r'lsfd-[a-f0-9]{12}', user['owner']['user']),
                'unexpected measurement account')
        command = [str(Path(os.environ['SystemRoot']) / 'System32/wsl.exe'), '--distribution', distro,
                   '--user', user['owner']['user'], '--exec', '/usr/local/bin/python3.13']
    else:
        command = [sys.executable]
    env = {k: v for k, v in app.env.items() if k != 'GH_TOKEN'}
    return subprocess.Popen([*command, '-I', '-B', '-c', SAMPLER], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, env=env)


class Usage:
    """The timed interval excludes opening and closing the resource observer."""

    def __init__(self, app, workspace):
        self.app, self.workspace = app, workspace
        self.win_cpu = self.win_peak = self.windows_processes = self.starts = 0

    def __enter__(self):
        self.monitor = observer(self.app, self.workspace)
        try:
            require(self.monitor.stdout.readline(32).strip() == b'ready', 'resource sampler failed')
        except BaseException:
            self.finish()
            raise
        self.app.execute = self.launch
        return self

    def launch(self, argv, **kwargs):
        self.starts += 1
        if os.name != 'nt':
            before = os.times()
            result = subprocess.run(argv, **kwargs)
            after = os.times()
            self.win_cpu += round(((after.children_user + after.children_system)
                                   - (before.children_user + before.children_system)) * 1e9)
            return result
        import ctypes
        from tools import build_process_windows as win
        owner = win.OwnedProcess()
        try:
            deadline = time.monotonic() + kwargs['timeout']
            owner.spawn(argv, kwargs['cwd'], kwargs['env'], deadline)
            stdout, stderr = owner.process.communicate(timeout=kwargs['timeout'])
            settled = min(deadline, time.monotonic() + 2)
            while owner.job.active():
                require(time.monotonic() < settled, 'live application child after return')
                time.sleep(0.005)
            accounting, limits = win._Accounting(), win._ExtendedLimits()
            for code, result in ((1, accounting), (9, limits)):
                require(owner.job.api.QueryInformationJobObject(owner.job.handle, code, ctypes.byref(result),
                                                                ctypes.sizeof(result), None), 'missing job accounting')
            self.win_cpu += sum(accounting.times[:2]) * 100
            self.win_peak = max(self.win_peak, limits.peak_job_memory)
            self.windows_processes += accounting.total
            return subprocess.CompletedProcess(argv, owner.process.returncode, stdout, stderr)
        finally:
            try:
                owner.finish(time.monotonic() + 10)
            finally:
                owner.close()

    def finish(self):
        try:
            data, err = self.monitor.communicate(input=b'', timeout=20)
        except subprocess.TimeoutExpired:
            self.monitor.kill()
            self.monitor.communicate()
            raise
        require(not self.monitor.returncode and not err and len(data) < 2048, 'incomplete guest observation')
        return json.loads(data)

    def __exit__(self, *_):
        self.app.execute = None
        guest = self.finish()
        require(guest['samples'] >= 2 and guest['resident'] > 0 and guest['cpuNs'] >= 0, 'missing guest usage')
        # Linux child accounting includes waited descendants. Avoid counting
        # them again in the guest sample. Windows job accounting excludes WSL.
        cpu = self.win_cpu + guest['cpuNs'] if os.name == 'nt' else max(self.win_cpu, guest['cpuNs'])
        self.summary = dict(guest=guest, cpuNs=cpu, peakBytes=self.win_peak + guest['resident'],
                            entries=self.starts, windowsProcesses=self.windows_processes,
                            controllerCpuNs=self.win_cpu, windowsPeakJobBytes=self.win_peak)
