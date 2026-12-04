#!/usr/bin/env bash
set -euo pipefail
test "$(go env GOVERSION)" = go1.27.2 || { echo 'MRTT 1.1 requires the pinned Go 1.27.2 toolchain' >&2; exit 1; }
revision=983268482f19d00dab0c147cff423fb8edf8f161
python3 script/fetch_pinned_source.py https://github.com/ttrroyy/MRTT.git "$revision" mrtt-v11-source
python3 script/prepare_mrtt_v11.py mrtt-v11-source
case "$RUNNER_OS:$ARCH" in
    Windows:x64) export GOOS=windows GOARCH=amd64; extension=.exe ;;
    Linux:x86_64) export GOOS=linux GOARCH=amd64; extension= ;;
    *) echo 'MRTT 1.1 desktop package currently targets Windows x64' >&2; exit 1 ;;
esac
export CGO_ENABLED=0
mkdir -p csqtt-artifact
go -C mrtt-v11-source/go_client test ./...
go -C mrtt-v11-source/go_client build -mod=readonly -trimpath -ldflags='-s -w' -o "$PWD/csqtt-artifact/mrtt-v11-transport$extension" .
go -C mrtt-v11-source/mdtt build -mod=readonly -trimpath -ldflags='-s -w' -o "$PWD/csqtt-artifact/mdtt-client$extension" ./cmd/client
cp mrtt-v11-source/LICENSE csqtt-artifact/MRTT11-LICENSE
cp mrtt-v11-source/mdtt/LICENSE csqtt-artifact/MDTT-LICENSE
printf '%s\n' 'Original source: https://github.com/ttrroyy/MRTT' "Revision: $revision" 'Desktop changes: script/prepare_mrtt_v11.py in Rawline' > csqtt-artifact/MRTT11-SOURCE
tar -czf csqtt-artifact/mrtt-v11-source.tar.gz --exclude=.git --exclude='*.exe' -C mrtt-v11-source go_client mdtt LICENSE
