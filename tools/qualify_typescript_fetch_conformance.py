"""Fresh signed standard Fetch/provider cases with owned pending network work."""
from __future__ import annotations
from contextlib import ExitStack
from pathlib import Path
import secrets
import tempfile
import time

from tools import qualify_typescript_fetch_runtime as base
from tools import typescript_fetch_conformance as cases
from tools.build_observation import build_environment
from tools.build_process import run_bounded_result
from tools.build_process_signals import owned_cancellation
from tools.phase2_operator_process import require, stopped_record, write_json
from tools.phase2_operator_scenario import connect, stop
from tools.phase3_resource_identity import file_identity
from tools.phase3_resource_os import Probe
from tools.rust_capsule_node import RecordingClient, deploy, start_call, sample
from tools.rust_capsule_project import fresh
from tools.standard_http.peer import Peer

SOURCES=(cases.SOURCE,
    'tools/typescript_fetch_conformance.py','tools/qualify_typescript_fetch_conformance.py',
    'tools/qualify_typescript_fetch_runtime.py')


def shutdown_owned_node(client,node):
    # The programme already proves physical retirement after every case. Stop
    # the actual owned node with its deployment still installed; a separate
    # deployment mutation is not a prerequisite for process-owner retirement.
    stop(client,node)
    record=stopped_record(node)
    require(record['reaped'] and record['record']['clean'],'fetch-conformance-clean-shutdown')
    return record


def execute(artifact, native, output, *, buffered_only=False):
    buffered=None
    if buffered_only:
        from tools import typescript_fetch_buffered as buffered
    output=fresh(output)
    result={'schemaVersion':'latent.typescript.fetch-conformance.v1','status':'in-progress',
        'fullTicketQualification':False,'networkStreamingQualified':False,'crossTenantQualified':False,
        'bufferedOnly':buffered_only,'cases':[]}
    stage='sign';expires=time.monotonic()+300
    try:
        original=base.build_evidence(artifact);result['artifact']=original
        environment=build_environment(output)
        signed=output/'releases'
        signature=run_bounded_result([str(native['capsule_authoring']),'demo-sign',str(signed),str(artifact)],
            output,environment,timeout_seconds=30,max_output_bytes=65536)
        require(signature.returncode==0,'fetch-conformance-signing')
        with tempfile.TemporaryDirectory(prefix='lsf-fetch-conformance-') as temporary, \
                owned_cancellation() as cancellation, ExitStack() as cleanup:
            work=Path(temporary)
            for name in ('client','node','peer'): (work/name).mkdir(mode=0o700)
            authorization=('Bearer '+secrets.token_hex(32)).encode()
            credential=work/'peer/authorization';credential.write_bytes(authorization);credential.chmod(0o600)
            peer=Peer(authorization,maximum_seconds=300);cleanup.callback(peer.close)
            startup={'destinations':peer.provider_destinations(),
                'origins':{role:peer.origin(role) for role in ('primary','secondary')}}
            config=(base.configuration if buffered_only else cases.configuration)(work/'node',signed,startup,credential)
            result['configurationIdentity']=file_identity(config)
            client=RecordingClient(native['latent'],work/'client',cancellation,expires,
                evidence=output/'controls',invocation_timeout_millis=120000,control_timeout_millis=125000)
            stage='node';node=connect(client,native['latentd'],work/'node',config,'examples',1)
            cleanup.callback(node.close);probe=Probe(node,file_identity(native['latentd']))
            source=signed/'typescript-fetch'
            stage='publication'
            published=client.call('release','publish-package',source/'package','--evidence',source/'evidence/index.json',
                '--operation-id','fetch-conformance-publish','--expected-generation','0')
            publication=published['data']['operation']['publication']['id']
            target=deploy(client,source/'deployment.json',publication)
            for phase,selected in (('runtime-denied',None),('http-denied','runtime')):
                stage=phase
                if selected is not None:
                    runtime,authorized=(base.grants(client,node,publication,startup['origins']['primary'])
                        if buffered_only else cases.grants(client,node,publication,startup['origins']))
                    target=deploy(client,source/'deployment.json',publication,
                        generation=str(target['generation']),grants=runtime)
                row=cases.invoke(client,target,peer,0,'domain-json','conformance-'+phase)
                base.require_denied(row)
                require(peer.observation()['acceptedConnections']==0,'fetch-conformance-denied-contact')
                base.retire(client,probe,target,output,phase)
            target=deploy(client,source/'deployment.json',publication,
                generation=str(target['generation']),grants=authorized)
            for name,mode,vector,expected,outbound in (buffered.vectors() if buffered_only else cases.vectors()):
                stage=name;before=peer.observation()['startedRequests']
                row=cases.invoke(client,target,peer,mode,vector,'conformance-'+name)
                write_json(output/('invocation-'+name+'.json'),row)
                base.require_result(row,expected,outbound)
                peer.poll(0)
                require(peer.observation()['startedRequests']-before==outbound,'fetch-conformance-exact-contact-delta')
                result['cases'].append({'name':name,'outbound':outbound,'result':row['decoded']})
                base.retire(client,probe,target,output,name)
            for name,mode,vector,expected,release_after in ([] if buffered_only else [
                ('explicit-abort',30,'pending-headers','explicit-abort',2.0),
                ('operation-timeout',31,'partial-body','operation-timeout',2.0),
                ('root-return-drains-accepted',32,'pending-headers','accepted-fetch-root-return',.15)]):
                stage=name
                row=cases.invoke(client,target,peer,mode,vector,'conformance-'+name,release_after=release_after)
                write_json(output/('invocation-'+name+'.json'),row)
                base.require_result(row,expected,1)
                result['cases'].append({'name':name,'outbound':1,'result':row['decoded'],'realGateReleased':True})
                base.retire(client,probe,target,output,name)
            for name,vector,wall,code in ([] if buffered_only else [('root-cancel','pending-headers',5000,'cancelled'),
                                         ('root-deadline','partial-body',3000,'deadline-exceeded')]):
                stage=name;activation='conformance-'+name
                process=start_call(client,target,'typescript-fetch','run',[34,peer.url(vector)],activation,wall=wall)
                try:
                    cases.wait_gate(client,process,peer)
                    write_json(output/('active-'+name+'.json'),sample(client,probe,name,1,active=True))
                    usage=client.call('capability','list','--deployment',target['name'],'--include-node-usage')['data']['nodeUsage']
                    require(not usage['unavailable'] and int(usage['counters']['pool_running_requests'])==1
                        and int(usage['counters']['io_calls'])>=1,'fetch-conformance-held-provider-owner')
                    write_json(output/('held-'+name+'.json'),usage)
                    if name=='root-cancel':
                        canceled=client.call('activation','cancel',activation,'--reason','Fetch conformance cancellation')
                        require(canceled['outcomeKnown'] and canceled['data']['disposition']=='accepted',
                            'fetch-conformance-root-cancel-acknowledgement')
                    row=cases.drive(client,process,peer)
                    write_json(output/('invocation-'+name+'.json'),row)
                    require(row['exitCode']==4 and row['response']['error']['code']==code
                        and row['response']['outcomeKnown'] and row['processReaped'],'fetch-conformance-root-terminal')
                    require(row['response']['data']['consumption']['outboundRequests']==1,'fetch-conformance-root-charge')
                    peer.poll(0)
                    require(not peer.gates(),'fetch-conformance-original-socket-retired')
                    result['cases'].append({'name':name,'terminal':code,'heldProviderOwner':True})
                    base.retire(client,probe,target,output,name)
                finally: process.close()
            stage='fresh-after-lifecycle'
            row=cases.invoke(client,target,peer,0,'domain-json','conformance-fresh')
            write_json(output/'invocation-fresh-after-lifecycle.json',row)
            fresh_expected=buffered.vectors()[0][3] if buffered_only else '200:'+cases.json_bytes(cases.DOMAIN).decode()+':used:clone'
            fresh_outbound=0 if buffered_only else 1
            base.require_result(row,fresh_expected,fresh_outbound)
            base.retire(client,probe,target,output,'fresh-after-lifecycle')
            result['cases'].append({'name':'fresh-after-lifecycle','outbound':fresh_outbound,'result':row['decoded']})
            stage='node-shutdown'
            result['shutdown']=shutdown_owned_node(client,node)
            peer.close();result['peer']=(buffered.peer_evidence if buffered_only else cases.peer_evidence)(peer.observation())
        require(base.build_evidence(artifact)==original,'fetch-conformance-built-input-changed')
        result.update(status='passed',signedExecution='passed',providerExecution='passed')
        write_json(output/'qualification.json',result);return result
    except BaseException:
        result.update(status='failed',stage=stage);write_json(output/'FAILED.json',result);raise
