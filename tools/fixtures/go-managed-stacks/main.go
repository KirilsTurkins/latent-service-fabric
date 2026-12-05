package export_examples_greeting_api

import (
	"runtime"
	"runtime/debug"
	"strconv"

	wit "go.bytecodealliance.org/pkg/wit/types"
)

const initialWorkers = 0

var initial = initialize()
var calls uint32

func stackBytes() uint64 {
	var stats runtime.MemStats
	runtime.ReadMemStats(&stats)
	return stats.StackInuse
}

//go:noinline
func hold(depth int, ready chan<- struct{}, release <-chan struct{}) uint64 {
	var frame [8192]byte
	for index := 0; index < len(frame); index += 257 {
		frame[index] = byte(index + depth)
	}
	var checksum uint64
	if depth == 0 {
		ready <- struct{}{}
		<-release
	} else {
		checksum = hold(depth-1, ready, release)
	}
	for index := 0; index < len(frame); index += 257 {
		checksum += uint64(frame[index])
	}
	return checksum
}

type sample struct {
	before, live, after, sum uint64
}

func workers(count int) sample {
	ready := make(chan struct{})
	release := make(chan struct{})
	done := make(chan uint64)
	state := sample{before: stackBytes()}
	for i := 0; i < count; i++ {
		go func() { done <- hold(21, ready, release) }()
		<-ready
	}
	state.live = stackBytes()
	close(release)
	for i := 0; i < count; i++ {
		state.sum += <-done
	}
	runtime.GC()
	runtime.GC()
	state.after = stackBytes()
	return state
}

func initialize() uint64 {
	if initialWorkers != 0 {
		return workers(initialWorkers).sum
	}
	return 1
}

func (s sample) text() string {
	return strconv.FormatUint(s.before, 10) + "/" + strconv.FormatUint(s.live, 10) +
		"/" + strconv.FormatUint(s.after, 10) + "/" + strconv.FormatUint(s.sum, 10)
}

func Greet(mode string) wit.Result[string, string] {
	calls++
	if calls != 1 || initial == 0 {
		return wit.Err[string, string]("unexpected initial state")
	}
	debug.SetMaxStack(1 << 28)
	switch mode {
	case "plain":
		return wit.Ok[string, string](mode + "/" + strconv.FormatUint(stackBytes(), 10) + "/" + strconv.FormatUint(initial, 10))
	case "one":
		return wit.Ok[string, string](mode + "/" + workers(1).text())
	case "aggregate":
		return wit.Ok[string, string](mode + "/" + workers(4).text())
	case "reuse":
		first := workers(1)
		second := workers(1)
		return wit.Ok[string, string](mode + "/" + first.text() + "/" + second.text())
	default:
		return wit.Err[string, string]("unknown mode")
	}
}
