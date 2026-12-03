package export_examples_go_standard_network_api

import (
	"encoding/json"

	smtp "github.com/emersion/go-smtp"
)

// Mode two explicitly resubmits once after an uncertain result. The ordinary
// published client has no retry middleware in any of these modes.
func Run(which uint32, input string) string {
	if which > 2 {
		return "unsupported-fixture-mode"
	}
	var config struct{ Address string }
	if json.Unmarshal([]byte(input), &config) != nil || config.Address == "" {
		return "fixture-input-error"
	}
	if which == 1 {
		client, err := smtp.Dial(config.Address)
		if err != nil {
			return "published-smtp-dial-error"
		}
		defer client.Close()
		if client.Noop() != nil || client.Quit() != nil {
			return "published-smtp-fresh-error"
		}
		return "published-smtp-fresh"
	}
	first := submit(config.Address)
	if which == 0 && first == "published-smtp-delivery-acknowledged" {
		return "published-smtp-unexpected-ack"
	}
	if which == 2 && first == "published-smtp-delivery-unknown" {
		return "explicit-retry-after-unknown:" + submit(config.Address)
	}
	return first
}

func submit(address string) string {
	client, err := smtp.Dial(address)
	if err != nil {
		return "published-smtp-dial-error"
	}
	defer client.Close()
	if client.Mail("sender@example.invalid", nil) != nil ||
		client.Rcpt("recipient@example.invalid", nil) != nil {
		return "published-smtp-envelope-error"
	}
	data, err := client.Data()
	if err != nil {
		return "published-smtp-data-error"
	}
	message := []byte("Subject: controlled fixture\r\n\r\nOne controlled message.\r\n")
	if n, err := data.Write(message); err != nil || n != len(message) {
		return "published-smtp-body-error"
	}
	if data.Close() == nil {
		return "published-smtp-delivery-acknowledged"
	}
	// The caller sees an error after it has attempted submission. Only the
	// independent peer observation can say whether it accepted the message.
	return "published-smtp-delivery-unknown"
}
