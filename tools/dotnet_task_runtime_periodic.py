"""Ordinary PeriodicTimer consumers for the standard NativeAOT task programme."""
from pathlib import Path

from tools.build_observation import build_environment
from tools.dotnet_guest.compiler import SDK_VERSION
from tools.phase2_operator_process import require
from tools.rust_capsule_build import Commands
from tools.rust_capsule_project import ROOT, digest, fresh


CASES = ('periodic-tick-and-rearm', 'periodic-cancel-and-reuse', 'periodic-dispose-pending')

SOURCE = r'''
        case "periodic-tick-and-rearm": {
            using var timer = new PeriodicTimer(Timeout.InfiniteTimeSpan);
            Task<bool> tick = timer.WaitForNextTickAsync().AsTask();
            Incomplete(tick);
            try {
                timer.Period = TimeSpan.Zero;
                throw new Exception("zero period accepted");
            } catch (ArgumentOutOfRangeException) { }
            var period = TimeSpan.FromMilliseconds(30);
            timer.Period = period;
            if (timer.Period != period || !tick.GetAwaiter().GetResult())
                throw new Exception("rearmed timer failed to deliver its tick");
            timer.Dispose();
            if (timer.WaitForNextTickAsync().GetAwaiter().GetResult())
                throw new Exception("disposed timer reported another tick");
            break;
        }
        case "periodic-cancel-and-reuse": {
            using var timer = new PeriodicTimer(Timeout.InfiniteTimeSpan);
            using var source = new CancellationTokenSource();
            var token = source.Token;
            Task<bool> waiting = timer.WaitForNextTickAsync(token).AsTask();
            Incomplete(waiting);
            source.Cancel();
            try {
                waiting.GetAwaiter().GetResult();
                throw new Exception("pending timer wait ignored cancellation");
            } catch (OperationCanceledException error) {
                if (error.CancellationToken != token || !waiting.IsCanceled)
                    throw new Exception("wait lost the originating cancellation");
            }
            var again = timer.WaitForNextTickAsync().AsTask();
            Incomplete(again);
            timer.Period = TimeSpan.FromMilliseconds(30);
            if (!again.GetAwaiter().GetResult())
                throw new Exception("cancelled wait stopped the underlying timer");
            break;
        }
        case "periodic-dispose-pending": {
            using var timer = new PeriodicTimer(Timeout.InfiniteTimeSpan);
            var activeTick = timer.WaitForNextTickAsync().AsTask();
            Incomplete(activeTick);
            try {
                _ = timer.WaitForNextTickAsync();
                throw new Exception("two consumers accepted by one timer");
            } catch (InvalidOperationException) { }
            var closer = Task.Run(() => timer.Dispose());
            if (activeTick.GetAwaiter().GetResult())
                throw new Exception("disposal produced a phantom tick");
            closer.GetAwaiter().GetResult();
            if (timer.WaitForNextTickAsync().GetAwaiter().GetResult())
                throw new Exception("fresh wait remained active after disposal");
            break;
        }
'''


def reference(directory: Path, source: str) -> dict:
    work = fresh(directory)
    (work / 'Library.cs').write_text(source, encoding='utf-8')
    (work / 'Program.cs').write_text('System.Console.WriteLine(OutsideTasks.Library.Run(args[0]));\n', encoding='utf-8')
    (work / 'Timer.csproj').write_text(
        '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><OutputType>Exe</OutputType>'
        '<TargetFramework>net10.0</TargetFramework><Nullable>enable</Nullable></PropertyGroup></Project>',
        encoding='utf-8')
    (work / 'global.json').write_bytes((ROOT / 'sdk/dotnet-guest/global.json').read_bytes())
    (work / 'NuGet.Config').write_text(
        '<configuration><packageSources><clear /></packageSources></configuration>', encoding='utf-8')
    environment = build_environment(work)
    environment.update(DOTNET_CLI_HOME=str(work), DOTNET_NOLOGO='1', DOTNET_CLI_TELEMETRY_OPTOUT='1')
    commands = Commands(work, work, environment, deadline_seconds=90, command_seconds=60)
    version = commands.run('sdk-version', 'dotnet', '--version').decode().strip()
    require(version == SDK_VERSION, 'periodic-timer-reference-sdk-version')
    commands.run('build', 'dotnet', 'build', 'Timer.csproj', '--configuration', 'Release')
    cases = {}
    for mode in CASES:
        result = commands.run(mode, 'dotnet', work / 'bin/Release/net10.0/Timer.dll', mode).decode().strip()
        require(result == f'ordinary-tasks:{mode}|fresh=1', 'periodic-timer-reference-' + mode)
        cases[mode] = result
    return {'sdk': version, 'librarySource': digest(source.encode('utf-8')), 'cases': cases}
