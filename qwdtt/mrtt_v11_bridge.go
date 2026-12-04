package main

import (
	"bufio"
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/netip"
	"net/url"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"regexp"
	"runtime"
	"strconv"
	"strings"
	"syscall"
	"time"
)

type mrttV11Binding struct {
	Provider string `json:"provider"`
	Peer     string `json:"peer"`
	URL      string `json:"url"`
	Grant    string `json:"grant"`
	Workers  int    `json:"workers"`
	Pin      string `json:"pin"`
	DNS      string `json:"dns"`
	DNSKey   string `json:"dk"`
}

var mrttDNSDomain = regexp.MustCompile(`^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$`)
var mrttDNSKey = regexp.MustCompile(`^[A-Za-z0-9+/=_-]{16,128}$`)

func mrttV11ServerBinding(c *mrttConfig) (mrttV11Binding, error) {
	var binding mrttV11Binding
	if len(c.TurnBinding) > 0 && string(c.TurnBinding) != "null" && string(c.TurnBinding) != "{}" {
		var profile struct {
			Selected string           `json:"selected"`
			Bindings []mrttV11Binding `json:"bindings"`
		}
		if json.Unmarshal(c.TurnBinding, &profile) != nil {
			return binding, errors.New("invalid MRTT 1.1 binding")
		}
		if len(profile.Bindings) > 0 {
			if len(profile.Bindings) > 2 {
				return binding, errors.New("invalid MRTT 1.1 binding count")
			}
			seen := map[string]bool{}
			for _, candidate := range profile.Bindings {
				if seen[candidate.Provider] || candidate.Peer != c.Peer || (candidate.Provider != "vk" && candidate.Provider != "max") {
					return binding, errors.New("invalid MRTT 1.1 binding peer or provider")
				}
				seen[candidate.Provider] = true
				if candidate.Provider == c.Transport {
					binding = candidate
				}
			}
		} else if json.Unmarshal(c.TurnBinding, &binding) != nil {
			return binding, errors.New("invalid MRTT 1.1 binding")
		}
	} else {
		var access struct {
			Pin    string `json:"pin"`
			DNS    string `json:"dns"`
			DNSKey string `json:"dk"`
			URL    string `json:"url"`
		}
		if len(c.ServerAccess) == 0 || json.Unmarshal(c.ServerAccess, &access) != nil {
			return binding, errors.New("MRTT 1.1 needs a server account binding link")
		}
		host, _, _ := net.SplitHostPort(c.Peer)
		endpoint := access.URL
		if endpoint == "" {
			endpoint = "https://" + net.JoinHostPort(host, "56002") + "/api/turn-binding"
		}
		secret := sha256.Sum256([]byte("mrtt-turn-binding\x00" + c.Transport + "\x00" + c.Password))
		binding = mrttV11Binding{c.Transport, c.Peer, endpoint, base64.RawURLEncoding.EncodeToString(secret[:]), 100, access.Pin, access.DNS, access.DNSKey}
	}
	parsed, err := url.Parse(binding.URL)
	grant, grantErr := base64.RawURLEncoding.Strict().DecodeString(binding.Grant)
	pin, pinErr := base64.StdEncoding.Strict().DecodeString(strings.TrimPrefix(binding.Pin, "sha256/"))
	if binding.Peer != c.Peer || binding.Provider != c.Transport || (binding.Provider != "vk" && binding.Provider != "max") ||
		err != nil || parsed.Scheme != "https" || parsed.Hostname() == "" || parsed.User != nil ||
		parsed.Path != "/api/turn-binding" || parsed.RawQuery != "" || parsed.Fragment != "" ||
		grantErr != nil || len(grant) != 32 || !strings.HasPrefix(binding.Pin, "sha256/") || pinErr != nil || len(pin) != 32 ||
		binding.Workers < 1 || binding.Workers > 100 {
		return binding, errors.New("invalid MRTT 1.1 server binding, grant or TLS pin")
	}
	if (binding.DNS == "") != (binding.DNSKey == "") || len(binding.DNS) > 120 ||
		(binding.DNS != "" && (!mrttDNSDomain.MatchString(binding.DNS) || !mrttDNSKey.MatchString(binding.DNSKey))) {
		return binding, errors.New("invalid MRTT 1.1 MDTT configuration")
	}
	return binding, nil
}

func validateMRTTV11(c *mrttConfig) error {
	if c.DeviceID == "" || c.Workers < 1 || c.Workers > 100 || c.MTU < 576 || c.MTU > 1500 ||
		(c.Transport != "vk" && c.Transport != "max") ||
		(c.TurnTransport != "udp" && c.TurnTransport != "tcp" && c.TurnTransport != "tcp_tls") ||
		(c.SRTPMode != "auto" && c.SRTPMode != "wrap" && c.SRTPMode != "dtls") {
		return errors.New("invalid MRTT 1.1 transport configuration")
	}
	for _, address := range []string{c.Listen, c.SOCKS} {
		host, port, err := net.SplitHostPort(address)
		p, _ := strconv.Atoi(port)
		if err != nil || host != "127.0.0.1" || p < 1 || p > 65535 {
			return errors.New("invalid MRTT 1.1 loopback listener")
		}
	}
	if c.SOCKSUser == "" || c.SOCKSPass == "" {
		return errors.New("MRTT 1.1 SOCKS credentials required")
	}
	_, err := mrttV11ServerBinding(c)
	return err
}

func mrttV11Arguments(c *mrttConfig, binding mrttV11Binding) []string {
	transport := c.TurnTransport
	if transport == "tcp_tls" {
		transport = "tcp"
	}
	return []string{"-peer", c.Peer, "-listen", c.Listen, "-n", strconv.Itoa(min(c.Workers, binding.Workers)),
		"-mode", "rawtun", "-native-srtp", c.SRTPMode, "-vk-auth", "account", "-turn-transport", transport,
		"-desktop-packets", "-go-dns", "operator"}
}

func mrttV11Environment(c *mrttConfig, binding mrttV11Binding, directory string) []string {
	var environment []string
	for _, value := range os.Environ() {
		if !strings.HasPrefix(value, "MRTT_") {
			environment = append(environment, value)
		}
	}
	environment = append(environment, "MRTT_PASSWORD="+c.Password, "MRTT_DEVICE_ID="+c.DeviceID,
		"MRTT_BINDING_PROVIDER="+binding.Provider, "MRTT_BINDING_URL="+binding.URL,
		"MRTT_BINDING_GRANT="+binding.Grant, "MRTT_BINDING_PIN="+binding.Pin)
	if binding.DNS != "" {
		resolvers := parseDNSFallback(strings.Join(c.DNSResolvers, ","))
		if len(resolvers) == 0 {
			resolvers = mrttNetworkDNS()
		}
		environment = append(environment, "MRTT_BINDING_DNS_DOMAIN="+binding.DNS, "MRTT_BINDING_DNS_KEY="+binding.DNSKey,
			"MRTT_DNS_TUNNEL_BIN="+filepath.Join(directory, mrttV11Executable("mdtt-client")),
			"MRTT_DNS_TUNNEL_RESOLVERS="+strings.Join(resolvers, ","))
	}
	return environment
}

func mrttV11Executable(name string) string {
	if runtime.GOOS == "windows" {
		return name + ".exe"
	}
	return name
}

func parseMRTTV11Tunnel(raw string, requestedMTU int) (string, error) {
	if !strings.HasPrefix(raw, "RAWCONF:") {
		return "", errors.New("invalid MRTT 1.1 tunnel configuration")
	}
	parts := strings.Split(strings.TrimPrefix(raw, "RAWCONF:"), "|")
	if len(parts) < 3 || len(parts) > 4 {
		return "", errors.New("invalid MRTT 1.1 tunnel configuration")
	}
	ip := net.ParseIP(parts[0])
	mtu, err := strconv.Atoi(parts[2])
	if ip == nil || ip.To4() == nil || ip.IsUnspecified() || err != nil || mtu < 576 || mtu > 1500 {
		return "", errors.New("invalid MRTT 1.1 tunnel address or MTU")
	}
	for _, dns := range strings.Split(parts[1], ",") {
		if net.ParseIP(dns) == nil {
			return "", errors.New("invalid MRTT 1.1 DNS")
		}
	}
	return "RAWCONF:" + parts[0] + "|" + parts[1] + "|" + strconv.Itoa(min(mtu, requestedMTU)), nil
}

func runMRTTV11Bridge(c *mrttConfig) error {
	binding, err := mrttV11ServerBinding(c)
	if err != nil {
		return err
	}
	ctx, cancel := signal.NotifyContext(context.Background(), syscall.SIGTERM, syscall.SIGINT)
	defer cancel()
	executable, err := os.Executable()
	if err != nil {
		return err
	}
	directory := filepath.Dir(executable)
	cache, err := os.UserCacheDir()
	if err != nil {
		return err
	}
	base := filepath.Join(cache, "Rawline", "mrtt-v11")
	if err := os.MkdirAll(base, 0700); err != nil {
		return err
	}
	state, err := os.MkdirTemp(base, "session-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(state)
	command := exec.Command(filepath.Join(directory, mrttV11Executable("mrtt-v11-transport")), mrttV11Arguments(c, binding)...)
	command.Dir = state
	command.Env = mrttV11Environment(c, binding, directory)
	input, err := command.StdinPipe()
	if err != nil {
		return err
	}
	defer input.Close()
	reader, writer := io.Pipe()
	defer reader.Close()
	defer writer.Close()
	command.Stdout, command.Stderr = writer, writer
	configs := make(chan string, 1)
	scanDone := make(chan struct{})
	go func() {
		defer close(scanDone)
		scanner := bufio.NewScanner(reader)
		scanner.Buffer(make([]byte, 4096), 1<<20)
		for scanner.Scan() {
			line := scanner.Text()
			if text, ok := strings.CutPrefix(line, "MRTT11_CONFIG|"); ok {
				decoded, decodeErr := base64.StdEncoding.Strict().DecodeString(text)
				if decodeErr == nil {
					select {
					case configs <- string(decoded):
					default:
					}
				}
			}
			if strings.Contains(line, "на сервере к этому конфигу не привязан аккаунт") {
				fmt.Println("[MRTT 1.1] На сервере к этому профилю не привязан аккаунт транспорта")
				cancel()
			}
			// Child logs may include call links, credentials or local file paths.
		}
	}()
	defer func() { reader.Close(); <-scanDone }()
	if err := command.Start(); err != nil {
		return errors.New("cannot start bundled MRTT 1.1 transport")
	}
	closeOwner, err := ownCSQTTChild(command)
	if err != nil {
		command.Process.Kill()
		command.Wait()
		return errors.New("cannot own MRTT 1.1 transport lifetime")
	}
	defer closeOwner()
	done := make(chan struct{})
	go func() { command.Wait(); writer.Close(); close(done) }()
	defer func() {
		cancel()
		_, _ = io.WriteString(input, "STOP\n")
		select {
		case <-done:
		case <-time.After(5 * time.Second):
			command.Process.Kill()
			<-done
		}
	}()
	go func() {
		scanner := bufio.NewScanner(os.Stdin)
		for scanner.Scan() {
			if strings.TrimSpace(scanner.Text()) == "STOP" {
				cancel()
				return
			}
		}
		cancel()
	}()
	var raw string
	select {
	case raw = <-configs:
	case <-ctx.Done():
		return ctx.Err()
	case <-done:
		return errors.New("MRTT 1.1 stopped before tunnel setup")
	case <-time.After(2 * time.Minute):
		return errors.New("MRTT 1.1 TURN connection timed out")
	}
	raw, err = parseMRTTV11Tunnel(raw, c.MTU)
	if err != nil {
		return err
	}
	device, network, err := startRawNetstack(raw)
	if err != nil {
		return err
	}
	packets, err := newMRTTPackets(cache, c)
	if err != nil {
		device.Close()
		return err
	}
	defer packets.Close()
	socket, err := packets.attach(ctx, c)
	if err != nil {
		device.Close()
		return err
	}
	relayDone := make(chan struct{})
	go func() { packets.relay(ctx, device, socket); cancel(); close(relayDone) }()
	defer func() { cancel(); <-relayDone }()
	listener, err := net.Listen("tcp4", c.SOCKS)
	if err != nil {
		return err
	}
	defer listener.Close()
	go func() {
		select {
		case <-ctx.Done():
		case <-done:
		}
		cancel()
		listener.Close()
	}()
	parts := strings.Split(strings.TrimPrefix(raw, "RAWCONF:"), "|")
	address, err := netip.ParseAddr(parts[0])
	if err != nil {
		return err
	}
	fmt.Println("[MRTT 1.1] SOCKS bridge ready")
	err = mrttServeSOCKS(ctx, listener, network, address, strings.Split(parts[1], ","), c)
	if ctx.Err() != nil {
		return nil
	}
	return err
}
