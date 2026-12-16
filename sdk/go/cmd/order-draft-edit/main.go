// Command order-draft-edit stages a first edit or looks up its original result.
package main

import (
	"bufio"
	"context"
	"errors"
	"fmt"
	"os"
	"regexp"
	"time"

	"latent.dev/sdk/go/profile"
	tx "latent.dev/sdk/go/transaction"
	"latent.dev/sdk/go/transport"
)

const tenant = "examples"

type input struct {
	endpoint, incarnation, route, key, action, argument string
}

// lsf-example-begin: edit-order-draft
func (d input) submitOrLookup(ctx context.Context, client *transport.Client) (*tx.CommandInspection, error) {
	current, entity := tx.CurrentProfile(), "alice"
	command := &tx.CommandSelector{
		Namespace: &tx.NamespaceSelector{Tenant: tenant, Namespace: "order-drafts-alice", Incarnation: d.incarnation},
		Operation: "edit", Entity: &entity, ClientKey: d.key,
	}
	if d.action == "--lookup" {
		result, err := client.LookupCommand(ctx, tx.LookupCommandRequest{
			Profile: &current, Command: command, AuthorizationPublication: &profile.PublicationRef{Tenant: tenant, Id: d.argument},
		}, profile.CallOptions{})
		if err != nil {
			return nil, err
		}
		return result.Value.Command, nil
	}

	// The validated decimal units are inserted as a JSON number.
	payload := fmt.Sprintf(`[{"draft-id":"alice","expected-revision":"0","units":%s,"reject":%t}]`, d.argument, d.action == "--reject")
	absent, wall := true, uint64(10_000)
	request := tx.InvokeCommandRequest{
		Profile: &current, Command: command, InputFormat: "lsf-wit-values-v1",
		ExpectedVersions: []tx.ExpectedVersion{
			{Key: []byte("drafts/alice/draft"), Absent: &absent},
			{Key: []byte("drafts/alice/summary"), Absent: &absent},
		},
		Invocation: &profile.InvokeRequest{
			ActivationId: &d.key, Target: &profile.InvocationTarget{
				Tenant: tenant, Service: tenant + "/" + d.route, Contract: "examples:order-draft/api@1.0.0", Function: "edit", Route: &d.route,
			},
			Payload: []byte(payload), MediaType: "application/vnd.latent.wit-values.v1+json",
			Budget: &profile.ResourceBudget{CpuFuel: 1_000_000_000, MemoryBytes: 67_108_864, StateReadBytes: 4_194_304, StateWriteBytes: 2_097_152,
				EffectCount: 2, WallTimeLimitMillis: &wall},
		},
	}
	result, err := client.InvokeCommand(ctx, request, profile.CallOptions{})
	if err != nil {
		return nil, err
	}
	return result.Value.Command, nil
}

// lsf-example-end: edit-order-draft

func (d input) run() (output string, err error) {
	line, err := bufio.NewReaderSize(os.Stdin, 8193).ReadSlice('\n')
	if err != nil || len(line) < 2 {
		return "", errors.New("credential input")
	}
	defer clear(line)
	for _, b := range line[:len(line)-1] {
		if b < 33 || b > 126 {
			return "", errors.New("invalid credential")
		}
	}
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	client, err := transport.New(ctx, transport.DefaultConfig(d.endpoint, string(line[:len(line)-1])))
	if err != nil {
		return "", err
	}
	defer func() {
		if closeErr := client.Close(); closeErr != nil {
			err = closeErr
		}
	}()
	row, err := d.submitOrLookup(ctx, client)
	if err != nil {
		return "", err
	}
	if row != nil && row.MetadataDurable && row.CommandId != "" && row.AttemptId != "" {
		ids := " " + row.CommandId + " " + row.AttemptId
		switch row.Outcome {
		case tx.CommandOutcomeCommitted:
			if row.ApplicationStateCommitted && row.Commit != nil && len(row.Commit.EffectIds) == 2 {
				return "committed" + ids, nil
			}
		case tx.CommandOutcomeRejected:
			if !row.ApplicationStateCommitted && row.Commit == nil {
				return "rejected" + ids, nil
			}
		}
	}
	return "", errors.New("unresolved result")
}

func valid(args []string) bool {
	if len(args) != 6 || !regexp.MustCompile(`^http://127\.0\.0\.1:[1-9][0-9]{0,4}$`).MatchString(args[0]) ||
		!regexp.MustCompile(`^[a-z][a-z0-9-]{0,62}$`).MatchString(args[3]) {
		return false
	}
	if args[4] == "--lookup" {
		return args[5] != ""
	}
	return (args[4] == "--create" || args[4] == "--reject") && regexp.MustCompile(`^(0|[1-9][0-9]{0,3}|10000)$`).MatchString(args[5])
}

func main() {
	args := os.Args[1:]
	if !valid(args) {
		fmt.Fprintln(os.Stderr, "Usage: order-draft-edit ENDPOINT INCARNATION ROUTE CLIENT_KEY (--create UNITS | --reject UNITS | --lookup PUBLICATION)")
		os.Exit(2)
	}
	d := input{args[0], args[1], args[2], args[3], args[4], args[5]}
	result, err := d.run()
	if err != nil {
		fmt.Fprintln(os.Stderr, "No confirmed result. Keep the original key and input. Use --lookup before any further edit.")
		os.Exit(1)
	}
	fmt.Println(result)
}
