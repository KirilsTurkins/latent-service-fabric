"""Refuse false pending/retirement and compiler provenance observations."""
import copy
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from tools import resource_runtime_node as runtime
from tools.phase2_operator_process import WorkflowError
from tools.rust_capsule_node import configure


class ResourceRuntimeBoundaries(unittest.TestCase):
    def test_real_normal_derived_world_preserves_original_export_component_and_namespace(self):
        from tools.qualify_typescript_resource_runtime import checked_release
        world='examples:lsf-typescript-activation/selected@1.0.0'
        release={'name':'my-greeting','service':'my-greeting','world':world,'componentDigest':'sha256:'+'a'*64}
        capsule={'metadata':{'name':'examples/my-greeting','tenant':'examples'},
            'component':{'world':world,'digest':release['componentDigest']},
            'exports':['examples:resource-runtime/api@1.0.0']}
        build={'component':{'sha256':release['componentDigest']}}
        self.assertEqual(checked_release(release,capsule,build),release)
        for change in ('source-world','foreign-namespace','changed-export','changed-component','foreign-service'):
            r,c,b=copy.deepcopy((release,capsule,build))
            if change=='source-world':r['world']='examples:resource-runtime/service@1.0.0'
            elif change=='foreign-namespace':r['world']=c['component']['world']='foreign:lsf-typescript-activation/selected@1.0.0'
            elif change=='changed-export':c['exports']=['examples:other/api@1.0.0']
            elif change=='changed-component':r['componentDigest']=c['component']['digest']='sha256:'+'b'*64
            else:r['service']='other'
            with self.subTest(change=change),self.assertRaises(WorkflowError):checked_release(r,c,b)

    @staticmethod
    def capsule():
        return {'execution':{'limits':{'memoryBytes':134217728}},
                'imports':[{'contract':name,'optional':False} for name in (*runtime.SCALARS,runtime.ACTIVATION)]}

    def test_configuration_retains_original_cell_budgets_and_explicit_per_tenant_aliases(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);node=root/'node';node.mkdir();signed=root/'signed';signed.mkdir()
            (signed/'policy.json').write_bytes(b'{}\n')
            _path,settings=configure(node,signed,12345,language='typescript')
            before=copy.deepcopy(settings)
            selected=runtime.configure(settings,self.capsule())
            self.assertEqual(selected['workers'],before['workers'])
            self.assertEqual(selected['cells'],before['cells'])
            self.assertEqual(selected['providers']['http'],before['providers']['http'])
            self.assertEqual(len(selected['providers']['bindings']),9)
            self.assertEqual(selected['providers']['activationRuntime']['limits'],runtime.LIMITS)
            alias=selected['providers']['scalarAliases'][-1]
            self.assertEqual(alias,{'source':'activation','identity':{'id':'activation-foreign',
                'tenant':'foreign','service':'foreign-activation','epoch':1}})
            bindings=[b for b in selected['providers']['bindings'] if b['contract']==runtime.ACTIVATION]
            self.assertEqual([b['tenant'] for b in bindings],['examples','foreign'])
            self.assertTrue(all(b['consumerService']=='my-greeting' for b in bindings))
            self.assertNotIn('grants',selected['providers']['activationRuntime'])

    def test_activation_identity_keeps_the_native_installation_scope_distinct_from_clocks(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);node=root/'node';node.mkdir();signed=root/'signed';signed.mkdir()
            (signed/'policy.json').write_bytes(b'{}\n')
            _path,settings=configure(node,signed,12345,language='typescript')
            runtime.configure(settings,self.capsule())
            providers=settings['providers'];activation=providers['activationRuntime']['identity']
            # The native installation rejects a shared tenant/service with clocks.
            for field in ('http','clockMonotonic','clockWall'):
                identity=providers[field]['identity']
                self.assertNotEqual((activation['tenant'],activation['service']),
                                    (identity['tenant'],identity['service']))
            self.assertEqual(activation['service'],'activation-host')
            self.assertEqual(providers['clockMonotonic']['identity']['service'],'runtime-host')
            self.assertEqual(providers['clockWall']['identity']['service'],'runtime-host')
            bindings=[b for b in providers['bindings'] if b['contract']==runtime.ACTIVATION]
            self.assertEqual([(b['tenant'],b['providerService']) for b in bindings],
                             [('examples','activation-host'),('foreign','foreign-activation')])
            self.assertEqual(providers['activationRuntime']['limits'],runtime.LIMITS)

    def test_unknown_optional_duplicate_or_undeclared_runtime_import_is_refused(self):
        for change in ('missing','optional','duplicate','foreign'):
            capsule=self.capsule()
            if change=='missing':capsule['imports'].pop()
            elif change=='optional':capsule['imports'][-1]['optional']=True
            elif change=='duplicate':capsule['imports'][-1]=capsule['imports'][0]
            else:capsule['imports'][-1]['contract']='outside:unknown/clock@1.0.0'
            with self.subTest(change=change),self.assertRaisesRegex(WorkflowError,'exact-declared-imports'):
                runtime.configure({},capsule)

    @staticmethod
    def witness():
        inventory={'topology':{'available':True,'complete':True,'entries':[
            {'name':name,'activeCount':'1'} for name in runtime.LIVE]}}
        usage={'tenantUsage':{'scope':'tenant','unavailable':[],'counters':{'calls':'1','sessions':'1'}},
               'nodeUsage':{'scope':'node','unavailable':[],'counters':{'broker_calls':'1'}}}
        identity={'activation':'node-stop-pending','rootActivation':'node-stop-pending','capability':runtime.ACTIVATION,
                  'providerProfile':'activation-owned-v1'}
        def row(sequence,kind,operation):
            selected={**identity,'operation':operation}
            if operation=='timer-start':selected['providerOutcome']='AUDIT_PROVIDER_OUTCOME_HOST_COMPLETED'
            return {'epoch':'a'*32,'sequence':str(sequence),'data':{'observation':{
                'kind':'PHASE2_AUDIT_EVENT_KIND_CAPABILITY_'+kind,
                'outcome':'AUDIT_OBSERVATION_OUTCOME_SUCCEEDED','identities':{'capability':selected}}}}
        pages=[{'category':'success','outcomeKnown':True,'data':{'page':{'nextPageToken':None},
            'coverage':{'droppedObservations':'0'},'records':[
                row(1,'PROVIDER_OUTCOME','timer-start'),row(2,'GRANT_ALLOWED','timer-next')]}}]
        return inventory,usage,pages

    @staticmethod
    def timer_records():
        return (runtime.timer_observer.PREFIX+b'|pending|start-accepted|1|2|0|1\n'+
                runtime.timer_observer.PREFIX+b'|pending|next-entered|2|2|1|1\n')

    def test_pending_requires_later_real_timer_wait_and_positive_physical_provider_owners(self):
        inventory,usage,pages=self.witness()
        proof=runtime.pending_witness(inventory,usage,pages,'node-stop-pending',self.timer_records())
        self.assertTrue(proof['retainedProviderCall'])
        self.assertEqual(proof['completedTimerStarts'],[1]);self.assertEqual(proof['laterTimerWaitAdmissions'],[2])
        for change in ('store-zero','call-zero','missing-start','missing-wait','wrong-root','earlier-wait'):
            i,u,p=copy.deepcopy((inventory,usage,pages));records=p[0]['data']['records']
            if change=='store-zero':i['topology']['entries'][2]['activeCount']='0'
            elif change=='call-zero':u['nodeUsage']['counters']['broker_calls']='0'
            elif change=='missing-start':records.pop(0)
            elif change=='missing-wait':records.pop()
            elif change=='wrong-root':
                for row in records:row['data']['observation']['identities']['capability']['activation']='other'
            else:records.reverse();records[0]['sequence']='1';records[1]['sequence']='2'
            with self.subTest(change=change):self.assertIsNone(runtime.pending_witness(i,u,p,'node-stop-pending',self.timer_records()))

    def test_only_exact_optional_audit_refusal_retains_native_and_physical_barriers(self):
        inventory,usage,_pages=self.witness()
        refused={'schemaVersion':'latent.cli.result.v1','category':'platform-failure','command':'audit query',
            'data':{},'error':{'code':'resource-exhausted','details':[],
                'message':'The platform reported a failure.','retryable':False},
            'outcomeKnown':True,'requestDispatched':True}
        proof=runtime.pending_witness(inventory,usage,[refused],'node-stop-pending',self.timer_records())
        self.assertTrue(proof['retainedProviderCall'])
        self.assertFalse(proof['auditReadRefusalIsBarrierEvidence'])
        self.assertFalse(proof['auditReadRefusal']['barrierEvidence'])
        self.assertIsNone(runtime.pending_witness(inventory,usage,[refused],'node-stop-pending',b''))
        missing=copy.deepcopy(inventory);missing['topology']['entries'][0]['activeCount']='0'
        self.assertIsNone(runtime.pending_witness(missing,usage,[refused],'node-stop-pending',self.timer_records()))
        for change in ('unknown-error','unknown-outcome','raw-detail','wrong-command','partial-data','duplicate'):
            selected=copy.deepcopy(refused);pages=[selected]
            if change=='unknown-error':selected['error']['code']='internal'
            elif change=='unknown-outcome':selected['outcomeKnown']=False
            elif change=='raw-detail':selected['error']['details']=['untrusted']
            elif change=='wrong-command':selected['command']='invoke'
            elif change=='partial-data':selected['data']={'page':{'nextPageToken':None}}
            else:pages.append(copy.deepcopy(refused))
            with self.subTest(change=change),self.assertRaises(WorkflowError):
                runtime.pending_witness(inventory,usage,pages,'node-stop-pending',self.timer_records())

    def test_known_loss_requires_native_token_success_and_preserves_zero_loss_refusal(self):
        inventory,usage,pages=self.witness();pages[0]['data']['records']=[]
        self.assertIsNone(runtime.pending_witness(inventory,usage,pages,'node-stop-pending',self.timer_records()))
        pages[0]['data']['coverage']['droppedObservations']='1194'
        proof=runtime.pending_witness(inventory,usage,pages,'node-stop-pending',self.timer_records())
        self.assertFalse(proof['auditTimerCorrelationAvailable']);self.assertTrue(proof['explicitlyLossyAuditCapture'])
        self.assertEqual(proof['auditDroppedObservations'],[1194])
        self.assertIsNone(runtime.pending_witness(inventory,usage,pages,'node-stop-pending',b''))
        retired=copy.deepcopy(inventory);retired['topology']['entries'][0]['activeCount']='0'
        self.assertIsNone(runtime.pending_witness(retired,usage,pages,'node-stop-pending',self.timer_records()))
        for invalid in (True,'-1','not-a-counter'):
            pages[0]['data']['coverage']['droppedObservations']=invalid
            with self.subTest(invalid=invalid),self.assertRaises(WorkflowError):
                runtime.pending_witness(inventory,usage,pages,'node-stop-pending',self.timer_records())

    def test_prior_native_pair_before_this_invocation_is_never_a_pending_witness(self):
        inventory,usage,pages=self.witness();pages[0]['data']['records']=[]
        pages[0]['data']['coverage']['droppedObservations']='1'
        def read(*args,**kwargs):
            if args[0]=='audit':return pages[0]
            if args[0]=='node':return {'data':{'inventory':inventory}}
            if args[0]=='capability':return {'data':usage}
            self.fail('unexpected control')
        raw=self.timer_records()
        pending=SimpleNamespace(owner=SimpleNamespace(exited=lambda:False),
            authoring_activation='node-stop-pending',authoring_started_unix_millis=1)
        client=SimpleNamespace(deadline=time.monotonic()+100,call=read,
            node=SimpleNamespace(drain=lambda:None,buffers=[b'',raw]))
        with tempfile.TemporaryDirectory() as temporary,patch.object(runtime,'sample',return_value={}),patch.object(runtime.time,'sleep'):
            output=Path(temporary)
            with self.assertRaisesRegex(RuntimeError,'pending-witness-attempts'):
                runtime.wait_pending(client,pending,None,{'name':'controlled'},output,'old-pair',observer_offset=len(raw))
            observed=runtime.wait_pending(client,pending,None,{'name':'controlled'},output,'new-pair',observer_offset=0)
            self.assertTrue(observed['witness']['retainedProviderCall'])

    def test_completed_or_dispatched_audit_never_substitutes_for_actual_accepted_timer_wait(self):
        i,u,p=self.witness()
        for raw in (b'',runtime.timer_observer.PREFIX+b'|pending|start-accepted|1|2|0|1\n'):
            with self.subTest(raw=raw):
                self.assertIsNone(runtime.pending_witness(i,u,p,'node-stop-pending',raw))
        for raw in (self.timer_records().replace(b'next-entered',b'host-dispatched'),
                    self.timer_records().replace(b'|2|2|1|1',b'|2|2|0|1'),
                    self.timer_records()+runtime.timer_observer.PREFIX+b'|pending|root-close|3|2|1|1\n',
                    self.timer_records()+runtime.timer_observer.PREFIX+b'|overflow\n'):
            with self.subTest(raw=raw),self.assertRaises(WorkflowError):
                runtime.pending_witness(i,u,p,'node-stop-pending',raw)
        self.assertFalse(runtime.pending_witness(i,u,p,'node-stop-pending',self.timer_records())
                         ['auditEventsAloneProveTypedSuccess'])

    def test_pending_rejects_unavailable_incomplete_duplicate_and_malformed_observations(self):
        for change in ('incomplete','unavailable','scope','duplicate','bool','negative','epoch','page'):
            i,u,p=self.witness()
            if change=='incomplete':i['topology']['complete']=False
            elif change=='unavailable':u['tenantUsage']['unavailable']=['calls']
            elif change=='scope':u['nodeUsage']['scope']='tenant'
            elif change=='duplicate':p[0]['data']['records'].append(copy.deepcopy(p[0]['data']['records'][0]))
            elif change=='bool':i['topology']['entries'][0]['activeCount']=True
            elif change=='negative':u['nodeUsage']['counters']['broker_calls']='-1'
            elif change=='epoch':p[0]['data']['records'][0]['epoch']='unknown'
            else:p[0]['data']['page']['nextPageToken']='not-complete'
            with self.subTest(change=change),self.assertRaises(WorkflowError):
                runtime.pending_witness(i,u,p,'node-stop-pending',self.timer_records())

    def test_completed_process_is_not_a_pending_witness_and_never_triggers_cancellation(self):
        client=SimpleNamespace(deadline=time.monotonic()+1,call=Mock())
        pending=SimpleNamespace(owner=SimpleNamespace(exited=lambda:True))
        with self.assertRaisesRegex(WorkflowError,'real-pending-before-terminal'):
            runtime.wait_pending(client,pending,None,None,None,'closed-source-control')
        client.call.assert_not_called()

    def test_pending_read_budget_is_applied_to_real_cli_deadline_and_restored_on_failure(self):
        original=time.monotonic()+100
        def failed_drain():
            self.assertLessEqual(client.deadline,time.monotonic()+10)
            raise WorkflowError('owned-drain-control')
        client=SimpleNamespace(deadline=original,node=SimpleNamespace(drain=failed_drain))
        pending=SimpleNamespace(owner=SimpleNamespace(exited=lambda:False))
        with self.assertRaisesRegex(WorkflowError,'owned-drain-control'):
            runtime.wait_pending(client,pending,None,None,None,'source-control')
        self.assertEqual(client.deadline,original)

if __name__=='__main__':unittest.main()
