// Command order-draft-recovery reads original receipts after the order draft node restarts.
package main

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"reflect"
	"slices"
	"time"

	"latent.dev/sdk/go/profile"
	tx "latent.dev/sdk/go/transaction"
	"latent.dev/sdk/go/transport"
)

const tenant = "examples"

func credential(input *bufio.Reader) (string, error) {
	line, err := input.ReadSlice('\n')
	if err != nil || len(line) < 2 || len(line) > 8193 {
		return "", errors.New("invalid credential line")
	}
	for _, b := range line[:len(line)-1] {
		if b < 33 || b > 126 {
			return "", errors.New("invalid credential byte")
		}
	}
	return string(line[:len(line)-1]), nil
}

type draft struct {
	namespace     tx.NamespaceSelector
	publication   profile.PublicationRef
	entity, route string
}

func (d *draft) lookup(key string) tx.LookupCommandRequest {
	current := tx.CurrentProfile()
	return tx.LookupCommandRequest{Profile: &current, Command: &tx.CommandSelector{
		Namespace: &d.namespace, Operation: "edit", Entity: &d.entity, ClientKey: key,
	}, AuthorizationPublication: &d.publication}
}

func expiredBody(row *tx.CommandInspection) bool {
	window := row.Retention
	return window != nil && !window.PayloadAvailable && row.Success == nil && row.BusinessRejection == nil &&
		window.PayloadExpiresAtUnixMillis != nil && window.IdentityExpiresAtUnixMillis != nil &&
		*window.PayloadExpiresAtUnixMillis < *window.IdentityExpiresAtUnixMillis && slices.Contains(window.RequiredRecordIds, row.CommandId)
}

// lsf-example-begin: recover-order-draft
func (d *draft) recover(ctx context.Context, client, other *transport.Client, args []string) ([]byte, error) {
	lookup := d.lookup(args[3])
	options := profile.CallOptions{}
	found, err := client.LookupCommand(ctx, lookup, options)
	if err != nil {
		return nil, errors.New("commit lookup")
	}
	expired := len(args) == 9 && args[8] == "--verify-expired"
	original := found.Value.Command
	if original == nil || original.Outcome != tx.CommandOutcomeCommitted || !original.MetadataDurable || !original.ApplicationStateCommitted ||
		original.CommandId != args[5] || original.AttemptId != args[6] || original.Commit == nil || (expired && !expiredBody(original)) {
		return nil, errors.New("committed attempt")
	}
	receipt := original.Commit
	exact, err := client.LookupCommit(ctx, tx.LookupCommitRequest{
		Profile: lookup.Profile, Command: lookup.Command, ReceiptId: receipt.ReceiptId, AuthorizationPublication: &d.publication,
	}, options)
	if err != nil || exact.Value.Command == nil || !reflect.DeepEqual(exact.Value.Command.Commit, receipt) ||
		len(receipt.EffectIds) != 2 || receipt.EffectIds[0] == receipt.EffectIds[1] {
		return nil, errors.New("exact commit receipt")
	}
	for _, id := range receipt.EffectIds {
		status, err := client.GetEffect(ctx, tx.GetEffectRequest{
			Profile: lookup.Profile, Command: lookup.Command, EffectId: id, AuthorizationPublication: &d.publication,
		}, options)
		if err != nil {
			return nil, errors.New("effect lookup")
		}
		effect := status.Value.Effect
		if effect == nil || effect.EffectId != id || effect.CommandId != original.CommandId || effect.CommandAttemptId != original.AttemptId || (expired && effect.Disposition != tx.EffectDispositionPending) {
			return nil, errors.New("effect ownership")
		}
	}
	rejected, err := client.LookupCommand(ctx, d.lookup(args[4]), options)
	if err != nil {
		return nil, errors.New("rejection lookup")
	}
	r := rejected.Value.Command
	if r == nil || r.Outcome != tx.CommandOutcomeRejected || !r.MetadataDurable || r.ApplicationStateCommitted || r.Commit != nil ||
		(expired && !expiredBody(r)) || (!expired && r.BusinessRejection == nil) {
		return nil, errors.New("durable business rejection")
	}
	_, err = other.LookupCommand(ctx, lookup, options)
	var denied *tx.ClientFailure
	if !errors.As(err, &denied) || denied.Transport == nil || denied.Observed != nil || denied.Transport.GrpcStatus == nil || *denied.Transport.GrpcStatus != 7 {
		return nil, errors.New("expected another subject to be denied")
	}
	return receipt.CommittedVersion, nil
}

// lsf-example-end: recover-order-draft

// lsf-example-begin: query-order-draft
func (d *draft) query(ctx context.Context, client *transport.Client, minimum []byte, restored bool) error {
	current := tx.CurrentProfile()
	id := fmt.Sprintf("go-order-draft-%d", time.Now().UnixNano())
	wall := uint64(10_000)
	request := tx.QueryRequest{
		Profile: &current, Namespace: &d.namespace, Entity: &d.entity, MinimumViewVersion: &minimum,
		Invocation: &profile.InvokeRequest{
			ActivationId: &id, Target: &profile.InvocationTarget{
				Tenant: tenant, Service: tenant + "/" + d.route, Contract: "examples:order-draft/api@1.0.0", Function: "query", Route: &d.route,
			},
			Payload: []byte(`["alice"]`), MediaType: "application/vnd.latent.wit-values.v1+json",
			Budget: &profile.ResourceBudget{CpuFuel: 1_000_000_000, MemoryBytes: 67_108_864, StateReadBytes: 1_048_576, WallTimeLimitMillis: &wall},
		},
	}
	result, err := client.Query(ctx, request, profile.CallOptions{})
	if restored {
		var conflict *tx.ClientFailure
		if !errors.As(err, &conflict) || conflict.Transport == nil || conflict.Observed != nil ||
			conflict.Transport.GrpcStatus == nil || *conflict.Transport.GrpcStatus != 10 {
			return errors.New("expected pre-restore minimum conflict")
		}
		fresh := id + "-fresh"
		request.Invocation.ActivationId = &fresh
		request.MinimumViewVersion = nil
		result, err = client.Query(ctx, request, profile.CallOptions{})
	}
	if err != nil {
		return errors.New("query")
	}
	response := result.Value
	if response.Source == nil || response.Source.PublicationId != d.publication.Id || response.View == nil ||
		response.View.Namespace == nil || *response.View.Namespace != d.namespace || len(response.View.Version) == 0 ||
		restored && bytes.Equal(response.View.Version, minimum) ||
		response.Invocation == nil || response.Invocation.Success == nil {
		return errors.New("query scope")
	}
	success := response.Invocation.Success
	var frame []struct {
		OK struct {
			ID      string `json:"draft-id"`
			Version []byte `json:"namespace-view"`
		} `json:"ok"`
	}
	if success.CommittedStateVersion != nil || len(success.EffectIds) != 0 || json.Unmarshal(success.Payload, &frame) != nil ||
		len(frame) != 1 || frame[0].OK.ID != d.entity || !bytes.Equal(frame[0].OK.Version, response.View.Version) {
		return errors.New("fresh read-only view")
	}
	return nil
}

// lsf-example-end: query-order-draft

func run(args []string) (err error) {
	input := bufio.NewReaderSize(os.Stdin, 8193)
	alice, err := credential(input)
	if err != nil {
		return err
	}
	bob, err := credential(input)
	if err != nil {
		return err
	}
	ctx, cancel := context.WithTimeout(context.Background(), 45*time.Second)
	defer cancel()
	client, err := transport.New(ctx, transport.DefaultConfig(args[0], alice))
	if err != nil {
		return errors.New("client initialization")
	}
	defer func() {
		if client.Close() != nil {
			err = errors.New("client shutdown")
		}
	}()
	other, err := transport.New(ctx, transport.DefaultConfig(args[0], bob))
	if err != nil {
		return errors.New("second client initialization")
	}
	defer func() {
		if other.Close() != nil {
			err = errors.New("second client shutdown")
		}
	}()
	d := draft{namespace: tx.NamespaceSelector{Tenant: tenant, Namespace: "order-drafts-alice", Incarnation: args[1]},
		publication: profile.PublicationRef{Tenant: tenant, Id: args[2]}, entity: "alice", route: args[7]}
	minimum, err := d.recover(ctx, client, other, args)
	if err != nil {
		return err
	}
	return d.query(ctx, client, minimum, len(args) == 9 && args[8] == "--verify-restored")
}

func main() {
	if len(os.Args) != 9 && !(len(os.Args) == 10 && (os.Args[9] == "--verify-restored" || os.Args[9] == "--verify-expired")) {
		fmt.Fprintln(os.Stderr, "Usage: order-draft-recovery ENDPOINT INCARNATION PUBLICATION COMMITTED_KEY REJECTED_KEY COMMAND ATTEMPT ROUTE [--verify-restored | --verify-expired]")
		os.Exit(2)
	}
	if err := run(os.Args[1:]); err != nil {
		fmt.Fprintln(os.Stderr, "Order Draft recovery failed at", err)
		os.Exit(1)
	}
	fmt.Println("Recovered commit, effects and rejection, verified subject isolation and queried the draft.")
}
