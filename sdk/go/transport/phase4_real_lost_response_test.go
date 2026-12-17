package transport_test

import (
	"bytes"
	"context"
	"encoding/hex"
	"errors"
	"fmt"
	"os"
	"testing"
	"time"

	"latent.dev/sdk/go/profile"
	tx "latent.dev/sdk/go/transaction"
	"latent.dev/sdk/go/transport"
)

func lostCommandKey() string {
	if os.Getenv("LSF_401_DRAIN_SIGNAL") != "" {
		return "go-sdk-shutdown"
	}
	if os.Getenv("LSF_401_BEFORE_COMMIT") == "1" {
		return "go-sdk-before-commit"
	}
	return "go-sdk-lost-response"
}

func lostSelector(t *testing.T) tx.CommandSelector {
	return tx.CommandSelector{Namespace: &tx.NamespaceSelector{Tenant: rejectionField(t, "LSF_401_TENANT"), Namespace: rejectionField(t, "LSF_401_NAMESPACE"), Incarnation: rejectionField(t, "LSF_401_INCARNATION")}, Operation: "update", ClientKey: lostCommandKey()}
}
func shutdownHeldCommand(t *testing.T, client *transport.Client, ctx context.Context, request tx.InvokeCommandRequest, signal string) error {
	t.Helper()
	finished := make(chan error, 1)
	go func() {
		_, err := client.InvokeCommand(ctx, request, profile.CallOptions{})
		finished <- err
	}()
	tick := time.NewTicker(10 * time.Millisecond)
	defer tick.Stop()
	for {
		select {
		case <-ctx.Done():
			t.Fatal("held command deadline")
		case <-finished:
			t.Fatal("call completed before shutdown")
		case <-tick.C:
			if _, err := os.Stat(signal); errors.Is(err, os.ErrNotExist) {
				continue
			} else if err != nil {
				t.Fatal("held command observation failed")
			}
			if err := client.Close(); err != nil {
				t.Fatal("client shutdown did not complete")
			}
			select {
			case err := <-finished:
				return err
			case <-ctx.Done():
				t.Fatal("command did not retire on shutdown")
			}
		}
	}
}

func TestPhase4LostCommittedResponseAgainstRealNode(t *testing.T) {
	if os.Getenv("LSF_401_LIVE") != "1" {
		t.Skip("requires separate node and response-blocking fault fixture")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	config := transport.DefaultConfig("http://"+rejectionField(t, "LSF_401_ENDPOINT"), rejectionField(t, "LSF_401_TOKEN"))
	signal := os.Getenv("LSF_401_DRAIN_SIGNAL")
	if signal != "" || os.Getenv("LSF_401_CANCEL_AFTER_DISPATCH") == "1" {
		config.DefaultTimeout = 15 * time.Second
	}
	client, err := transport.New(ctx, config)
	if err != nil {
		t.Fatalf("client: %v", err)
	}
	defer func() {
		if err := client.Close(); err != nil {
			t.Error("client retirement")
		}
	}()
	version, err := hex.DecodeString(rejectionField(t, "LSF_401_EXPECTED_VERSION_HEX"))
	if err != nil || len(version) == 0 {
		t.Fatal("invalid version")
	}
	tenant, key, wall := rejectionField(t, "LSF_401_TENANT"), lostCommandKey(), phase4FixtureWallLimit(t)
	current, selector := tx.CurrentProfile(), lostSelector(t)
	request := tx.InvokeCommandRequest{Profile: &current, Command: &selector, InputFormat: "lsf-wit-values-v1", ExpectedVersions: []tx.ExpectedVersion{{Key: []byte("aggregate/count"), Version: &version}}, Invocation: &profile.InvokeRequest{ActivationId: &key, Target: phase4AggregateTarget(tenant, "update"), Payload: []byte(`[{"delta":1,"reject":false}]`), MediaType: "application/vnd.latent.wit-values.v1+json", Budget: &profile.ResourceBudget{CpuFuel: 1000000000, MemoryBytes: 67108864, StateReadBytes: 4194304, StateWriteBytes: 2097152, EffectCount: 1, WallTimeLimitMillis: &wall}}}
	cancellation := os.Getenv("LSF_401_CANCEL_AFTER_DISPATCH") == "1"
	if cancellation {
		timer := time.AfterFunc(5*time.Second, cancel)
		defer timer.Stop()
	}
	if signal != "" {
		err = shutdownHeldCommand(t, client, ctx, request, signal)
	} else {
		_, err = client.InvokeCommand(ctx, request, profile.CallOptions{})
	}
	if err == nil {
		t.Fatal("response-blocked call unexpectedly succeeded")
	}
	var failure *tx.ClientFailure
	if !errors.As(err, &failure) || failure.Transport == nil || !failure.Transport.Dispatched || failure.Transport.Outcome != profile.OutcomeKnowledgeUnknown {
		t.Fatalf("expected dispatched unknown outcome: %v", err)
	}
	if failure.Identity.Command == nil || failure.Identity.Command.ClientKey != key || failure.Observed != nil {
		t.Fatal("original identity missing or durable outcome fabricated")
	}
	if signal != "" {
		fmt.Println("SHUTDOWN_COMMIT_UNKNOWN")
	}
	if cancellation {
		if !errors.Is(err, context.Canceled) {
			t.Fatal("expected caller cancellation after dispatch")
		}
		fmt.Println("CANCELLED_COMMIT_UNKNOWN")
	}
	fmt.Println("LOST_RESPONSE_UNKNOWN")
}
func TestPhase4RecoverLostCommitAgainstRealNode(t *testing.T) {
	if os.Getenv("LSF_401_LIVE") != "1" {
		t.Skip("requires original commit and fresh node connection")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	client, err := transport.New(ctx, transport.DefaultConfig("http://"+rejectionField(t, "LSF_401_ENDPOINT"), rejectionField(t, "LSF_401_TOKEN")))
	if err != nil {
		t.Fatalf("client: %v", err)
	}
	defer func() {
		if err := client.Close(); err != nil {
			t.Error("client retirement")
		}
	}()
	current, selector := tx.CurrentProfile(), lostSelector(t)
	tenant := rejectionField(t, "LSF_401_TENANT")
	response, err := client.LookupCommand(ctx, tx.LookupCommandRequest{Profile: &current, Command: &selector, AuthorizationPublication: &profile.PublicationRef{Tenant: tenant, Id: rejectionField(t, "LSF_401_PUBLICATION")}}, profile.CallOptions{})
	if err != nil {
		t.Fatalf("lookup: %v", err)
	}
	c := response.Value.Command
	if c == nil || c.Outcome != tx.CommandOutcomeCommitted || !c.MetadataDurable || !c.ApplicationStateCommitted || c.Commit == nil || len(c.Commit.EffectIds) != 1 {
		t.Fatal("original durable commit missing")
	}
	fingerprint, err := hex.DecodeString(rejectionField(t, "LSF_401_ORIGINAL_FINGERPRINT"))
	if err != nil {
		t.Fatal("invalid fingerprint")
	}
	if c.CommandId != rejectionField(t, "LSF_401_ORIGINAL_ID") || c.AttemptId != rejectionField(t, "LSF_401_ORIGINAL_ATTEMPT") || !bytes.Equal(c.FingerprintSha256, fingerprint) || c.Commit.ReceiptId != rejectionField(t, "LSF_401_ORIGINAL_RECEIPT") || c.Commit.EffectIds[0] != rejectionField(t, "LSF_401_ORIGINAL_EFFECT") {
		t.Fatal("recovered original differs")
	}
	fmt.Println("LOST_COMMIT_RECOVERED")
}
