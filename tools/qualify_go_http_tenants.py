"""Fresh captured Go clients, catalogue-free normal build, same-cell HTTP isolation."""
from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import sys
import time

if __package__ in {None,''}:
    sys.dont_write_bytecode = True
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from tools.build_observation import build_environment
from tools.build_process import run_bounded_result
from tools import go_catalogue_free_build as catalogue
from tools.go_http_tenant_fixture import CONTROL_SOURCE, LIBRARY_SOURCE, project
from tools.go_guest.activation import INITIALIZER_PROFILE, MANAGED_PROFILE
from tools.go_http_tenant_node import run
from tools.qualify_sdk_scratch import native_products
from tools.phase2_operator_process import require
from tools.phase3_resource_identity import file_identity
from tools.rust_capsule_project import ROOT, fresh, read_json
from tools.run_rust_capsule_workflow import write_workflow_receipt

MATERIALS = ('tools/qualify_go_http_tenants.py','tools/go_http_tenant_fixture.py','tools/go_http_tenant_node.py',
    'tools/go_http_library_fixture.py','tools/go_catalogue_free_build.py',
    'tools/qualify_sdk_scratch.py',
    'tools/go_standard_http_node.py','tools/go_standard_http_project.py','tools/go_http_adversarial.py',
    'tools/resource_tenant_node.py','tools/qualify_resource_tenants.py','tools/rust_capsule_node.py',
    'tools/phase2_operator_process.py','tools/phase2_operator_scenario.py','tools/phase3_resource_identity.py',
    'tools/phase3_resource_os.py','tools/phase3_resource_profile.py','tools/guest_runtime_profiles.py',
    'tools/standard_http/peer.py','tools/standard_http/protocol.py','tools/standard_http/vectors.py',
    'tools/standard_http/observations.py','tools/java_standard_http_peer.py','tools/static_api/node.py',
    LIBRARY_SOURCE,CONTROL_SOURCE,'tools/go_http_managed_pending.py',
    'tools/go_node_stop_timer_observer.py','tools/go_node_stop_probe.py')
BUILD_FILES = ('BUILD-COMPLETE.json','component.wasm','capsule.json','deployment.json','build-observation.json',
    'source-inputs.json','recipe-inputs.json','go-runtime-transformations.json','bindings.json')


def qualify(prepared: Path,output: Path, *, managed_runtime=False):
    require(type(managed_runtime) is bool,'go-http-tenant-runtime-selector-must-be-boolean')
    runtime_profile = MANAGED_PROFILE if managed_runtime else INITIALIZER_PROFILE
    require(sys.platform == 'linux','go-http-tenant-linux-required')
    output = fresh(output)
    require(ROOT not in output.parents and output not in ROOT.parents,'go-http-tenant-owned-output-outside-checkout')
    deadline = time.monotonic()+1200
    before = {name:file_identity(ROOT/name) for name in MATERIALS}
    record = {'schemaVersion':'latent.go.http-tenant-qualification.v1','status':'incomplete',
        'scope':'ordinary-sling-requests-private-worker-catalogue-free-build-and-two-tenant-http',
        'limits':{'overallSeconds':1200,'captureSeconds':300,'compilerSeconds':300,'nodeSeconds':300},
        'sourceMaterials':before,'fullTicketQualification':False,'normalKernelStreamEnabled':False,
        'httpsTransportSupported':False,'runtimeProfile':runtime_profile,'commands':[]}
    stage = 'authenticate-five-native-products'
    try:
        native, original_native = native_products(prepared, 'go')
        record['native'] = original_native
        for path in native.values():
            path.chmod(0o700)
        go = Path(shutil.which('go') or 'missing-go').resolve(strict=True)
        original_go = file_identity(go)
        stage = 'fresh-client-source-and-private-worker'
        identity = 'outside.example.test/http-library/tenant-catalogue-free'
        app,library = project(output/'application',output/'private-original',identity,runtime_profile=runtime_profile)

        def command(label,argv,cwd,seconds):
            remaining = min(seconds,deadline-time.monotonic())
            require(remaining > 0,'go-http-tenant-original-deadline')
            env = build_environment(output)
            env.update(PYTHONDONTWRITEBYTECODE='1',PYTHONPATH='')
            started = time.monotonic()
            value = run_bounded_result(argv,cwd,env,remaining,2*1024**2)
            for stream in ('stdout','stderr'):(output/(label+'.'+stream+'.log')).write_bytes(getattr(value,stream))
            record['commands'].append({'stage':label,'exitCode':value.returncode,
                'maximumSeconds':remaining,'seconds':time.monotonic()-started,'command':list(map(str,argv))})
            require(value.returncode == 0,'go-http-tenant-'+label+'-failed')

        stage = 'normal-native-resolution-review-and-origin-retention'
        command('capture',[sys.executable,'-B',str(ROOT/'tools/go_http_library_fixture.py'),
            '--project',str(app),'--private-source',str(library),'--identity',identity,'--go',str(go),
            '--output',str(output/'capture.json')],ROOT,300)
        captured = read_json(output/'capture.json')
        require(captured['privateOriginUnavailable'] is True and captured['privateModule'] == identity
            and captured['originalLibrarySourcesChanged'] is False and not library.exists(),
            'go-http-tenant-native-capture-and-unavailable-private-origin')
        require(captured['selection']['runtimeProfile'] == runtime_profile,
            'go-http-tenant-captured-module-runtime-profile')
        record['capture'] = captured
        stage = 'remove-all-optional-reference-and-catalogue-data'
        compiler = output/'catalogue-free-compiler'
        staged = catalogue.stage(ROOT,compiler)
        record['catalogueFreeCompiler'] = staged
        stage = 'ordinary-maintained-compiler-in-catalogue-free-source-root'
        command('compile',[sys.executable,'-B',str(compiler/'tools/go_catalogue_free_build.py'),
            '--project',str(app),'--output',str(output/'build'),
            '--repository','https://github.com/KirilsTurkins/latent-service-fabric',
            '--contracts-tool',str(native['capsule_contracts']),'--packager',str(native['package']),
            '--expect-source-digest',staged['inventoryDigest']],output,300)
        require(catalogue.verify(compiler) == staged,'go-http-tenant-staged-compiler-mutated')
        record['build'] = {name:file_identity(output/'build'/name,64*1024**2) for name in BUILD_FILES}
        require(read_json(output/'build/build-observation.json')['parameters']['runtime'] == runtime_profile,
            'go-http-tenant-actual-compiler-profile')
        stage = 'signed-same-cell-two-tenant-ordinary-http'
        record['node'] = run(output/'build',{name:native[name] for name in ('latent','latentd','capsule_authoring')},
            output/'node',min(deadline,time.monotonic()+300),runtime_profile=runtime_profile)
        require(record['node']['status'] == 'passed' and len(record['node']['cases']) == (3 if managed_runtime else 19)
            and before == {name:file_identity(ROOT/name) for name in MATERIALS}
            and original_native == native_products(prepared, 'go')[1] and original_go == file_identity(go)
            and record['build'] == {name:file_identity(output/'build'/name,64*1024**2) for name in BUILD_FILES}
            and catalogue.verify(compiler) == staged and time.monotonic() < deadline,
            'go-http-tenant-final-source-component-native-and-compiler-freeze')
        record.update(status='passed',guestComponentsCompiled=1)
        write_workflow_receipt(output/'qualified.json',record)
        return record
    except BaseException as error:
        record.update(status='failed',stage=stage,errorCategory=type(error).__name__)
        write_workflow_receipt(output/'FAILED.json',record)
        raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native-qualification', required=True, type=Path,
                        help='Current Go template qualification with native binaries')
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--managed-runtime',action='store_true')
    args = parser.parse_args()
    print(qualify(args.native_qualification.resolve(strict=True), args.output.resolve(),
                  managed_runtime=args.managed_runtime)['status'])
