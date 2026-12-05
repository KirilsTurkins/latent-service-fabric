package export_examples_greeting_api

import (
	"errors"
	"fmt"
	"net"
	"runtime"
	"strings"
	"time"

	wit "go.bytecodealliance.org/pkg/wit/types"
)

const maximumRead = 16 * 1024

func readByte(conn net.Conn, width int) string {
	// Both calls use the same Go allocation. Only the span passed to Read varies.
	// Keep identical ordinary application memory alive across the host read.
	// This makes the live read, rather than cold module preparation, determine the peak.
	retained := make([]byte, 8<<20)
	for i := 0; i < len(retained); i += 4096 {
		retained[i] = byte(i / 4096)
	}
	buf := make([]byte, maximumRead)
	n, err := conn.Read(buf[:width])
	runtime.KeepAlive(retained)
	if err == nil && n == 1 && buf[0] == 'K' {
		return "read/K"
	}
	var op *net.OpError
	var progress interface {
		AcceptedPrefixBytes() uint32
		MayHaveApplied() bool
	}
	if err != nil && errors.As(err, &op) && op.Op == "read" && errors.As(err, &progress) {
		return fmt.Sprintf("read-error/%s/%d/%d/%t", op.Err, n, progress.AcceptedPrefixBytes(), progress.MayHaveApplied())
	}
	return fmt.Sprintf("unexpected-read/%d/%v", n, err)
}

func Greet(input string) wit.Result[string, string] {
	mode, endpoint, ok := strings.Cut(input, "|")
	worker, size, selected := strings.Cut(mode, "-")
	if !ok || !selected || (worker != "root" && worker != "work") || (size != "small" && size != "large") {
		return wit.Err[string, string]("invalid read case")
	}
	width := maximumRead
	if size == "small" {
		width = 256
	}
	conn, err := net.DialTimeout("tcp", endpoint, 2*time.Second)
	if err != nil {
		return wit.Err[string, string]("connect: " + err.Error())
	}
	defer conn.Close()
	if worker == "root" {
		return wit.Ok[string, string](readByte(conn, width))
	}
	result := make(chan string)
	go func() { result <- readByte(conn, width) }()
	return wit.Ok[string, string](<-result)
}
