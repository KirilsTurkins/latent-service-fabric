"""Build once and execute ordinary root/accepted-work cases on authenticated tools."""
from __future__ import annotations
from contextlib import ExitStack
import json
from pathlib import Path
import secrets
import tempfile
import time
from tools import qualify_typescript_fetch_runtime as base
from tools import typescript_root_lifecycle as cases
from tools.typescript_fetch_buffered import peer_evidence
from tools.qualify_typescript_fetch_conformance import shutdown_owned_node
from tools.build_observation import build_environment
from tools.build_process import run_bounded_result
from tools.build_process_signals import owned_cancellation
from tools.phase2_operator_process import require,write_json
from tools.phase2_operator_scenario import connect
from tools.phase3_resource_identity import file_identity
from tools.phase3_resource_os import Probe
from tools.rust_capsule_node import RecordingClient,deploy,call
from tools.rust_capsule_project import fresh
from tools.standard_http.peer import Peer
from tools.static_api.node import policy

def execute(artifact,native,output):
    output=fresh(output)
    result={'status':'in-progress','cases':[],'fullTicketQualification':False,
        'ownerLimits':dict(base.OWNER_LIMITS),'callbackOriginProven':False}
    before=base.build_evidence(artifact);stage='sign'
    try:
        signed=output/'releases'
        signature=run_bounded_result([str(native['capsule_authoring']),'demo-sign',str(signed),str(artifact)],
            output,build_environment(output),timeout_seconds=30,max_output_bytes=65536)
        require(signature.returncode==0,'typescript-root-lifecycle-signing')
        with tempfile.TemporaryDirectory(prefix='lsf-ts-root-lifecycle-') as temporary, \
                owned_cancellation() as cancellation,ExitStack() as cleanup:
            work=Path(temporary)
            for directory in ('client','node','peer'):(work/directory).mkdir(mode=0o700)
            authorization=('Bearer '+secrets.token_hex(32)).encode()
            credential=work/'peer/authorization';credential.write_bytes(authorization);credential.chmod(0o600)
            peer=Peer(authorization,maximum_seconds=300);cleanup.callback(peer.close)
            startup={'destinations':peer.provider_destinations(),
                'origins':{role:peer.origin(role) for role in ('primary','secondary')}}
            config=base.configuration(work/'node',signed,startup,credential)
            configuration=json.loads(config.read_text())
            configuration['providers']['log']={'identity':{'id':'log','tenant':'examples','service':'runtime-host','epoch':1}}
            configuration['providers']['bindings'].append({'name':'lifecycle-log','tenant':'examples',
                'consumerService':base.SERVICE,'providerService':'runtime-host','contract':cases.LOG,
                'providerBinding':'lifecycle-log-installed'})
            config.write_text(json.dumps(configuration,indent=2)+'\n',encoding='utf-8',newline='\n')
            client=RecordingClient(native['latent'],work/'client',cancellation,time.monotonic()+300,
                evidence=output/'controls',invocation_timeout_millis=120000,control_timeout_millis=125000)
            node=connect(client,native['latentd'],work/'node',config,'examples',1)
            cleanup.callback(node.close);probe=Probe(node,file_identity(native['latentd']))
            source=signed/'typescript-fetch'
            publication=client.call('release','publish-package',source/'package','--evidence',source/'evidence/index.json',
                '--operation-id','semantics-publish','--expected-generation','0')['data']['operation']['publication']['id']
            _runtime,authorized=base.grants(client,node,publication,startup['origins']['primary'])
            descriptor=next(row for row in node.startup_record['providers'] if row['id']=='log')
            require(descriptor['capability']==cases.LOG and descriptor['profile']=='activation-log-v1',
                'root-lifecycle-log-provider-profile')
            policy(client,'provider-binding','lifecycle-log-installed',{'formatVersion':1,'tenant':'examples',
                'capability':cases.LOG,'providerProfile':descriptor['profile'],
                'configurationDigest':descriptor['configurationDigest'],'configurationEpoch':1,
                'restriction':{'operations':['write']}})
            policy(client,'policy','lifecycle-log-allow',{'formatVersion':1,'tenant':'examples','rules':[{
                'id':'static-lifecycle-markers','effect':'allow',
                'principals':[{'kind':'administrator','subject':'workflow-operator'}],
                'services':[base.SERVICE],'publications':[publication],'capability':cases.LOG,
                'operations':['write'],'resources':{'kind':'log','levels':['info']},
                'ceiling':{'operations':8,'inputBytes':1024,'outputBytes':0,'wallTimeMillis':5000}}]})
            target=deploy(client,source/'deployment.json',publication,
                grants=[*authorized,{'capability':cases.LOG,'policy':'lifecycle-log-allow'}])
            rows=[('bootstrap',0,'ready|fresh=1',0,None)]
            for name,mode,expected,logged,wall in cases.CASES:
                if wall:rows.append(('deadline-bootstrap',0,'ready|fresh=1',0,wall))
                rows.extend(((name,mode,expected,logged,wall),('fresh-after-'+name,0,'ready|fresh=1',0,wall)))
            for name,mode,expected,logged,wall in rows:
                stage=name
                row=call(client,target,'typescript-fetch','run',[mode,'unused'],name,wall=wall)
                write_json(output/('invocation-'+name+'.json'),row)
                outcome=cases.require_outcome(row,expected,logged)
                base.retire(client,probe,target,output,name)
                result['cases'].append({'name':name,'mode':mode,'decoded':row['decoded'],
                    'outcome':outcome,'wallTimeLimitMillis':wall or target['budget']['wallTimeLimitMillis']})
            result['shutdown']=shutdown_owned_node(client,node)
            peer.close();result['peer']=peer_evidence(peer.observation())
        require(base.build_evidence(artifact)==before,'typescript-root-lifecycle-built-input-changed')
        result.update(status='passed',artifact=before)
        write_json(output/'qualification.json',result);return result
    except BaseException:
        result.update(status='failed',stage=stage);write_json(output/'FAILED.json',result);raise
