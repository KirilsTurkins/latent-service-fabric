package dev.latent.guest.socket;

import dev.latent.generated.Bindings.LatentClockMonotonic;
import dev.latent.generated.Bindings.LatentNetworkNamedIpv4Addresses;
import dev.latent.generated.Bindings.LatentNetworkNamedIpv4AddressesResolvedIpv4;
import dev.latent.generated.Bindings.LatentNetworkNonblockingStreams;
import dev.latent.generated.Bindings.LatentNetworkNonblockingStreamsConnectAttempt;
import dev.latent.generated.Bindings.LatentNetworkNonblockingStreamsWatch;
import dev.latent.generated.Bindings.LatentNetworkNonblockingStreamsWatchTarget;
import dev.latent.generated.Bindings.LatentNetworkStreamsConnection;
import dev.latent.generated.Bindings.LatentNetworkStreamsErrorCode;
import dev.latent.generated.Bindings.LatentNetworkStreamsStreamError;
import dev.latent.guest.Option;
import dev.latent.guest.Result;
import dev.latent.guest.Unsigned64;
import java.util.List;

/** Only the host can match this address reference to its original hostname grant. */
public final class HostnameLookup implements TcpStream.Peer {
    private static final long WRITABLE = 2L;
    private static final long CONNECT_COMPLETE = 1L << 5;
    private final LatentNetworkNamedIpv4AddressesResolvedIpv4 resolved;

    private HostnameLookup(LatentNetworkNamedIpv4AddressesResolvedIpv4 resolved) { this.resolved = resolved; }

    public static TcpStream.Peer resolve(String host, int port) {
        if (port == 0) return null;
        var answer = LatentNetworkNamedIpv4Addresses.resolve(host, port);
        return answer.isError() ? null : new HostnameLookup(answer.value());
    }

    @Override public int address() { return resolved.address().intValue(); }

    @Override public Result<LatentNetworkStreamsConnection, LatentNetworkStreamsStreamError> open(int port, int timeout) {
        if (timeout == 0) return LatentNetworkNamedIpv4Addresses.connect(resolved, port);
        long started = LatentClockMonotonic.nowNanos().bits();
        long budget = timeout * 1_000_000L;
        var begin = LatentNetworkNamedIpv4Addresses.beginConnect(resolved, port);
        if (begin.isError()) return Result.err(begin.error());
        try (var attempt = begin.value()) {
            var watches = List.of(new LatentNetworkNonblockingStreamsWatch(
                LatentNetworkNonblockingStreamsWatchTarget.connecting(attempt), Unsigned64.of(WRITABLE)));
            while (true) {
                long remaining = budget - (LatentClockMonotonic.nowNanos().bits() - started);
                if (remaining <= 0) return cancel(attempt, timeoutError());
                var event = LatentNetworkNonblockingStreams.observe(watches, Option.some((remaining + 999_999L) / 1_000_000L));
                if (event.isError()) return cancel(attempt, event.error());
                if (event.value().tag() == 1) return cancel(attempt, timeoutError());
                if ((event.value().readyValue().get(0).bits() & CONNECT_COMPLETE) != 0)
                    return LatentNetworkNonblockingStreams.finishConnect(attempt);
            }
        }
    }

    private static LatentNetworkStreamsStreamError timeoutError() {
        return new LatentNetworkStreamsStreamError(LatentNetworkStreamsErrorCode.Timeout, 0L, true);
    }

    private static Result<LatentNetworkStreamsConnection, LatentNetworkStreamsStreamError> cancel(
            LatentNetworkNonblockingStreamsConnectAttempt attempt, LatentNetworkStreamsStreamError reason) {
        var cancelled = LatentNetworkNonblockingStreams.cancelConnect(attempt);
        return Result.err(cancelled.isError() ? cancelled.error() : reason);
    }
}
