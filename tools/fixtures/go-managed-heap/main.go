package export_examples_greeting_api

import (
	wit "go.bytecodealliance.org/pkg/wit/types"
	"runtime"
	"runtime/debug"
	"strconv"
)

const initialSize = 192 << 10

var initial = buffer(initialSize)
var retained [32][]byte

//go:noinline
func buffer(size int) []byte {
	data := make([]byte, size)
	for i := 0; i < len(data); i += 4096 {
		data[i] = byte(i >> 12)
	}
	data[len(data)-1] = 43
	return data
}

func measured() string {
	var m runtime.MemStats
	runtime.ReadMemStats(&m)
	return strconv.FormatUint(m.HeapInuse, 10)
}

func Greet(mode string) wit.Result[string, string] {
	if len(initial) != initialSize || initial[len(initial)-1] != 43 || retained[0] != nil {
		return wit.Err[string, string]("unexpected initial state")
	}
	debug.SetMemoryLimit(1 << 60)
	if mode == "plain" {
		return wit.Ok[string, string]("plain/" + measured())
	}
	result := make(chan string)
	go func() {
		switch mode {
		case "large":
			retained[0] = buffer(3 << 20)
		case "aggregate":
			for i := 0; i < 24; i++ {
				retained[i] = buffer(128 << 10)
			}
		case "reclaim":
			for i := 0; i < 4; i++ {
				retained[i] = buffer(128 << 10)
			}
			before := measured()
			for i := range retained {
				retained[i] = nil
			}
			runtime.GC()
			after := measured()
			for i := 0; i < 4; i++ {
				retained[i] = buffer(128 << 10)
			}
			result <- mode + "/" + before + "/" + after + "/" + measured()
			return
		default:
			result <- "unknown"
			return
		}
		runtime.GC()
		result <- mode + "/" + strconv.Itoa(int(retained[0][len(retained[0])-1])) + "/" + measured()
	}()
	return wit.Ok[string, string](<-result)
}
