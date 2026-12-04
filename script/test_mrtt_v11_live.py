"""Run as root inside an otherwise empty Linux network namespace."""
import argparse
import base64
import hashlib
import http.server
import json
import os
from pathlib import Path
import signal
import socket
import ssl
import subprocess
import tempfile
import threading
import time

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--bin-dir", type=Path, required=True)
args = parser.parse_args()
bins = args.bin_dir.resolve()
payload = bytes(range(256)) * 4096
digest = hashlib.sha256(payload).hexdigest()
processes = []
http_servers = []
result = {}


def start(name, arguments, directory):
    log = (directory / (name + ".log")).open("w+")
    process = subprocess.Popen(arguments, cwd=directory, stdin=subprocess.PIPE,
                               stdout=log, stderr=log, start_new_session=True, text=True)
    processes.append((process, log))
    return process, log


def wait_port(address, process, seconds=8):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("fixture process exited")
        try:
            with socket.create_connection(address, timeout=0.2):
                return
        except OSError:
            time.sleep(0.1)
    raise TimeoutError("fixture listener unavailable")


class DataHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self):
        data = self.rfile.read(int(self.headers["Content-Length"]))
        body = hashlib.sha256(data).hexdigest().encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class BindingHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        secret = hashlib.sha256(b"mrtt-turn-binding\x00vk\x00fixture-password").digest()
        expected = "Bearer " + base64.urlsafe_b64encode(secret).decode().rstrip("=")
        if self.path != "/api/turn-binding" or self.headers.get("Authorization") != expected:
            self.send_error(403)
            return
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if request != {"provider": "vk", "peer": "127.0.0.1:56010"}:
            self.send_error(400)
            return
        body = json.dumps({"username": "fixture", "password": "fixture-password",
                           "urls": ["turn:127.0.0.1:18570"], "expires_at": int(time.time()) + 180}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


try:
    with tempfile.TemporaryDirectory(prefix="rawline-mrtt11-") as folder:
        folder = Path(folder)
        config = folder / "server"
        config.mkdir(mode=0o700)
        (config / "main.password").write_text("fixture-password")
        server, server_log = start("server", [str(bins / "mrtt-server"), "-listen", "127.0.0.1:56010",
            "-iface", "mrttfixture", "-tun-addr", "10.77.0.1/24", "-no-nat", "-no-web", "-config-dir", str(config),
            "-password-file", str(config / "main.password")], folder)
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline and not Path("/sys/class/net/mrttfixture").exists():
            time.sleep(0.1)
        assert Path("/sys/class/net/mrttfixture").exists(), "server TUN missing"
        web = http.server.ThreadingHTTPServer(("10.77.0.1", 18080), DataHandler)
        http_servers.append(web)
        threading.Thread(target=web.serve_forever, daemon=True).start()
        turn, _ = start("turn", [str(bins / "turn-fixture")], folder)
        wait_port(("127.0.0.1", 18570), turn)
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
            "-keyout", str(folder / "key.pem"), "-out", str(folder / "cert.pem"), "-subj", "/CN=rawline-fixture"],
            check=True, capture_output=True)
        certificate = ssl.PEM_cert_to_DER_cert((folder / "cert.pem").read_text())
        pin = "sha256/" + base64.b64encode(hashlib.sha256(certificate).digest()).decode()
        binding = http.server.ThreadingHTTPServer(("127.0.0.1", 56012), BindingHandler)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(folder / "cert.pem", folder / "key.pem")
        binding.socket = tls.wrap_socket(binding.socket, server_side=True)
        http_servers.append(binding)
        threading.Thread(target=binding.serve_forever, daemon=True).start()
        (folder / "dns.key").write_text("0123456789abcdef0123456789abcdef")
        (folder / "mdtt.toml").write_text('''DOMAIN = ["t.fixture.test"]
PROTOCOL_TYPE = "TCP"
FORWARD_IP = "127.0.0.1"
FORWARD_PORT = 56012
UDP_HOST = "198.18.0.1"
UDP_PORT = 53
DATA_ENCRYPTION_METHOD = 5
ENCRYPTION_KEY_FILE = "dns.key"
LOG_LEVEL = "WARN"
''')
        mdtt, _ = start("mdtt-server", [str(bins / "mdtt-server"), "-config", str(folder / "mdtt.toml"), "-nowait"], folder)
        for index, mode in enumerate(("dtls", "wrap")):
            proxy_port = 19080 + index
            bridge_config = {"mrtt_version": "1.1", "peer": "127.0.0.1:56010", "password": "fixture-password",
                "device_id": "fixture-" + mode, "transport": "vk", "workers": 1, "turn_transport": "tcp_tls",
                "srtp_mode": mode, "mtu": 1280, "listen": "127.0.0.1:" + str(19180 + index),
                "socks": "127.0.0.1:" + str(proxy_port), "socks_user": "fixture", "socks_pass": "fixture-password",
                "dns_resolvers": ["198.18.0.1"], "server_access": {"pin": pin, "dns": "t.fixture.test",
                    "dk": "0123456789abcdef0123456789abcdef"}}
            path = folder / (mode + ".json")
            path.write_text(json.dumps(bridge_config))
            client, client_log = start(mode, [str(bins / "qwdtt"), "-mrtt-config", str(path)], folder)
            try:
                wait_port(("127.0.0.1", proxy_port), client, 100)
                proxy = "socks5h://127.0.0.1:" + str(proxy_port)
                download = subprocess.run(["curl", "--noproxy", "", "--fail", "--silent", "--show-error", "--max-time", "20",
                    "--proxy", proxy, "--proxy-user", "fixture:fixture-password", "http://10.77.0.1:18080/data"],
                    capture_output=True, check=True, timeout=25).stdout
                assert hashlib.sha256(download).hexdigest() == digest, "download corrupted"
                upload = subprocess.run(["curl", "--noproxy", "", "--fail", "--silent", "--show-error", "--max-time", "20",
                    "--proxy", proxy, "--proxy-user", "fixture:fixture-password", "--data-binary", "@-", "http://10.77.0.1:18080/upload"],
                    input=payload, capture_output=True, check=True, timeout=25).stdout.decode()
                assert upload == digest, "upload corrupted"
                with socket.create_connection(("127.0.0.1", proxy_port), timeout=2) as sock:
                    sock.sendall(b"\x05\x01\x00")
                    assert sock.recv(2) == b"\x05\xff", "unauthenticated SOCKS was accepted"
                client.stdin.write("STOP\n")
                client.stdin.flush()
                client.wait(timeout=9)
                assert client.returncode == 0, "bridge shutdown failed"
                result[mode] = {"download_bytes": len(download), "upload_bytes": len(payload), "sha256": digest,
                    "mdtt_pinned_tls": True, "socks_auth": True, "graceful_stop": True}
            except Exception:
                client_log.flush()
                client_log.seek(0)
                print(client_log.read()[-4000:])
                server_log.flush()
                server_log.seek(0)
                print(server_log.read()[-4000:])
                raise
        print(json.dumps(result, indent=2))
finally:
    for server in http_servers:
        server.shutdown()
    for process, log in reversed(processes):
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=6)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=2)
        log.close()
