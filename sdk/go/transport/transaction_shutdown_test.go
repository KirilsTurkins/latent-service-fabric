package transport

import (
	"bytes"
	"context"
	"net/http"
	"strings"
	"testing"
	"time"

	"latent.dev/sdk/go/internal/rpc/transactionv1"
	"latent.dev/sdk/go/profile"
	tx "latent.dev/sdk/go/transaction"
)

// A full command queue still permits reading a previous command. Closing the
// transport must distinguish the command on the wire from the one waiting.
func TestTransactionRecoveryAndShutdownWithFullQueue(t *testing.T) {
	entered := make(chan struct{}, 1)
	retired := make(chan struct{}, 1)
	peer := newPeer(t, func(w http.ResponseWriter, r *http.Request) {
		if strings.HasSuffix(r.URL.Path, "/InvokeCommand") {
			decodePeerRequest(t, r, &transactionv1.InvokeCommandRequest{})
			entered <- struct{}{}
			<-r.Context().Done()
			retired <- struct{}{}
			return
		}
		decodePeerRequest(t, r, &transactionv1.LookupCommandRequest{})
		original := tx.LookupCommandResponse{Command: transactionCommandFixture(tx.CommandOutcomeCommitted, true)}
		peerReply(w, transactionWireFixture(t, original, &transactionv1.LookupCommandResponse{}))
	})
	client := testClient(t, peer, func(config *Config) {
		config.MaxInFlight, config.ReservedRecovery, config.MaxQueued = 2, 1, 1
	})
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	submit := func(key string) <-chan error {
		request := transactionInvokeFixture()
		request.Command.ClientKey = key
		result := make(chan error, 1)
		go func() {
			_, err := client.InvokeCommand(ctx, request, profile.CallOptions{})
			result <- err
		}()
		return result
	}
	active := submit("active-key")
	select {
	case <-entered:
	case <-ctx.Done():
		t.Fatal("first command never reached the peer")
	}
	queued := submit("queued-key")
	waitFor(t, func() bool { return client.Snapshot().Queued == 1 })
	overflow := transactionFailureFixture(t, boundedResult(t, submit("overflow-key")), profile.FailureCategoryLimit)
	if overflow.Transport.Dispatched || overflow.Identity.Command.ClientKey != "overflow-key" {
		t.Fatal("full command queue lost the refused identity")
	}
	lookup, err := client.LookupCommand(ctx, transactionLookupFixture(nil), profile.CallOptions{})
	if err != nil || lookup.Metadata.Observed.Command.Commit.ReceiptId != "receipt-a" || peer.requests.Load() != 2 {
		t.Fatal("command traffic blocked recovery of the original receipt", err)
	}
	waitFor(t, func() bool {
		got := client.Snapshot()
		return got.Queued == 1 && got.InFlight == 1 && got.WireConcurrencySlots == 1
	})
	if err := client.Close(); err != nil {
		t.Fatal(err)
	}
	check := func(result <-chan error, key string, dispatched bool, outcome profile.OutcomeKnowledge) {
		t.Helper()
		failure := transactionFailureFixture(t, boundedResult(t, result), profile.FailureCategoryTransport)
		id := failure.Identity
		if id.Command == nil || id.Command.ClientKey != key || len(id.ExpectedVersions) != 1 ||
			id.ExpectedVersions[0].Version == nil || !bytes.Equal(*id.ExpectedVersions[0].Version, []byte{1}) ||
			failure.Transport.Dispatched != dispatched || failure.Transport.Outcome != outcome || failure.Observed != nil {
			t.Fatalf("wrong disposition or recovery identity for %s", key)
		}
	}
	check(active, "active-key", true, profile.OutcomeKnowledgeUnknown)
	check(queued, "queued-key", false, profile.OutcomeKnowledgeNotDispatched)
	select {
	case <-retired:
	case <-ctx.Done():
		t.Fatal("peer still has a live command after close")
	}
	// net/http counts an unacknowledged RST_STREAM in InFlight, even
	// on a closed connection. Check physical owners and peer retirement
	// independently, and ensure the one interrupted stream cannot be reused.
	got := client.Snapshot()
	if !got.Closed || !got.Reaped || got.InFlight != 0 || got.Queued != 0 ||
		got.WireConcurrencySlots > 1 || client.channel.Available() != 0 || peer.requests.Load() != 2 {
		t.Fatalf("after shutdown: %+v, requests: %d", got, peer.requests.Load())
	}
}
