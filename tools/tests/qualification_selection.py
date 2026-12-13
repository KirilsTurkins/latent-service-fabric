"""Verify and invert only the reviewed tooling gate for historical workflow tests."""
import ast
import copy
import json
from pathlib import Path

PREFIX = "${{ needs.tooling-selection.outputs.reason != 'isolated-tooling:documentation-validator-tests' && ("
SUFFIX = ") }}"



def restore_pre_managed_task_receipts(test, tree, runner):
    """Verify the two bounds and both result paths before recovering their original AST."""
    limits = [ast.parse(definition).body[0] for definition in (
        "WORKFLOW_RECEIPT_BYTES = 1024 * 1024",
        "MANAGED_TASK_RECEIPT_BYTES = 1152 * 1024",
    )]
    for limit in limits:
        matches = [node for node in tree.body if ast.dump(node) == ast.dump(limit)]
        test.assertEqual(len(matches), 1)
        tree.body.remove(matches[0])

    writer, = [node for node in tree.body
               if isinstance(node, ast.FunctionDef) and node.name == 'write_workflow_receipt']
    signature = ast.parse("def write_workflow_receipt(path, value, *, maximum_bytes=WORKFLOW_RECEIPT_BYTES): pass")
    test.assertEqual(ast.dump(writer.args), ast.dump(signature.body[0].args))
    writer.args.kwonlyargs.clear()
    writer.args.kw_defaults.clear()
    bound = ast.parse("require(len(encoded) <= maximum_bytes, 'authoring-workflow-receipt-bound')").body[0]
    test.assertEqual(ast.dump(writer.body[1]), ast.dump(bound))
    writer.body[1].value.args[0].comparators[0] = limits[0].value

    selection = ast.parse("receipt_bytes = MANAGED_TASK_RECEIPT_BYTES if dotnet_task_reset_witness "
                          "else WORKFLOW_RECEIPT_BYTES").body[0]
    test.assertEqual(ast.dump(runner.body[1]), ast.dump(selection))
    runner.body.pop(1)
    calls = [node for node in ast.walk(runner) if isinstance(node, ast.Call)
             and isinstance(node.func, ast.Name) and node.func.id == 'write_workflow_receipt']
    expected = [ast.parse(f"write_workflow_receipt(evidence / {name!r}, result, maximum_bytes=receipt_bytes)",
                          mode="eval").body for name in ('workflow.json', 'FAILED.json')]
    test.assertCountEqual([ast.dump(call) for call in calls], [ast.dump(call) for call in expected])
    for call in calls:
        call.keywords.clear()


def restore_pre_dotnet_reset(test, tree):
    """Authenticate the #1795 reset selector before historical projections."""
    functions = [node for node in tree.body
                 if isinstance(node, ast.FunctionDef) and node.name == 'run']
    test.assertEqual(len(functions), 1)
    function = functions[0]
    name = 'dotnet_task_reset_witness'
    test.assertEqual(sum(argument.arg == name for argument in function.args.kwonlyargs), 1)
    test.assertEqual(function.args.kwonlyargs[-1].arg, name)
    default = function.args.kw_defaults[-1]
    test.assertIsInstance(default, ast.Constant)
    test.assertIs(default.value, False)
    expected_guard = ast.parse(
        "require(type(dotnet_task_reset_witness) is bool and "
        "(not dotnet_task_reset_witness or dotnet_task_runtime is True), "
        "'authoring-dotnet-reset-witness-selection')"
    ).body[0]
    test.assertEqual(ast.dump(function.body[0], include_attributes=False),
                     ast.dump(expected_guard, include_attributes=False))
    calls = [node for node in ast.walk(function)
             if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
             and node.func.id == 'probe_managed_tasks']
    test.assertEqual(len(calls), 1)
    call = calls[0]
    test.assertEqual(len(call.keywords), 1)
    test.assertEqual(call.keywords[0].arg, 'reset_notification')
    test.assertIsInstance(call.keywords[0].value, ast.Name)
    test.assertEqual(call.keywords[0].value.id, name)
    restore_pre_managed_task_receipts(test, tree, function)
    function.args.kwonlyargs.pop()
    function.args.kw_defaults.pop()
    function.body.pop(0)
    call.keywords.pop()
    test.assertFalse(any(isinstance(node, ast.Name) and node.id == name
                         for node in ast.walk(function)))
    return tree


def unwrap_tooling_gate(test, job):
    test.assertEqual(job.pop('needs'), 'tooling-selection')
    expression = job['if']
    test.assertTrue(expression.startswith(PREFIX) and expression.endswith(SUFFIX), expression)
    job['if'] = "${{ " + expression[len(PREFIX):-len(SUFFIX)] + " }}"


def check_http_upload(test, step, language, uploader):
    """Authenticate the extra SDK report separately from the original archives."""
    roots = {'java': ('java-private-http', 'java-published-http'),
             'go': ('go-standard-http-signed', 'go-http-adversarial', 'go-http-libraries')}
    reports = [root + '/qualification.json' for root in roots[language]]
    if language == 'java':
        reports.extend(root + '/' + name
                       for root in ('java-activation-fibers', 'java-fiber-io',
                                    'java-worker-libraries', 'java-standard-timers')
                       for name in ('FIBERS-COMPILE.json', 'signed-runtime.log'))
    else:
        reports.extend('go-' + group + '-result/receipt.json'
                       for group in ('admission', 'queued', 'managed-timers', 'synchronization'))
    test.assertEqual(step, {
        'name': 'Retain the signed HTTP reports without the compiler workspace',
        'if': "startsWith(github.head_ref, 'sdk/') || (github.event_name == 'workflow_dispatch' && startsWith(github.ref_name, 'sdk/'))",
        'uses': uploader,
        'with': {'name': 'sdk-http-' + language + '-${{ github.sha }}',
                 'path': ''.join('${{ runner.temp }}/' + report + '\n' for report in reports),
                 'if-no-files-found': 'error', 'retention-days': 7},
    })


def restore_java_pre_tooling_view(test, workflow):
    # Authenticate and invert the development-push route before comparing a
    # historical pull-request-only workflow; do not relax its path filters.
    events = workflow['on'] if 'on' in workflow else workflow[True]
    test.assertEqual(events.pop('push'), events['pull_request'])
    test.assertEqual(events['pull_request']['branches'], ['development'])
    jobs = workflow['jobs']
    steps = jobs['compiler-component']['steps']
    check_http_upload(test, steps[-2], 'java', steps[-1]['uses'])
    steps.pop(-2)
    for name in ('compiler-component', 'dependency-ingestion', 'http-public-spi', 'public-fiber-assembly'):
        unwrap_tooling_gate(test, jobs[name])
    selector = jobs.pop('tooling-selection')
    test.assertEqual(selector['outputs']['reason'], '${{ steps.select.outputs.reason }}')
    result = jobs.pop('selection-result')
    test.assertEqual(result['needs'], 'tooling-selection')
    test.assertEqual(result['if'], 'always()')
    # An independently added Java queue qualification remains fully pinned by
    # its current workflow contract; it is outside these older comparisons.
    if 'queue-heap-control' in jobs:
        from tools.ci_lane_inventory import workflow_model
        root = Path(__file__).resolve().parents[2]
        current = workflow_model((root / '.github/workflows/java-guest-feasibility.yml').read_text(encoding='utf-8'))
        actual = copy.deepcopy(current['jobs']['queue-heap-control'])
        for step in actual.get('steps', []):
            if 'uses' in step:
                test.assertIn('@', step['uses'])
                step['uses'] = step['uses'].rsplit('@', 1)[0]
        contract = json.loads((root / 'tools/ci/contracts/workflows/java-guest-feasibility.yml/jobs/queue-heap-control.json').read_text(encoding='utf-8'))
        test.assertEqual(actual, contract['definition'])
        jobs.pop('queue-heap-control')
