//go:build !windows

package main

import (
	"os"
	"strings"
)

func mrttNetworkDNS() []string {
	raw, err := os.ReadFile("/etc/resolv.conf")
	if err != nil {
		return nil
	}
	var servers []string
	for _, line := range strings.Split(string(raw), "\n") {
		fields := strings.Fields(line)
		if len(fields) >= 2 && fields[0] == "nameserver" {
			servers = append(servers, fields[1])
		}
	}
	return parseDNSFallback(strings.Join(servers, ","))
}
