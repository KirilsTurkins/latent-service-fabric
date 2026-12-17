package export_examples_greeting_api

import (
	"time"

	wit "go.bytecodealliance.org/pkg/wit/types"
)

const pause = 160 * time.Millisecond

var settled int

func Greet(mode string) wit.Result[string, string] {
	if settled != 0 {
		return wit.Err[string, string]("stale worker state")
	}
	switch mode {
	case "fast":
		return wit.Ok[string, string]("immediate")
	case "joined":
		value := make(chan string)
		go func() { value <- "joined" }()
		return wit.Ok[string, string](<-value)
	case "worker", "declared", "panic":
		ready := make(chan struct{})
		go func() {
			timer := time.NewTimer(pause)
			close(ready)
			<-timer.C
			if mode == "panic" {
				panic("accepted worker failed")
			}
			settled++
		}()
		<-ready
		if mode == "declared" {
			return wit.Err[string, string]("declared after drain")
		}
		return wit.Ok[string, string]("worker drained")
	case "timer":
		time.AfterFunc(pause, func() { settled++ })
		return wit.Ok[string, string]("timer drained")
	}
	return wit.Err[string, string]("unknown mode")
}
