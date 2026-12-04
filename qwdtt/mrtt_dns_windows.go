//go:build windows

package main

import (
	"net"
	"runtime"
	"sort"
	"strings"
	"unsafe"

	"golang.org/x/sys/windows"
)

// MDTT must prefer the physical network's DNS, rather than Rawline's own
// virtual DNS address or a public resolver that a whitelist may block.
func mrttNetworkDNS() []string {
	var size uint32 = 16 * 1024
	for attempt := 0; attempt < 3; attempt++ {
		buffer := make([]byte, size)
		first := (*windows.IpAdapterAddresses)(unsafe.Pointer(&buffer[0]))
		flags := uint32(windows.GAA_FLAG_SKIP_UNICAST | windows.GAA_FLAG_SKIP_ANYCAST | windows.GAA_FLAG_SKIP_MULTICAST | windows.GAA_FLAG_INCLUDE_GATEWAYS)
		err := windows.GetAdaptersAddresses(windows.AF_UNSPEC, flags, 0, first, &size)
		if err == windows.ERROR_BUFFER_OVERFLOW {
			continue
		}
		if err != nil {
			return nil
		}
		type candidate struct {
			metric  uint32
			address string
		}
		var candidates []candidate
		for adapter := first; adapter != nil; adapter = adapter.Next {
			name := strings.ToLower(windows.UTF16PtrToString(adapter.FriendlyName))
			if adapter.OperStatus != windows.IfOperStatusUp || adapter.FirstGatewayAddress == nil ||
				strings.Contains(name, "rawline") || strings.Contains(name, "wintun") {
				continue
			}
			for server := adapter.FirstDnsServerAddress; server != nil; server = server.Next {
				ip := server.Address.IP()
				if ip != nil && !ip.IsLoopback() && !ip.IsUnspecified() && !ip.IsLinkLocalUnicast() {
					candidates = append(candidates, candidate{adapter.Ipv4Metric, net.JoinHostPort(ip.String(), "53")})
				}
			}
		}
		runtime.KeepAlive(buffer)
		sort.SliceStable(candidates, func(i, j int) bool { return candidates[i].metric < candidates[j].metric })
		var result []string
		seen := map[string]bool{}
		for _, value := range candidates {
			if !seen[value.address] {
				result = append(result, value.address)
				seen[value.address] = true
			}
		}
		return result
	}
	return nil
}
