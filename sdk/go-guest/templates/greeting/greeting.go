// Package greeting contains the application logic shared with the WIT adapter.
package greeting

import (
	"errors"
	"strings"
)

// Greet applies the limits to the trimmed UTF-8 bytes.
func Greet(name string) (string, error) {
	name = strings.TrimSpace(name)
	if name == "" {
		return "", errors.New("Please enter a name.")
	}
	if len(name) > 100 {
		return "", errors.New("Use a name of at most 100 bytes.")
	}
	return "Hello, " + name + "!", nil
}
