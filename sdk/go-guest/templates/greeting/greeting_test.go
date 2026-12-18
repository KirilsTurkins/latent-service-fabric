package greeting

import (
	"strings"
	"testing"
)

func TestGreet(t *testing.T) {
	limit := strings.Repeat("é", 50)
	for _, test := range []struct {
		label, input, want, wantError string
	}{
		{"name", "Ada", "Hello, Ada!", ""},
		{"trim", " Grüße ", "Hello, Grüße!", ""},
		{"blank", " ", "", "Please enter a name."},
		{"empty", "", "", "Please enter a name."},
		{"unicode whitespace", "\t\u2003\n", "", "Please enter a name."},
		{"100 bytes after trimming", "\u2003" + limit + "\t", "Hello, " + limit + "!", ""},
		{"101 bytes", limit + "a", "", "Use a name of at most 100 bytes."},
	} {
		t.Run(test.label, func(t *testing.T) {
			got, err := Greet(test.input)
			if got != test.want || (err == nil) != (test.wantError == "") || (err != nil && err.Error() != test.wantError) {
				t.Fatalf("Greet(%q) = %q, %v; want %q, %q", test.input, got, err, test.want, test.wantError)
			}
		})
	}
}
