package main

import (
	"encoding/base64"
	"encoding/json"
	"strings"
	"testing"
)

func v11Config(t *testing.T, change func(map[string]any)) (*mrttConfig, error) {
	return mrttTestConfig(t, func(m map[string]any) {
		m["mrtt_version"] = "1.1"
		delete(m, "hashes")
		m["server_access"] = map[string]any{"pin": "sha256/" + base64.StdEncoding.EncodeToString(make([]byte, 32)), "dns": "t.example.com", "dk": "0123456789abcdef0123456789abcdef"}
		if change != nil {
			change(m)
		}
	})
}

func TestMRTTV11AcceptsServerBindingWithoutVKAccountAndKeepsLegacyValidation(t *testing.T) {
	c, err := v11Config(t, nil)
	if err != nil {
		t.Fatal(err)
	}
	b, err := mrttV11ServerBinding(c)
	if err != nil || b.Provider != "vk" || b.Peer != c.Peer || b.DNS != "t.example.com" {
		t.Fatal(b, err)
	}
	args := strings.Join(mrttV11Arguments(c, b), " ")
	if strings.Contains(args, c.Password) || strings.Contains(args, b.Grant) || !strings.Contains(args, "-native-srtp auto") || !strings.Contains(args, "-desktop-packets") {
		t.Fatal("unsafe or incorrect MRTT 1.1 launch")
	}
	if _, err := mrttTestConfig(t, func(m map[string]any) { delete(m, "hashes") }); err == nil {
		t.Fatal("legacy profile lost hash validation")
	}
	if _, err := v11Config(t, func(m map[string]any) { m["mrtt_version"] = "9" }); err == nil {
		t.Fatal("unknown version accepted")
	}
}

func TestMRTTV11RejectsUntrustedBindingParameters(t *testing.T) {
	for name, change := range map[string]func(map[string]any){
		"missing access": func(m map[string]any) { delete(m, "server_access") },
		"missing pin": func(m map[string]any) {
			m["server_access"] = map[string]any{"dns": "t.example.com", "dk": "0123456789abcdef"}
		},
		"redirect": func(m map[string]any) {
			m["server_access"] = map[string]any{"pin": "sha256/" + base64.StdEncoding.EncodeToString(make([]byte, 32)), "url": "http://example.com/api/turn-binding"}
		},
		"public listener": func(m map[string]any) { m["listen"] = "0.0.0.0:9000" },
		"Jitsi":           func(m map[string]any) { m["transport"] = "jitsi" },
		"DNS key mismatch": func(m map[string]any) {
			m["server_access"] = map[string]any{"pin": "sha256/" + base64.StdEncoding.EncodeToString(make([]byte, 32)), "dns": "t.example.com"}
		},
		"foreign grant": func(m map[string]any) {
			m["turn_binding"] = map[string]any{"provider": "vk", "peer": "other.example:56000"}
		},
	} {
		t.Run(name, func(t *testing.T) {
			if _, err := v11Config(t, change); err == nil {
				t.Fatal("unsafe binding accepted")
			}
		})
	}
}

func TestMRTTV11MultiProviderLinkUsesSelectedProviderAndPeer(t *testing.T) {
	c, err := v11Config(t, nil)
	if err != nil {
		t.Fatal(err)
	}
	b, err := mrttV11ServerBinding(c)
	if err != nil {
		t.Fatal(err)
	}
	other := b
	other.Provider = "max"
	c.TurnBinding, _ = json.Marshal(map[string]any{"selected": "max", "bindings": []mrttV11Binding{b, other}})
	c.Transport = "max"
	selected, err := mrttV11ServerBinding(c)
	if err != nil || selected.Provider != "max" {
		t.Fatal(err)
	}
	other.Peer = "other.example:56000"
	c.TurnBinding, _ = json.Marshal(map[string]any{"selected": "max", "bindings": []mrttV11Binding{b, other}})
	if _, err := mrttV11ServerBinding(c); err == nil {
		t.Fatal("mixed peer link accepted")
	}
}

func TestMRTTV11ConfigMTUAndDNSAreValidatedBeforeOpeningSOCKS(t *testing.T) {
	raw, err := parseMRTTV11Tunnel("RAWCONF:10.77.0.2|1.1.1.1,8.8.8.8|1300", 1280)
	if err != nil || raw != "RAWCONF:10.77.0.2|1.1.1.1,8.8.8.8|1280" {
		t.Fatal(raw, err)
	}
	for _, raw := range []string{"TUNCONF:10.1.1.2:1.1.1.1", "RAWCONF:garbage|1.1.1.1|1300", "RAWCONF:10.77.0.2|bad.example|1300", "RAWCONF:10.77.0.2|1.1.1.1|99999"} {
		if _, err := parseMRTTV11Tunnel(raw, 1280); err == nil {
			t.Fatal("invalid tunnel accepted")
		}
	}
}
