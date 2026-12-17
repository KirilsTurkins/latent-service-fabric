// lsf-example-begin: capsule
package export_examples_greeting_api

import (
	"wit_component/src/greeting"

	wit "go.bytecodealliance.org/pkg/wit/types"
)

func Greet(name string) wit.Result[string, string] {
	message, err := greeting.Greet(name)
	if err != nil {
		return wit.Err[string, string](err.Error())
	}
	return wit.Ok[string, string](message)
}

// lsf-example-end: capsule
