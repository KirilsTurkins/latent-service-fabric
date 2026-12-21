import dev.latent.sdk.Management;
import dev.latent.sdk.Transactions;
import dev.latent.sdk.transport.ClientConfig;
import dev.latent.sdk.transport.RpcClient;

import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.TimeUnit;

public final class Measure {
    private static final String TENANT = "examples";
    private static final Management.CallOptions OPTIONS = new Management.CallOptions(Optional.of(15_000L));

    private static void require(boolean value) {
        if (!value) throw new IllegalStateException("unexpected client result");
    }

    private static ByteBuffer bytes(String value) {
        return ByteBuffer.wrap(value.getBytes(StandardCharsets.UTF_8));
    }

    private static Management.InvokeRequest request(String fn, int i) {
        boolean echo = fn.equals("echo"), write = fn.equals("update");
        var name = echo ? "echo" : "native-counter";
        var route = echo ? "client-echo" : name;
        var contract = TENANT + ":" + name + "/api@" + (echo ? "0.1.0" : "1.0.0");
        var target = new Management.InvocationTarget(TENANT, TENANT + "/" + name, contract, fn, Optional.of(route));
        var input = echo ? "[\"hello\"]" : write ? "[1,false]" : "[]";
        var budget = new Management.ResourceBudget(echo ? 1_000_000 : 100_000_000, echo ? 4_194_304 : 67_108_864,
                0, 0, echo ? 0 : 4_194_304, write ? 2_097_152 : 0, 0, 0, 0, 0, Optional.of(10_000L));
        return new Management.InvokeRequest(Optional.of("external-" + fn + "-" + i), Optional.empty(),
                Optional.empty(), Optional.of(target), bytes(input), "application/vnd.latent.wit-values.v1+json",
                Optional.empty(), 0, Optional.empty(), Optional.of(budget), Map.of());
    }

    private static void checkEcho(Management.InvokeResponse echo) {
        require(echo.success().orElseThrow().payload().equals(bytes("[{\"ok\":\"hello\"}]")));
    }

    private static void run(RpcClient client, String id) throws Exception {
        var profile = Optional.of(Transactions.currentProfile());
        var namespace = Optional.of(new Transactions.NamespaceSelector(TENANT, "transactional-aggregate", "1"));
        var publication = Optional.of(new Management.PublicationRef(id, TENANT));
        for (int i = 1; i <= 8; ++i) {
            var start = System.nanoTime();
            checkEcho(client.invoke(request("echo", i), OPTIONS).get(16, TimeUnit.SECONDS).value());
            var invoked = System.nanoTime();
            var command = Optional.of(new Transactions.CommandSelector(namespace, "update",
                    Optional.empty(), "external-" + i, Optional.empty()));
            var mutation = new Transactions.InvokeCommandRequest(profile, Optional.of(request("update", i)), command,
                    "lsf-wit-values-v1", List.of(), Optional.empty());
            var write = client.invokeCommand(mutation, OPTIONS).get(16, TimeUnit.SECONDS).value();
            var row = write.command().orElseThrow();
            require(!write.replayed() && row.metadataDurable() && row.applicationStateCommitted()
                    && row.outcome().equals(Transactions.CommandOutcome.COMMITTED) && row.commit().isPresent()
                    && !row.commandId().isEmpty());
            var written = System.nanoTime();
            var lookup = new Transactions.LookupCommandRequest(profile, command, Optional.empty(), publication);
            var original = client.lookupCommand(lookup, OPTIONS).get(16, TimeUnit.SECONDS).value().command().orElseThrow();
            var expected = bytes("[{\"ok\":\"" + i + "\"}]");
            require(original.commandId().equals(row.commandId()) && original.commit().equals(row.commit())
                    && original.success().orElseThrow().payload().equals(expected));
            var recovered = System.nanoTime();
            var query = new Transactions.QueryRequest(profile, Optional.of(request("query", i)), namespace,
                    Optional.empty(), Optional.empty());
            var fresh = client.query(query, OPTIONS).get(16, TimeUnit.SECONDS).value();
            require(fresh.view().orElseThrow().version().hasRemaining()
                    && fresh.invocation().orElseThrow().success().orElseThrow().payload().equals(expected));
            System.out.printf("%d %d %d %d%n", invoked - start, written - invoked, recovered - written,
                    System.nanoTime() - recovered);
        }
        var start = System.nanoTime();
        var a = client.invoke(request("echo", 9), OPTIONS);
        var b = client.invoke(request("echo", 10), OPTIONS);
        checkEcho(a.get(16, TimeUnit.SECONDS).value());
        checkEcho(b.get(16, TimeUnit.SECONDS).value());
        System.out.println(System.nanoTime() - start);
    }

    public static void main(String[] args) throws Exception {
        var line = System.in.readNBytes(258);
        try {
            require(line.length > 1 && line.length <= 257 && line[line.length - 1] == '\n');
            var credential = new String(line, 0, line.length - 1, StandardCharsets.US_ASCII);
            try (var client = new RpcClient(ClientConfig.loopback("http://" + args[0], TENANT, credential))) {
                run(client, args[1]);
            }
        } finally {
            Arrays.fill(line, (byte) 0);
        }
    }
}
