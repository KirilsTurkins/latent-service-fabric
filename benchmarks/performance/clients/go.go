// Command measure uses a single bounded external client and a fresh installed counter.
package main

import (
	"bufio"
	"context"
	"fmt"
	"os"
	"reflect"
	"time"

	"latent.dev/sdk/go/profile"
	tx "latent.dev/sdk/go/transaction"
	"latent.dev/sdk/go/transport"
)

const tenant = "examples"

func request(function string, round int) profile.InvokeRequest {
	name, version, route, payload := "native-counter", "1.0.0", "native-counter", "[]"
	wall := uint64(10000)
	budget := profile.ResourceBudget{CpuFuel: 100000000, MemoryBytes: 67108864, StateReadBytes: 4194304, WallTimeLimitMillis: &wall}
	switch function {
	case "echo":
		name, version, route, payload = "echo", "0.1.0", "client-echo", "[\"hello\"]"
		budget.CpuFuel, budget.MemoryBytes, budget.StateReadBytes = 1000000, 4194304, 0
	case "update":
		payload, budget.StateWriteBytes = "[1,false]", 2097152
	}
	id := fmt.Sprintf("external-%s-%d", function, round)
	return profile.InvokeRequest{ActivationId: &id, Target: &profile.InvocationTarget{
		Tenant: tenant, Service: tenant + "/" + name, Contract: "examples:" + name + "/api@" + version, Function: function, Route: &route},
		Payload: []byte(payload), MediaType: "application/vnd.latent.wit-values.v1+json", Budget: &budget}
}

func run() (ok bool) {
	line, err := bufio.NewReaderSize(os.Stdin, 257).ReadSlice('\n')
	if err != nil || len(line) < 2 || len(os.Args) != 3 {
		return false
	}
	defer clear(line)
	ctx, cancel := context.WithTimeout(context.Background(), 60*time.Second)
	defer cancel()
	client, err := transport.New(ctx, transport.DefaultConfig("http://"+os.Args[1], string(line[:len(line)-1])))
	if err != nil {
		return false
	}
	defer func() {
		if client.Close() != nil {
			ok = false
		}
	}()
	ns := tx.NamespaceSelector{Tenant: tenant, Namespace: "transactional-aggregate", Incarnation: "1"}
	current := tx.CurrentProfile()
	options := profile.CallOptions{}
	echo := func(round int) bool {
		v, err := client.Invoke(ctx, request("echo", round), options)
		return err == nil && v.Value.Success != nil && string(v.Value.Success.Payload) == "[{\"ok\":\"hello\"}]"
	}
	for i := 1; i <= 8; i++ {
		start := time.Now()
		if !echo(i) {
			return false
		}
		invoked := time.Now()
		key := &tx.CommandSelector{Namespace: &ns, Operation: "update", ClientKey: fmt.Sprintf("external-%d", i)}
		mutation := request("update", i)
		write, err := client.InvokeCommand(ctx, tx.InvokeCommandRequest{
			Profile: &current, Command: key, InputFormat: "lsf-wit-values-v1", Invocation: &mutation}, options)
		if err != nil || write.Value.Replayed {
			return false
		}
		saved := write.Value.Command
		if saved == nil || saved.CommandId == "" || saved.Outcome != tx.CommandOutcomeCommitted || !saved.ApplicationStateCommitted || !saved.MetadataDurable || saved.Commit == nil {
			return false
		}
		written := time.Now()
		lookup, err := client.LookupCommand(ctx, tx.LookupCommandRequest{Profile: &current, Command: key, AuthorizationPublication: &profile.PublicationRef{Tenant: tenant, Id: os.Args[2]}}, options)
		if err != nil {
			return false
		}
		original := lookup.Value.Command
		expected := fmt.Sprintf("[{\"ok\":\"%d\"}]", i)
		if original == nil || original.CommandId != saved.CommandId || !reflect.DeepEqual(original.Commit, saved.Commit) || original.Success == nil || string(original.Success.Payload) != expected {
			return false
		}
		recovered := time.Now()
		query := request("query", i)
		fresh, err := client.Query(ctx, tx.QueryRequest{Profile: &current, Namespace: &ns, Invocation: &query}, options)
		if err != nil || fresh.Value.View == nil || len(fresh.Value.View.Version) == 0 {
			return false
		}
		result := fresh.Value.Invocation
		if result == nil || result.Success == nil || string(result.Success.Payload) != expected {
			return false
		}
		fmt.Println(invoked.Sub(start).Nanoseconds(), written.Sub(invoked).Nanoseconds(), recovered.Sub(written).Nanoseconds(), time.Since(recovered).Nanoseconds())
	}
	start := time.Now()
	done := make(chan bool, 2)
	go func() { done <- echo(9) }()
	go func() { done <- echo(10) }()
	first, second := <-done, <-done
	fmt.Println(time.Since(start).Nanoseconds())
	return first && second
}

func main() {
	if !run() {
		os.Exit(1)
	}
}
