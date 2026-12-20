// Command lsf-client-query performs one authenticated, read-only view query.
// Diagnostics are fixed categories. Never print a server-supplied error or a credential.
package main

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"regexp"
	"time"

	"latent.dev/sdk/go/profile"
	tx "latent.dev/sdk/go/transaction"
	"latent.dev/sdk/go/transport"
)

func category(err error) string {
	var failure *tx.ClientFailure
	if errors.As(err, &failure) && failure.Transport != nil && failure.Transport.GrpcStatus != nil {
		switch *failure.Transport.GrpcStatus {
		case 7, 16:
			return "authentication-or-scope"
		case 5:
			return "target-unavailable"
		case 3, 9, 12:
			return "incompatible-contract"
		case 4, 14:
			if failure.Transport.PlatformError != nil {
				return "target-unavailable"
			}
			return "transport"
		default:
			return "application"
		}
	}
	return "transport"
}

func query(ctx context.Context, args []string, input io.Reader) string {
	if len(args) != 4 || !regexp.MustCompile("^http://127[.]0[.]0[.]1:[1-9][0-9]{0,4}$").MatchString(args[0]) {
		return "unsupported-endpoint"
	}
	line, err := bufio.NewReaderSize(input, 8193).ReadSlice('\n')
	if err != nil || len(line) < 2 || len(line) > 8193 {
		return "credential"
	}
	defer clear(line)
	for _, b := range line[:len(line)-1] {
		if b < 33 || b > 126 {
			return "credential"
		}
	}
	client, err := transport.New(ctx, transport.DefaultConfig(args[0], string(line[:len(line)-1])))
	if err != nil {
		return category(err)
	}
	defer client.Close()
	const tenant = "examples"
	route, entity := args[3], "alice"
	namespace := tx.NamespaceSelector{Tenant: tenant, Namespace: "order-drafts-alice", Incarnation: args[1]}
	current := tx.CurrentProfile()
	activation := fmt.Sprintf("lsf-client-check-%d", time.Now().UnixNano())
	wall := uint64(10000)
	request := tx.QueryRequest{Profile: &current, Namespace: &namespace, Entity: &entity, Invocation: &profile.InvokeRequest{
		ActivationId: &activation, Target: &profile.InvocationTarget{
			Tenant: tenant, Service: tenant + "/" + route, Contract: "examples:order-draft/api@1.0.0", Function: "query", Route: &route},
		Payload: []byte("[\"alice\"]"), MediaType: "application/vnd.latent.wit-values.v1+json",
		Budget: &profile.ResourceBudget{CpuFuel: 1_000_000_000, MemoryBytes: 67108864, StateReadBytes: 1048576, WallTimeLimitMillis: &wall},
	}}
	reply, err := client.Query(ctx, request, profile.CallOptions{})
	if err != nil {
		return category(err)
	}
	result := reply.Value
	if result.Source == nil || result.Source.PublicationId != args[2] || result.View == nil || result.View.Namespace == nil ||
		*result.View.Namespace != namespace || len(result.View.Version) == 0 {
		return "incompatible-contract"
	}
	if result.Invocation == nil || result.Invocation.Success == nil {
		return "application"
	}
	success := result.Invocation.Success
	var rows []map[string]json.RawMessage
	if success.CommittedStateVersion != nil || len(success.EffectIds) != 0 || json.Unmarshal(success.Payload, &rows) != nil || len(rows) != 1 {
		return "incompatible-contract"
	}
	if rows[0]["err"] != nil {
		return "application"
	}
	var record map[string]json.RawMessage
	var version []byte
	var id string
	if json.Unmarshal(rows[0]["ok"], &record) != nil || json.Unmarshal(record["draft-id"], &id) != nil || id != entity ||
		json.Unmarshal(record["namespace-view"], &version) != nil || !bytes.Equal(version, result.View.Version) {
		return "incompatible-contract"
	}
	return "success"
}

func main() {
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	result := query(ctx, os.Args[1:], os.Stdin)
	cancel()
	fmt.Println(result)
	if result != "success" {
		os.Exit(1)
	}
}
