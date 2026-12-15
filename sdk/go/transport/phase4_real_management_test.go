package transport_test

import (
	"context"
	"errors"
	"fmt"
	"os"
	"reflect"
	"strconv"
	"testing"
	"time"

	"latent.dev/sdk/go/profile"
	tx "latent.dev/sdk/go/transaction"
	"latent.dev/sdk/go/transport"
)

type liveManagement struct {
	*testing.T
	ctx         context.Context
	client      *transport.Client
	current     tx.TransactionProfile
	publication profile.PublicationRef
	namespace   tx.NamespaceSelector
}

func (p liveManagement) field(name string) string {
	p.Helper()
	return rejectionField(p.T, "LSF_401_"+name)
}

func (p liveManagement) number(name string) uint64 {
	p.Helper()
	n, err := strconv.ParseUint(p.field(name), 10, 64)
	if err != nil {
		p.Fatal("invalid management generation")
	}
	return n
}

func (p liveManagement) identity(r *tx.EffectReceipt) {
	p.Helper()
	if r == nil || r.CommandId != p.field("ORIGINAL_ID") || r.CommandAttemptId != p.field("ORIGINAL_ATTEMPT") || r.EffectId != p.field("ORIGINAL_EFFECT") {
		p.Fatal("effect does not belong to original commit")
	}
}

func (p liveManagement) dispatcher() tx.InspectDispatcherRequest {
	return tx.InspectDispatcherRequest{Profile: &p.current, Scope: tx.DispatcherScopeNode}
}

func (p liveManagement) original(selector *tx.CommandSelector) {
	opts := profile.CallOptions{}
	lookup, err := p.client.LookupCommit(p.ctx, tx.LookupCommitRequest{Profile: &p.current, Command: selector, ReceiptId: p.field("ORIGINAL_RECEIPT"), AuthorizationPublication: &p.publication}, opts)
	row := lookup.Value.Command
	if err != nil || row == nil || row.CommandId != p.field("ORIGINAL_ID") || row.AttemptId != p.field("ORIGINAL_ATTEMPT") || row.Outcome != tx.CommandOutcomeCommitted || row.Commit == nil || row.Commit.ReceiptId != p.field("ORIGINAL_RECEIPT") {
		p.Fatal("commit receipt changed")
	}
	attempt := row.AttemptId
	result, err := p.client.CancelCommand(p.ctx, tx.CancelCommandRequest{Command: &tx.LookupCommandRequest{Profile: &p.current, Command: selector, AttemptId: &attempt, AuthorizationPublication: &p.publication}, Reason: "external-observed-commit"}, opts)
	if err != nil || result.Value.Disposition != tx.CommandCancelDispositionAlreadyCommitted || result.Value.Command == nil || result.Value.Command.CommandId != row.CommandId {
		p.Fatal("postcommit cancellation changed the outcome")
	}
	_, err = p.client.InspectDispatcher(p.ctx, p.dispatcher(), opts)
	var failure *tx.ClientFailure
	if !errors.As(err, &failure) || failure.Transport == nil || failure.Transport.GrpcStatus == nil || *failure.Transport.GrpcStatus != 7 {
		p.Fatal("application must not inspect the node dispatcher")
	}
}

func (p liveManagement) effect(settled bool) {
	command := tx.CommandSelector{Namespace: &p.namespace, Operation: "update", ClientKey: p.field("COMMAND_KEY")}
	if !settled {
		p.original(&command)
	}
	target := tx.GetEffectRequest{Profile: &p.current, Command: &command, EffectId: p.field("ORIGINAL_EFFECT"), AuthorizationPublication: &p.publication}
	actual, err := p.client.GetEffect(p.ctx, target, profile.CallOptions{})
	if err != nil {
		p.Fatal("read original effect")
	}
	p.identity(actual.Value.Effect)
	expected := tx.EffectDispositionPending
	if settled {
		expected = tx.EffectDispositionProviderAcknowledged
	}
	if actual.Value.Effect.Disposition != expected || (actual.Value.Effect.ProviderReceipt != nil) != settled {
		p.Fatal("wrong effect disposition")
	}
	var cursor *[]byte
	var last tx.EffectDisposition
	for range 8 {
		history, err := p.client.ListEffectHistory(p.ctx, tx.ListEffectHistoryRequest{Effect: &target, Page: &tx.PageRequest{Limit: 1, Cursor: cursor}}, profile.CallOptions{})
		page := history.Value.Page
		if err != nil || page == nil || page.ReturnedCount > 1 || int(page.ReturnedCount) != len(history.Value.Receipts) || page.EncodedBytes == 0 {
			p.Fatal("invalid bounded history page")
		}
		for _, row := range history.Value.Receipts {
			p.identity(&row)
			last = row.Disposition
		}
		cursor = page.NextCursor
		if cursor == nil {
			if (settled && last != expected) || (!settled && last != tx.EffectDispositionUnspecified) {
				p.Fatal("history did not match original effect")
			}
			return
		}
	}
	p.Fatal("history did not terminate")
}

func (p liveManagement) manage() {
	opts := profile.CallOptions{}
	got, err := p.client.InspectNamespace(p.ctx, tx.InspectNamespaceRequest{Profile: &p.current, Namespace: &p.namespace, AuthorizationPublication: &p.publication}, opts)
	ns := got.Value.Namespace
	if err != nil || ns == nil || ns.CommandCount != 19 || ns.PendingEffectCount != 7 {
		p.Fatal("namespace changed")
	}
	status, err := p.client.InspectDispatcher(p.ctx, p.dispatcher(), opts)
	before := tx.DispatcherGeneration{OwnerEpoch: p.number("OWNER_EPOCH"), Revision: p.number("REVISION")}
	state := status.Value.Dispatcher
	if err != nil || state == nil || !state.Paused || state.PendingEffects != 7 || status.Value.AuditAck == nil || !reflect.DeepEqual(state.Generation, &before) {
		p.Fatal("dispatcher does not match expected generation")
	}
	request := tx.ControlDispatcherRequest{Profile: &p.current, Scope: tx.DispatcherScopeNode, Action: tx.DispatcherActionPause, OperationId: p.field("CONTROL_ID"), ExpectedGeneration: &before}
	stale, invalid := request, p.current
	invalid.Profile = "lsf-transaction-invalid"
	stale.Profile = &invalid
	if _, err := p.client.ControlDispatcher(p.ctx, stale, opts); err == nil {
		p.Fatal("accepted wrong transaction profile")
	}
	result, err := p.client.ControlDispatcher(p.ctx, request, opts)
	receipt := result.Value.Receipt
	after := tx.DispatcherGeneration{OwnerEpoch: before.OwnerEpoch, Revision: before.Revision + 1}
	if err != nil || receipt == nil || !result.Value.Paused || !result.Value.Published || result.Value.Replayed || result.Value.AuditAck == nil ||
		receipt.OperationId != request.OperationId || !reflect.DeepEqual(receipt.BeforeGeneration, &before) || !reflect.DeepEqual(receipt.AfterGeneration, &after) {
		p.Fatal("guarded pause not published")
	}
	saved, err := p.client.GetDispatcherOperation(p.ctx, tx.GetDispatcherOperationRequest{Original: &request}, opts)
	if err != nil || saved.Value.AuditAck == nil || !reflect.DeepEqual(saved.Value.Receipt, receipt) {
		p.Fatal("original operator receipt not recovered")
	}
}

func TestPhase4OriginalEffectsAndGuardedDispatcher(t *testing.T) {
	if os.Getenv("LSF_401_LIVE") != "1" {
		t.Skip("requires a separate signed node and explicit role")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	p := liveManagement{T: t, ctx: ctx, current: tx.CurrentProfile()}
	client, err := transport.New(ctx, transport.DefaultConfig("http://"+p.field("ENDPOINT"), p.field("TOKEN")))
	if err != nil {
		t.Fatal("client unavailable")
	}
	p.client = client
	defer func() {
		if err := client.Close(); err != nil {
			t.Error("management client did not retire")
		}
	}()
	p.namespace = tx.NamespaceSelector{Tenant: p.field("TENANT"), Namespace: p.field("NAMESPACE"), Incarnation: p.field("INCARNATION")}
	p.publication = profile.PublicationRef{Tenant: p.namespace.Tenant, Id: p.field("PUBLICATION")}
	switch p.field("MODE") {
	case "pending":
		p.effect(false)
		fmt.Println("ORIGINAL_EFFECT_PENDING")
	case "settled":
		p.effect(true)
		fmt.Println("EFFECT_HISTORY_ACKNOWLEDGED")
	case "management":
		p.manage()
		fmt.Println("GUARDED_PAUSE_RECOVERED")
	default:
		t.Fatal("missing explicit mode")
	}
}
