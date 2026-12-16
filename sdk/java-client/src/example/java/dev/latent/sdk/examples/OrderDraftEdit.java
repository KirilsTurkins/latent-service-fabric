package dev.latent.sdk.examples;

import dev.latent.sdk.Management;
import dev.latent.sdk.Transactions;
import dev.latent.sdk.transport.ClientConfig;
import dev.latent.sdk.transport.RpcClient;

import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.TimeUnit;

/** Submit the first edit under explicit absence checks, or look up the original. */
public final class OrderDraftEdit {
    private static final String TENANT = "examples";
    private static final Management.CallOptions OPTIONS = new Management.CallOptions(Optional.of(15_000L));

    private OrderDraftEdit() { }

    private static String credential() throws IOException {
        var buffer = new byte[8192];
        try {
            int length = 0;
            while (true) {
                int next = System.in.read();
                if (next == '\n' && length > 0) return new String(buffer, 0, length, StandardCharsets.US_ASCII);
                if (next < 33 || next > 126 || length == buffer.length) throw new IOException("invalid credential");
                buffer[length++] = (byte) next;
            }
        } finally {
            Arrays.fill(buffer, (byte) 0);
        }
    }

    // lsf-example-begin: edit-order-draft
    private static Transactions.ExpectedVersion absent(String name) {
        var bytes = ("drafts/alice/" + name).getBytes(StandardCharsets.UTF_8);
        return new Transactions.ExpectedVersion(ByteBuffer.wrap(bytes), Optional.of(true), Optional.empty());
    }

    private static Transactions.CommandInspection submitOrLookup(RpcClient client, String[] args) throws Exception {
        var profile = Optional.of(Transactions.currentProfile());
        var namespace = new Transactions.NamespaceSelector(TENANT, "order-drafts-alice", args[1]);
        var route = args[2];
        var key = args[3];
        var command = Optional.of(new Transactions.CommandSelector(Optional.of(namespace), "edit",
                Optional.of("alice"), key, Optional.empty()));
        if (args[4].equals("--lookup")) {
            var publication = Optional.of(new Management.PublicationRef(args[5], TENANT));
            var request = new Transactions.LookupCommandRequest(profile, command, Optional.empty(), publication);
            return client.lookupCommand(request, OPTIONS).get(16, TimeUnit.SECONDS).value().command().orElseThrow();
        }

        var target = new Management.InvocationTarget(TENANT, TENANT + "/" + route,
                "examples:order-draft/api@1.0.0", "edit", Optional.of(route));
        var input = "[{\"draft-id\":\"alice\",\"expected-revision\":\"0\",\"units\":" + Integer.parseInt(args[5])
                + ",\"reject\":" + args[4].equals("--reject") + "}]";
        var budget = new Management.ResourceBudget(1_000_000_000, 67_108_864,
                0, 0, 4_194_304, 2_097_152, 0, 0, 0, 2, Optional.of(10_000L));
        var invocation = new Management.InvokeRequest(Optional.of(key), Optional.empty(), Optional.empty(),
                Optional.of(target), ByteBuffer.wrap(input.getBytes(StandardCharsets.UTF_8)),
                "application/vnd.latent.wit-values.v1+json", Optional.empty(), 0, Optional.empty(), Optional.of(budget), Map.of());
        var request = new Transactions.InvokeCommandRequest(profile, Optional.of(invocation), command,
                "lsf-wit-values-v1", List.of(absent("draft"), absent("summary")), Optional.empty());
        return client.invokeCommand(request, OPTIONS).get(16, TimeUnit.SECONDS).value().command().orElseThrow();
    }
    // lsf-example-end: edit-order-draft

    private static String confirmed(Transactions.CommandInspection row) {
        if (row.metadataDurable() && !row.commandId().isEmpty() && !row.attemptId().isEmpty()) {
            String ids = " " + row.commandId() + " " + row.attemptId();
            if (row.outcome().equals(Transactions.CommandOutcome.COMMITTED) && row.applicationStateCommitted()
                    && row.commit().orElseThrow().effectIds().size() == 2) return "committed" + ids;
            if (row.outcome().equals(Transactions.CommandOutcome.REJECTED) && !row.applicationStateCommitted()
                    && row.commit().isEmpty()) return "rejected" + ids;
        }
        throw new IllegalStateException("unresolved");
    }

    public static void main(String[] args) {
        if (args.length != 6 || !args[0].matches("http://127\\.0\\.0\\.1:[1-9][0-9]{0,4}") ||
                !args[3].matches("[a-z][a-z0-9-]{0,62}") ||
                (args[4].equals("--lookup") ? args[5].isEmpty() :
                    !args[4].matches("--create|--reject") || !args[5].matches("0|[1-9][0-9]{0,3}|10000"))) {
            System.err.println("Usage: OrderDraftEdit ENDPOINT INCARNATION ROUTE CLIENT_KEY (--create UNITS | --reject UNITS | --lookup PUBLICATION)");
            System.exit(2);
        }
        try {
            String result;
            try (var client = new RpcClient(ClientConfig.loopback(args[0], TENANT, credential()))) {
                result = confirmed(submitOrLookup(client, args));
            }
            System.out.println(result);
        } catch (Exception failure) {
            System.err.println("No confirmed result. Keep the original key and input. Use --lookup before any further edit.");
            System.exit(1);
        }
    }
}
