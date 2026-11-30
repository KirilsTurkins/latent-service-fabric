"""Controlled authored variants for the shared transaction guest qualification.

These are ordinary editable projects produced by the maintained six creators.
They neither change the captured SDK nor install a profile or capability grant.
The supported HTTP import remains preparable. Only an exact typed send denial
returns the existing declared rejection; any other result traps. Compiler capture
is a prerequisite for the real native-owner test, not execution evidence.
The Rust result-boundary variant stages real state and an intent before returning
a finite tuple of strings. Its different result type is an isolated qualification
contract, not a compatible replacement for the aggregate publication.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.rust_capsule_project import ROOT, read_file, snapshot
from tools.transaction_guest_project import TEMPLATE

LANGUAGES = ("rust", "c", "typescript", "go", "java", "dotnet")
VARIANTS = ("forbidden-http", "result-boundary")
URL = "http://127.0.0.1:1/forbidden-transaction-effect"
HTTP = "latent:http/client@0.2.0"
CHILD = "latent:service/invoke@0.1.0"
SOURCES = {
    "rust": "src/lib.rs", "c": "src/main.c", "typescript": "src/main.ts",
    "go": "src/main.go", "java": "src/dev/latent/app/Capsule.java", "dotnet": "src/Main.cs",
}


def replace_once(source: str, before: str, after: str) -> str:
    if source.count(before) != 1:
        raise ValueError("controlled transaction variant source drift")
    return source.replace(before, after)


def forbidden_http(source: str, language: str) -> str:
    """Add a reachable real SDK call, preserving declared business results."""
    if language == "rust":
        source = replace_once(source, '"latent:intents/staging@0.1.0": latent_guest::bindings::intents,',
            '"latent:intents/staging@0.1.0": latent_guest::bindings::intents,\n'
            '        "latent:http/client@0.2.0": latent_guest::bindings::http,')
        return replace_once(source, '        if request.reject { return Err(BusinessError::Rejected); }',
            '        let forbidden = latent_guest::http::send(latent_guest::http::Request {\n'
            '            method: latent_guest::http::Method::Get,\n'
            f'            url: "{URL}".into(), headers: vec![], body: None,\n'
            '            body_media_type: None, idempotency_key: None, timeout_millis: Some(1000),\n'
            '        }).await;\n'
            '        let denied = matches!(&forbidden, Err(latent_guest::http::HttpError::PermissionDenied));\n'
            '        assert!(denied, "strict transaction must return typed HTTP permission-denied");\n'
            '        if denied { return Err(BusinessError::Rejected); }\n'
            '        if request.reject { return Err(BusinessError::Rejected); }')
    if language == "typescript":
        source = replace_once(source, "import type * as Contract",
            "import { send } from '../vendor/lsf/sdk/typescript-guest/capabilities/http.js';\nimport type * as Contract")
        return replace_once(source, "      if (request.reject) throw 'rejected' satisfies Contract.BusinessError;",
            f"      const forbidden = send({{ method: 'get', url: '{URL}', headers: [], timeoutMillis: 1000n }});\n"
            "      const denied = forbidden.tag === 'err' && forbidden.val.tag === 'permission-denied';\n"
            "      if (!denied) throw new Error('strict transaction must return typed HTTP permission-denied');\n"
            "      if (denied) throw 'rejected' satisfies Contract.BusinessError;\n"
            "      if (request.reject) throw 'rejected' satisfies Contract.BusinessError;")
    if language == "go":
        source = replace_once(source, '    "encoding/binary"',
            '    "encoding/binary"\n    http "wit_component/lsf/http"')
        return replace_once(source, '    if request.Reject { return wit.Err[api.Aggregate, api.BusinessError](api.BusinessError_Rejected) }',
            f'    forbidden := http.Send(http.Request{{Method: http.Method_Get, Url: "{URL}", Headers: []http.Header{{}},\n'
            '        Body: wit.None[[]uint8](), BodyMediaType: wit.None[string](),\n'
            '        IdempotencyKey: wit.None[string](), TimeoutMillis: wit.Some[uint64](1000)})\n'
            '    denied := !forbidden.IsOk() && forbidden.Err().Tag() == http.HttpError_PermissionDenied\n'
            '    if !denied { panic("strict transaction must return typed HTTP permission-denied") }\n'
            '    if denied { return wit.Err[api.Aggregate, api.BusinessError](api.BusinessError_Rejected) }\n'
            '    if request.Reject { return wit.Err[api.Aggregate, api.BusinessError](api.BusinessError_Rejected) }')
    if language == "java":
        return replace_once(source, '            if (request.reject()) return Result.err(Bindings.ExamplesTransactionalAggregateApiBusinessError.Rejected);',
            '            var forbidden = Bindings.LatentHttpClient.send(new Bindings.LatentHttpClientRequest(\n'
            f'                Bindings.LatentHttpClientMethod.Get, "{URL}", List.of(),\n'
            '                Option.none(), Option.none(), Option.none(), Option.none()));\n'
            '            boolean denied = forbidden.isError() && forbidden.error().tag() ==\n'
            '                Bindings.LatentHttpClientHttpError.permissionDenied().tag();\n'
            '            if (!denied) throw new IllegalStateException("strict transaction must return typed HTTP permission-denied");\n'
            '            if (denied) return Result.err(Bindings.ExamplesTransactionalAggregateApiBusinessError.Rejected);\n'
            '            if (request.reject()) return Result.err(Bindings.ExamplesTransactionalAggregateApiBusinessError.Rejected);')
    if language == "dotnet":
        source = replace_once(source, 'using Raw = ',
            'using HttpRaw = ServiceWorld.wit.Imports.latent.http.IClientImports;\nusing Raw = ')
        return replace_once(source, '        if (request.reject) return Result<IApiExports.Aggregate, IApiExports.BusinessError>.Err(IApiExports.BusinessError.REJECTED);',
            '        var forbidden = Http.Send(new HttpRaw.Request(HttpRaw.Method.GET,\n'
            f'            "{URL}", new System.Collections.Generic.List<HttpRaw.Header>(),\n'
            '            null, null, null, 1000));\n'
            '        bool denied = !forbidden.IsOk && forbidden.AsErr.Tag == HttpRaw.HttpError.Tags.PermissionDenied;\n'
            '        if (!denied) throw new InvalidOperationException("strict transaction must return typed HTTP permission-denied");\n'
            '        if (denied) return Result<IApiExports.Aggregate, IApiExports.BusinessError>.Err(IApiExports.BusinessError.REJECTED);\n'
            '        if (request.reject) return Result<IApiExports.Aggregate, IApiExports.BusinessError>.Err(IApiExports.BusinessError.REJECTED);')
    if language != "c":
        raise ValueError("unknown transaction guest language")
    source = replace_once(source, '#include "lsf/intents.h"',
        '#include "lsf/intents.h"\n#include "lsf/http.h"')
    source = replace_once(source, 'enum phase { READ_OLD,', 'enum phase { FORBIDDEN_HTTP, READ_OLD,')
    source = replace_once(source, '    lsf_state_call_t call;',
        '    lsf_state_call_t call;\n'
        '    latent_http_client_request_t http_request;\n'
        '    latent_http_client_result_response_http_error_t http_result;\n'
        '    bool http_returned;')
    source = replace_once(source, '    lsf_state_get_result_close(&frame->read);\n    lsf_state_entry_result_close',
        '    if (frame->http_returned && !frame->http_result.is_err)\n'
        '        lsf_http_response_close(&frame->http_result.val.ok);\n'
        '    lsf_state_get_result_close(&frame->read);\n    lsf_state_entry_result_close')
    source = replace_once(source, '        else lsf_state_call_retire(&frame->call);',
        '        else if (frame->phase != FORBIDDEN_HTTP) lsf_state_call_retire(&frame->call);\n'
        '        if (frame->phase == FORBIDDEN_HTTP)\n'
        '            frame->http_returned = state == LSF_ASYNC_RETURNED || state == LSF_ASYNC_CANCELLED_RETURNED;')
    source = replace_once(source, '        switch (frame->phase) {\n',
        '        switch (frame->phase) {\n'
        '        case FORBIDDEN_HTTP:\n'
        '            lsf_require(frame->http_result.is_err &&\n'
        '                frame->http_result.val.err.tag == LATENT_HTTP_CLIENT_HTTP_ERROR_PERMISSION_DENIED);\n'
        '            return aggregate_return(frame, true,\n'
        '                EXPORTS_EXAMPLES_TRANSACTIONAL_AGGREGATE_API_BUSINESS_ERROR_REJECTED);\n')
    return replace_once(source,
        '            if (frame->reject) return aggregate_return(frame, true,\n'
        '                EXPORTS_EXAMPLES_TRANSACTIONAL_AGGREGATE_API_BUSINESS_ERROR_REJECTED);\n'
        '            return aggregate_return(frame, false, 0);',
        '            frame->phase = FORBIDDEN_HTTP;\n'
        '            frame->http_request = (latent_http_client_request_t){\n'
        f'                .method = LATENT_HTTP_CLIENT_METHOD_GET, .url = LSF_LITERAL("{URL}"),\n'
        '                .timeout_millis = {true, 1000},\n'
        '            }; /* Arguments remain in the affine frame until retirement. */\n'
        '            status = latent_http_client_send(&frame->http_request, &frame->http_result);\n'
        '            break;')


def forbidden_child(source: str) -> str:
    """Retain an actual synchronous Java facade call inside the command view."""
    return replace_once(source, "        try (var command = State.acquireCommand().value()) {\n",
        "        try (var command = State.acquireCommand().value()) {\n"
        "            var forbidden = Bindings.LatentServiceInvoke.call(\n"
        '                new Bindings.LatentServiceInvokeTarget(Option.none(), "callee", "tests:local/api@1.0.0", "answer", Option.some("callee")),\n'
        '                new byte[]{91,93}, "application/vnd.latent.wit-values.v1+json",\n'
        "                new Bindings.LatentServiceInvokeCallOptions(Option.none(), (short) 0, Option.none(), List.of()));\n"
        '            boolean denied = forbidden.tag() == 2 && forbidden.platformFailureValue().code() ==\n'
        '                Bindings.LatentServiceInvokePlatformErrorCode.PermissionDenied;\n'
        '            if (!denied) throw new IllegalStateException("strict transaction must return typed child permission-denied");\n'
        '            if (denied) return Result.err(Bindings.ExamplesTransactionalAggregateApiBusinessError.Rejected);\n')


def create(directory: Path, language: str, variant: str, name: str | None = None, *,
           rust_event_profile: str | None = None, event_profile: str | None = None) -> Path:
    child = variant == "forbidden-child"
    if language not in LANGUAGES or (variant not in VARIANTS and not (child and language == "java")):
        raise ValueError("unknown controlled transaction guest variant")
    if variant == "result-boundary" and language != "rust":
        raise ValueError("result-boundary qualification guest requires Rust")
    if rust_event_profile is not None and (language != "rust" or variant not in {"forbidden-http", "result-boundary"}):
        raise ValueError("Rust event profile requires an explicit Rust transaction variant")
    if event_profile is not None and (language not in {"rust", "c", "typescript", "go", "dotnet"}
            or variant != "forbidden-http" or rust_event_profile is not None):
        raise ValueError("event profile requires an exclusive supported forbidden-HTTP variant")
    if language == "rust":
        from tools.rust_capsule_project import create as author
    elif language == "c":
        from tools.c_capsule_project import create as author
    elif language == "typescript":
        from tools.typescript_guest.project import create as author
    elif language == "go":
        from tools.go_capsule_project import create as author
    elif language == "java":
        from tools.java_capsule_project import create as author
    else:
        from tools.dotnet_guest.project import create as author
    selected_name = name or "transaction-" + language + "-" + variant
    selected_profile = event_profile if event_profile is not None else rust_event_profile
    project = (author(directory, TEMPLATE, selected_name, event_profile=selected_profile)
               if selected_profile is not None else author(directory, TEMPLATE, selected_name))
    if variant == "result-boundary":
        source = ROOT / "examples/rust-capsules" / TEMPLATE
        # An ordinary editable authored project, with unchanged captured SDK,
        # grants, companion, host imports and request resource ceilings.
        (project / SOURCES[language]).write_bytes(read_file(source / "result-boundary.rs"))
        (project / "wit/world.wit").write_bytes(read_file(source / "result-boundary-world.wit"))
        return project
    files = snapshot(project)
    world = files["wit/world.wit"].decode()
    selected = CHILD if child else HTTP
    if selected in world:
        raise ValueError("controlled transaction world unexpectedly permits HTTP")
    world = replace_once(world, "world service {", "world service {\n    import " + selected + ";")
    code = forbidden_child(files[SOURCES[language]].decode()) if child else forbidden_http(files[SOURCES[language]].decode(), language)
    # Read from the captured SDK, not mutable installed tools or ambient WIT.
    package = "invocation" if child else "http-v2"
    dependency = read_file(project / ("vendor/lsf/wit/platform/" + package + "/package.wit"))
    (project / SOURCES[language]).write_bytes(code.encode())
    (project / "wit/world.wit").write_bytes(world.encode())
    # Keep the captured package's canonical directory. Compiler staging can
    # resolve the same dependency independently; a second alias would declare
    # the identical package twice in the authored world.
    target = project / ("wit/deps/" + package + "/package.wit")
    target.parent.mkdir(parents=True, exist_ok=False)
    with target.open("xb") as output:
        output.write(dependency)
    return project


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--language", required=True, choices=LANGUAGES)
    parser.add_argument("--variant", required=True, choices=(*VARIANTS, "forbidden-child"))
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--name")
    parser.add_argument("--rust-event-profile", help="Exact observed event profile for a Rust transaction variant; grants no authority")
    parser.add_argument("--event-profile", help="Exact observed event profile for a supported forbidden-HTTP variant; grants no authority")
    arguments = parser.parse_args()
    print(create(arguments.project, arguments.language, arguments.variant, arguments.name,
                 rust_event_profile=arguments.rust_event_profile, event_profile=arguments.event_profile))


if __name__ == "__main__":
    main()
