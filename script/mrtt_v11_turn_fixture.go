// A loopback-only TURN fixture for protocol/desktop integration tests.
package main

import (
	"net"
	"os"
	"os/signal"
	"syscall"
	"github.com/pion/turn/v5"
)

func main() {
	listener, err := net.Listen("tcp4", "127.0.0.1:18570")
	if err != nil { panic(err) }
	server, err := turn.NewServer(turn.ServerConfig{
		Realm: "rawline-fixture",
		AuthHandler: func(attributes *turn.RequestAttributes) (string, []byte, bool) {
			if attributes.Username != "fixture" { return "", nil, false }
			return "fixture", turn.GenerateAuthKey("fixture", "rawline-fixture", "fixture-password"), true
		},
		ListenerConfigs: []turn.ListenerConfig{{
			Listener: listener,
			RelayAddressGenerator: &turn.RelayAddressGeneratorStatic{RelayAddress: net.ParseIP("127.0.0.1"), Address: "127.0.0.1"},
			PermissionHandler: func(_ net.Addr, peer net.IP) bool { return peer.Equal(net.ParseIP("127.0.0.1")) },
		}},
	})
	if err != nil { panic(err) }
	defer server.Close()
	stop := make(chan os.Signal, 1)
	signal.Notify(stop, syscall.SIGINT, syscall.SIGTERM)
	<-stop
}
