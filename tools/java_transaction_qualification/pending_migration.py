"""Keep a v1 command and its original unattempted effect through a signed writer cutover."""
from __future__ import annotations

from . import http, lifecycle, pending_controls as controls
from .campaign import command_input, precondition, rpc_result
from .inputs import require
from .offline_campaign import OfflineCampaign


def pending_identity(effect, original):
    require(original['disposition'] == 'committed' and len(original['effect-ids']) == 1
            and effect['effectId'] == original['effect-ids'][0]
            and effect['commandId'] == original['command-id']
            and effect['commandAttemptId'] == original['attempt-id']
            and effect['disposition'] == 'EFFECT_DISPOSITION_PENDING'
            and effect['dispatchAttempt'] == 0 and effect['providerReceipt'] is None,
            'pending-migration-preserves-original-unattempted-effect')


def delivery_counts(observed, total):
    require(observed['posts'] == observed['mutations'] == observed['retainedRecords'] == total
            and observed['duplicatePosts'] == 0, 'pending-migration-exact-recipient-counts')


class PendingMigration(OfflineCampaign):
    def __init__(self, campaign, helper, directory):
        super().__init__(campaign, helper, directory)
        require(self.current_v2 and self.node.current_program == 'pending-migration'
                and self.node.current_activation.active == 'put-once-legacy-v1'
                and getattr(campaign.peer, 'current_http', False), 'explicit-current-pending-migration')

    def edit(self, count, key):
        _, fresh = self.campaign.query(count)
        entry = self.campaign.result(self.campaign.socket('command', original_key=key,
            body=command_input(1), condition=precondition(fresh)))
        require(entry['disposition'] == 'committed' and http.aggregate(entry)['count'] == str(count + 1)
                and len(entry['effect-ids']) == 1, 'pending-migration-real-signed-edit')
        self.campaign.originals[key] = entry
        self.campaign.query(count + 1, minimum=entry['state-view'])
        return entry

    def retained(self, publication, key, source, expected_pending):
        original = self.campaign.originals[key]
        http.replay(original, self.campaign.original(key))
        record = lifecycle.lookup(self.client, publication, key)
        rpc_result(record, original, source, key)
        inspected = lifecycle.effect(self.client, publication, key, original['effect-ids'][0])
        pending_identity(inspected, original)
        status = controls.drained_dispatcher(self.client)
        require(status['pendingEffects'] == str(expected_pending), 'exact-pending-depth-through-cutover')
        return {'command': record, 'effect': inspected, 'dispatcher': status}

    def execute(self):
        c = self.campaign
        legacy = c.publications['put-once-legacy-v1']
        compatible = c.publications['put-once-compatible-v2']
        writer = c.publications[self.writer]
        require(len({legacy, compatible, writer}) == 3, 'independent-signed-writers-required')
        _, initial = c.query(0)
        c.establish_originals(legacy, initial)
        controls.control_dispatcher(self.client, 'pause', 'pause-before-schema-change')
        controls.drained_dispatcher(self.client)
        before = self.recipient('pre-cutover')
        delivery_counts(before, 2)
        old_key, new_key = 'held-v1', 'held-v2'
        old = self.edit(3, old_key)
        original = self.retained(legacy, old_key, legacy, 1)
        c.deploy('put-once-compatible-v2')
        self.configuration = c.full_path
        switched = self.retained(compatible, old_key, legacy, 1)
        self.client.evidence.passed('signed-v1-pending-compatible-reader', {
            'original': original, 'compatible': switched, 'pendingCommit': old})
        _, snapshot, _ = self.schema(4)
        require(self.native.calls == 11 and self.native.inspections == 4,
                'bounded-reopened-migration-archives-and-phases')
        migrated = self.retained(writer, old_key, legacy, 1)
        require(self.recipient('writer-before-edit') == before, 'migration-created-no-remote-request')
        self.client.evidence.passed('signed-v2-retained-v1-pending', {
            'writer': migrated, 'writerSnapshot': snapshot, 'prior': original})
        updated = self.edit(4, new_key)
        require(old['command-id'] != updated['command-id'] and old['effect-ids'] != updated['effect-ids'],
                'separate-writer-original-effect-identities')
        current = self.retained(writer, new_key, writer, 2)
        preserved = self.retained(writer, old_key, legacy, 2)
        require(self.recipient('writer-both-pending') == before, 'explicit-resume-required-for-both-publications')
        controls.control_dispatcher(self.client, 'resume', 'resume-mixed-publications')
        delivered = {}
        for key in (old_key, new_key):
            entry = c.originals[key]
            effect = c.wait_effect(writer, key, entry)
            require(effect['dispatchAttempt'] == 1 and effect['providerReceipt'] is not None,
                    'mixed-publication-first-acknowledgement')
            delivered[key] = {'effect': effect, 'remote': c.peer_record(effect['effectId'])}
        controls.control_dispatcher(self.client, 'pause', 'drain-mixed-publications')
        final = controls.drained_dispatcher(self.client)
        require(final['pendingEffects'] == final['uncertainEffects'] == final['blockedEffects'] == '0',
                'mixed-publication-drain')
        self.originals('mixed')
        c.query(5)
        after = self.recipient('writer-drained')
        delivery_counts(after, 4)
        self.client.evidence.passed('signed-mixed-writer-delivery', {
            'legacy': preserved, 'writer': current, 'recipients': delivered, 'stopped': final,
            'requestsBefore': before, 'requestsAfter': after})
        return {'nativeActions': self.native.calls, 'originalPublications': 2, 'httpRequests': c.request_count,
                'pendingAcrossMigration': 1, 'acknowledgedAfterMigration': 2, 'recipientMutations': 4}
