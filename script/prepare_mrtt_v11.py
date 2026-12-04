"""Add desktop packet I/O to pinned MRTT 1.1; retain its TURN/SRTP protocol."""
from pathlib import Path
import sys


def replace_once(text, before, after):
    if text.count(before) != 1:
        raise RuntimeError("Pinned MRTT 1.1 integration boundary changed: " + before[:80])
    return text.replace(before, after, 1)


def prepare(root):
    client = Path(root) / "go_client"
    main = (client / "main.go").read_text(encoding="utf-8")
    main = replace_once(main, '\t"context"\n', '\t"context"\n\t"encoding/base64"\n')
    main = replace_once(main, 'flag.String("password", "",', 'flag.String("password", os.Getenv("MRTT_PASSWORD"),')
    main = replace_once(main, 'flag.String("device-id", "unknown",', 'flag.String("device-id", os.Getenv("MRTT_DEVICE_ID"),')
    main = replace_once(main, '\tflag.Parse()\n', '\tdesktopPackets := flag.Bool("desktop-packets", false, "desktop loopback IP packet bridge")\n\tflag.Parse()\n\tos.Unsetenv("MRTT_PASSWORD")\n')
    main = replace_once(main, '\tif activeConnMode == "rawtun" {\n\t\tdisp = NewDispatcherPendingTUN(ctx, stats)',
                        '\tif *desktopPackets {\n\t\tdisp = NewDesktopDispatcher(ctx, localConn, stats)\n\t} else if activeConnMode == "rawtun" {\n\t\tdisp = NewDispatcherPendingTUN(ctx, stats)')
    main = replace_once(main, '\t\t\t\tif *tunFdSock == "" {',
                        '\t\t\t\tif *desktopPackets {\n\t\t\t\t\tfmt.Printf("MRTT11_CONFIG|%s\\n", base64.StdEncoding.EncodeToString([]byte(rawConf)))\n\t\t\t\t\treturn\n\t\t\t\t}\n\n\t\t\t\tif *tunFdSock == "" {')
    main = replace_once(main, 'if !strings.Contains(line, "error:tunnel stopped") {',
                        'if !strings.Contains(line, "error:tunnel stopped") && !strings.HasPrefix(line, "TURN_CREDS|") {')
    (client / "main.go").write_text(main, encoding="utf-8", newline="\n")
    dispatcher = (client / "dispatcher.go").read_text(encoding="utf-8")
    dispatcher = replace_once(dispatcher, 'type Dispatcher struct {\n', 'type Dispatcher struct {\n\tdesktopRaw bool\n')
    dispatcher = replace_once(dispatcher, 'func NewDispatcher(ctx context.Context,', '''func NewDesktopDispatcher(ctx context.Context, local net.PacketConn, stats *Stats) *Dispatcher {
    dctx, cancel := context.WithCancel(ctx)
    ready := make(chan struct{})
    close(ready)
    d := &Dispatcher{localConn: local, desktopRaw: true, ready: ready, ReturnCh: make(chan []byte, returnChBuf), ctx: dctx, cancel: cancel, stats: stats}
    d.wg.Add(2)
    go d.readLoop()
    go d.writeLoop()
    return d
}

func NewDispatcher(ctx context.Context,''')
    dispatcher = replace_once(dispatcher, '\t\tif d.tunFile != nil {\n\t\t\tdispatch =',
                              '\t\tif d.tunFile != nil || d.desktopRaw {\n\t\t\tdispatch =')
    (client / "dispatcher.go").write_text(dispatcher, encoding="utf-8", newline="\n")
    for name in ("tun_fd.go", "listen.go"):
        path = client / name
        source = path.read_text(encoding="utf-8")
        if not source.startswith("package main\n"):
            raise RuntimeError("Unexpected platform boundary: " + name)
        path.write_text("//go:build !windows\n\n" + source, encoding="utf-8", newline="\n")
    (client / "desktop_windows.go").write_text('''//go:build windows

package main

import (
    "errors"
    "net"
    "os"
)

func listenUDP(address string) (net.PacketConn, error) { return net.ListenPacket("udp4", address) }
func recvTunFD(string) (*os.File, error) { return nil, errors.New("use -desktop-packets on Windows") }
''', encoding="utf-8", newline="\n")


if __name__ == "__main__":
    prepare(Path(sys.argv[1]))
