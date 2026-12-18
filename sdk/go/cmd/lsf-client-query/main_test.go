package main

import (
	"errors"
	"testing"

	"latent.dev/sdk/go/profile"
	tx "latent.dev/sdk/go/transaction"
)

func TestQueryFailureCategories(t *testing.T) {
	for _, test := range []struct {
		status int32
		server bool
		want   string
	}{
		{14, false, "transport"},
		{14, true, "target-unavailable"},
		{5, true, "target-unavailable"},
		{7, true, "authentication-or-scope"},
		{16, false, "authentication-or-scope"},
		{9, true, "incompatible-contract"},
		{12, false, "incompatible-contract"},
		{13, true, "application"},
	} {
		failure := &profile.ClientFailure{GrpcStatus: &test.status}
		if test.server {
			failure.PlatformError = &profile.PlatformError{}
		}
		if got := category(&tx.ClientFailure{Transport: failure}); got != test.want {
			t.Fatalf("status %d server=%v got %s, expected %s", test.status, test.server, got, test.want)
		}
	}
	if got := category(errors.New("socket refused")); got != "transport" {
		t.Fatal(got)
	}
}
