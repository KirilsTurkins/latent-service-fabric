package export_examples_go_standard_network_api

import (
	"context"
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"errors"
	"sync/atomic"
	"time"

	"github.com/cenkalti/backoff/v4"
	smtp "github.com/emersion/go-smtp"
	"github.com/reactivex/rxgo/v2"
	secrets "wit_component/lsf/secrets"
)

// This independent, effect-free stage exercises RxGo's transitive backoff
// timer before the SMTP client is constructed. It never retries a network call.
func workerTimerStage() bool {
	var attempts atomic.Uint32
	retry := errors.New("local retry fixture")
	source := rxgo.Defer([]rxgo.Producer{func(ctx context.Context, next chan<- rxgo.Item) {
		if attempts.Add(1) == 1 {
			rxgo.Error(retry).SendContext(ctx, next)
			return
		}
		rxgo.Of(uint32(42)).SendContext(ctx, next)
	}})
	policy := backoff.WithMaxRetries(backoff.NewConstantBackOff(5*time.Millisecond), 1)
	values, failures := 0, 0
	for item := range source.BackOffRetry(policy).Observe() {
		if item.Error() {
			failures++
		} else if item.V == uint32(42) {
			values++
		} else {
			return false
		}
	}
	return attempts.Load() == 2 && values == 1 && failures == 0
}

// The protected value is visible to this guest. Close erases the borrowed
// PEM allocation. The parsed key belongs to Go until this invocation exits.
func identity(reference string) (tls.Certificate, string) {
	result := secrets.Read(reference)
	if result.IsErr() {
		if result.Err().Tag() == secrets.SecretError_PermissionDenied {
			return tls.Certificate{}, "identity-denied"
		}
		return tls.Certificate{}, "identity-unavailable"
	}
	secret := result.Ok()
	defer secret.Close()
	var pair tls.Certificate
	var err error
	secret.WithBytes(func(pem []byte) {
		pair, err = tls.X509KeyPair(pem, pem)
	})
	if err != nil {
		return tls.Certificate{}, "identity-invalid"
	}
	return pair, ""
}

func Run(which uint32, input string) string {
	var config struct {
		Address    string
		RootPEM    string
		ServerName string
		Identity   string
	}
	if which > 1 || json.Unmarshal([]byte(input), &config) != nil || config.Address == "" ||
		config.ServerName == "" || config.Identity == "" {
		return "invalid-input"
	}
	if !workerTimerStage() {
		return "worker-failed"
	}
	pair, failure := identity(config.Identity)
	if failure != "" {
		return failure
	}
	roots := x509.NewCertPool()
	if !roots.AppendCertsFromPEM([]byte(config.RootPEM)) {
		return "invalid-trust"
	}
	version := uint16(tls.VersionTLS13)
	if which == 1 {
		version = tls.VersionTLS12
	}
	client, err := smtp.DialStartTLS(config.Address, &tls.Config{
		RootCAs: roots, ServerName: config.ServerName,
		Certificates: []tls.Certificate{pair},
		CurvePreferences: []tls.CurveID{tls.X25519},
		MinVersion: version, MaxVersion: version,
	})
	if client != nil {
		defer client.Close()
	}
	if err != nil || client == nil || client.Noop() != nil {
		return "session-refused"
	}
	state, ok := client.TLSConnectionState()
	if !ok || !state.HandshakeComplete || state.DidResume || len(state.VerifiedChains) == 0 ||
		state.Version != version || client.Quit() != nil {
		return "unverified-session"
	}
	return "authenticated"
}
