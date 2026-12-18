package export_examples_go_standard_network_api

import (
	"context"
	"errors"
	"io"
	"net"
	"os"
	"time"
)

func dialErrorAt(err error, address string) bool {
	var operation *net.OpError
	if !errors.As(err, &operation) || operation.Op != "dial" || operation.Net != "tcp" || operation.Source != nil {
		return false
	}
	if address == "" {
		return operation.Addr == nil
	}
	remote, ok := operation.Addr.(*net.TCPAddr)
	return ok && remote != nil && remote.Network() == "tcp" && remote.String() == address
}

// These inputs are local address syntax, even with an already cancelled
// context and a Resolver that would reject an actual DNS operation.
func numericResolverResults(resolver *net.Resolver) string {
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	const spelling = "2001:0DB8:0000::1"
	hosts, err := resolver.LookupHost(ctx, spelling)
	if err != nil || len(hosts) != 1 || hosts[0] != spelling {
		return "literal-original-host-spelling"
	}
	const scoped = "fe80::1%guest0"
	zoned, err := resolver.LookupIPAddr(ctx, scoped)
	if err != nil || len(zoned) != 1 || zoned[0].Zone != "guest0" || zoned[0].IP.String() != "fe80::1" {
		return "literal-scoped-ip"
	}
	const v4 = "192.0.2.7"
	ips, err := resolver.LookupIP(ctx, "ip4", v4)
	if err != nil || len(ips) != 1 || len(ips[0]) != net.IPv6len || ips[0].String() != v4 {
		return "literal-ip4-representation"
	}
	parsed, err := resolver.LookupNetIP(ctx, "ip", v4)
	if err != nil || len(parsed) != 1 || !parsed[0].Is4In6() || parsed[0].Unmap().String() != v4 {
		return "literal-netip-representation"
	}
	var family *net.AddrError
	if ips, err = resolver.LookupIP(ctx, "ip6", v4); ips != nil || !errors.As(err, &family) || family.Addr != v4 {
		return "literal-family-error"
	}
	var networkError net.UnknownNetworkError
	if ips, err = resolver.LookupIP(ctx, "unix", v4); ips != nil || !errors.As(err, &networkError) || string(networkError) != "unix" {
		return "literal-network-error"
	}
	var missing *net.DNSError
	if hosts, err = resolver.LookupHost(ctx, ""); hosts != nil || !errors.As(err, &missing) || !missing.IsNotFound {
		return "literal-empty-host-error"
	}
	tcp, err := net.ResolveTCPAddr("tcp6", "[fe80::1%guest0]:2525")
	if err != nil || tcp.Zone != "guest0" || tcp.IP.String() != "fe80::1" || tcp.Port != 2525 {
		return "literal-tcp-address"
	}
	return ""
}

func standaloneResolverResults(ctx context.Context) string {
	resolver := &net.Resolver{PreferGo: true, Dial: func(context.Context, string, string) (net.Conn, error) {
		panic("standalone lookup contacted a resolver")
	}}
	if result := numericResolverResults(resolver); result != "" {
		return result
	}
	const name = "no-authority.invalid"
	addrs, addrErr := resolver.LookupIPAddr(ctx, name)
	ips, ipErr := resolver.LookupIP(ctx, "ip", name)
	netIPs, netErr := resolver.LookupNetIP(ctx, "ip4", name)
	tcp, tcpErr := net.ResolveTCPAddr("tcp", name+":2525")
	service, serviceErr := net.ResolveTCPAddr("tcp", "127.0.0.1:smtp")
	if addrs == nil && errors.Is(addrErr, errors.ErrUnsupported) &&
		ips == nil && errors.Is(ipErr, errors.ErrUnsupported) &&
		netIPs == nil && errors.Is(netErr, errors.ErrUnsupported) &&
		tcp == nil && errors.Is(tcpErr, errors.ErrUnsupported) &&
		service == nil && errors.Is(serviceErr, errors.ErrUnsupported) {
		return ""
	}
	return "standalone-name-refusal"
}

// Ordinary public constructors and Conn calls; no injected Conn, resolver,
// transport or application executor. Compilation alone does not run these cases.
func Run(which uint32, address string) string {
	ctx := context.Background()
	switch which {
	case 0:
		connection, err := net.Dial("udp", address)
		if connection == nil && errors.Is(err, errors.ErrUnsupported) {
			return "unsupported-network"
		}
	case 1:
		if result := standaloneResolverResults(ctx); result != "" {
			return result
		}
		values, err := net.LookupHost("no-authority.invalid")
		if values == nil && errors.Is(err, errors.ErrUnsupported) {
			return "unsupported-standalone-dns"
		}
	case 2:
		cancelled, cancel := context.WithCancel(ctx)
		cancel()
		connection, err := (&net.Dialer{}).DialContext(cancelled, "tcp", address)
		if connection != nil || !errors.Is(err, context.Canceled) || !dialErrorAt(err, address) {
			return "cancelled-dial-address-error"
		}
		// Syntax is checked before cancellation. A hostname cancelled before
		// provider resolution cannot acquire a synthetic peer address.
		_, invalid := (&net.Dialer{}).DialContext(cancelled, "tcp", "127.0.0.1:bad:1")
		_, named := (&net.Dialer{}).DialContext(cancelled, "tcp", "no-authority.invalid:25")
		if invalid == nil || errors.Is(invalid, context.Canceled) || !dialErrorAt(invalid, "") ||
			!errors.Is(named, context.Canceled) || !dialErrorAt(named, "") {
			return "unresolved-dial-address-error"
		}
		// The harness provides a live alternate loopback listener without a grant.
		connection, denied := net.Dial("tcp", address)
		if connection == nil && errors.Is(denied, os.ErrPermission) && dialErrorAt(denied, address) {
			return "cancelled-before-connect"
		}
	case 3:
		connection, err := (&net.Dialer{Deadline: time.Now().Add(-time.Second)}).DialContext(ctx, "tcp", address)
		if timeout, ok := err.(net.Error); connection == nil && ok && timeout.Timeout() &&
			errors.Is(err, context.DeadlineExceeded) && dialErrorAt(err, address) {
			return "expired-before-connect"
		}
	case 4:
		connection, err := net.DialTimeout("tcp", address, time.Second)
		if err != nil {
			if errors.Is(err, errors.ErrUnsupported) {
				return "provider-unavailable"
			}
			return "connect-error"
		}
		defer connection.Close()
		if remote, ok := connection.RemoteAddr().(*net.TCPAddr); !ok || remote == nil || remote.String() != address {
			return "connected-peer-address-error"
		}
		if connection.SetDeadline(time.Now().Add(time.Second)) != nil {
			return "deadline-error"
		}
		if n, err := connection.Write([]byte("ping")); n != 4 || err != nil {
			return "write-error"
		}
		var reply [4]byte
		if n, err := io.ReadFull(connection, reply[:]); n != 4 || err != nil {
			return "read-error"
		}
		if string(reply[:]) != "pong" {
			return "payload-error"
		}
		return "ordinary-tcp-exchange"
	case 5, 6, 7, 8:
		original := net.DefaultResolver
		preferGo, strictErrors, dial := original.PreferGo, original.StrictErrors, original.Dial
		defer func() {
			net.DefaultResolver = original
			original.PreferGo, original.StrictErrors, original.Dial = preferGo, strictErrors, dial
		}()
		switch which {
		case 5:
			net.DefaultResolver = &net.Resolver{}
		case 6:
			net.DefaultResolver.PreferGo = true
		case 7:
			net.DefaultResolver.StrictErrors = true
		case 8:
			net.DefaultResolver.Dial = func(context.Context, string, string) (net.Conn, error) {
				panic("custom default resolver must never run")
			}
		}
		connection, err := net.Dial("tcp", address)
		if connection == nil && errors.Is(err, errors.ErrUnsupported) {
			return "unsupported-custom-default-resolver"
		}
	case 9:
		connection, err := net.DialTimeout("tcp", address, time.Second)
		if err != nil {
			return "connect-error"
		}
		defer connection.Close()
		if n, err := connection.Write([]byte("ping")); n != 4 || err != nil {
			return "write-error"
		}
		writer, ok := connection.(interface{ CloseWrite() error })
		if !ok || writer.CloseWrite() != nil {
			return "half-close-error"
		}
		reply, err := io.ReadAll(connection)
		if err != nil || string(reply) != "pong" {
			return "eof-error"
		}
		return "ordinary-half-close-eof"
	}
	return "unexpected-result"
}
