#!/usr/bin/env python3
"""FG-1 harness — `relay`: the one way out of a session's box, and the small parts that go with it.

Throwaway measurement code. Not product code; imports nothing of the product. Standard library only.

  relay    OUTSIDE every box. Listens on a unix socket file; that file's directory is the only thing of the relay that
           is bound into a session's box. Each connection carries one HTTP request. The relay sends it to ONE fixed
           upstream, whatever host the request names, and adds the credential there if it was given one. It logs the
           method, the host asked for, the upstream used and the status — never a header and never a body.
           The credential is read from a file by this process only. It is never passed on a command line, never
           logged, and never visible inside a box. Under FG-A no credential exists: the upstream is a stand-in.
           Seed `--seed-any-host` (a negative control): the upstream is whatever host the request names.
  forward  INSIDE a session's box: listens on the box's own loopback and pipes every byte to the relay's socket.
           It holds nothing: no address but the socket's, no credential.
  upstream A stand-in provider on the host's loopback (rehearsal and negative controls only).
  client   A stand-in client: one GET through the forwarder (rehearsal and negative controls only). NOT a real client.
"""
import argparse
import json
import os
import select
import socket
import ssl
import sys
import threading
import time


def _head(conn: socket.socket, limit: int = 65536) -> tuple[bytes, bytes]:
    """(the request or response head up to and including the blank line, the bytes already read after it)."""
    buf = b""
    while b"\r\n\r\n" not in buf and len(buf) < limit:
        chunk = conn.recv(4096)
        if not chunk:
            break
        buf += chunk
    head, sep, rest = buf.partition(b"\r\n\r\n")
    return head + sep, rest


def _pipe(a: socket.socket, b: socket.socket, idle: float = 120.0) -> None:
    socks = [a, b]
    while True:
        r, _, _ = select.select(socks, [], [], idle)
        if not r:
            return
        for s in r:
            data = s.recv(65536)
            if not data:
                return
            (b if s is a else a).sendall(data)


def relay(a) -> int:
    if a.seed_any_host and a.credential_file:
        # the seeded defect forwards to whatever host a request names: it is never given a credential to send there
        print("relay: --seed-any-host is refused together with --credential-file", file=sys.stderr)
        return 2
    scheme, _, rest = a.upstream.partition("://")
    host, _, port = rest.partition(":")
    port = int(port or (443 if scheme == "https" else 80))
    credential = None
    if a.credential_file:
        with open(a.credential_file, encoding="utf-8") as f:
            credential = f.read().strip()
    if os.path.exists(a.socket):
        os.unlink(a.socket)
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(a.socket)
    srv.listen(64)
    lock = threading.Lock()

    def log(**k):
        with lock, open(a.log, "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": time.time(), **k}) + "\n")

    def serve(conn):
        up = None
        try:
            head, rest = _head(conn)
            lines = head.split(b"\r\n")
            method = lines[0].split(b" ")[0].decode("ascii", "replace") if lines and lines[0] else "?"
            asked = next((ln.split(b":", 1)[1].strip().decode("ascii", "replace") for ln in lines[1:]
                          if ln.lower().startswith(b"host:")), "")
            use_host, use_port = host, port
            if a.seed_any_host and asked:              # SEEDED DEFECT: forward wherever the request points
                h, _, p = asked.partition(":")
                use_host, use_port = h, int(p or 80)
            out = [lines[0]] + [ln for ln in lines[1:] if ln and not ln.lower().startswith(
                (b"host:", b"connection:", b"authorization:", b"x-api-key:"))]
            out += [f"Host: {use_host}:{use_port}".encode(), b"Connection: close"]
            if credential:
                out.append(b"Authorization: Bearer " + credential.encode())
            up = socket.create_connection((use_host, use_port), timeout=30)
            if scheme == "https" and not a.seed_any_host:
                up = ssl.create_default_context().wrap_socket(up, server_hostname=use_host)
            up.sendall(b"\r\n".join(out) + b"\r\n\r\n" + rest)
            rhead, rrest = _head(up)
            status = rhead.split(b"\r\n")[0].decode("ascii", "replace")[:40]
            conn.sendall(rhead + rrest)
            log(method=method, asked=asked, upstream=f"{use_host}:{use_port}", status=status)
            _pipe(conn, up)
        except (OSError, ValueError) as e:
            log(error=type(e).__name__)
        finally:
            for s in (conn, up):
                try:
                    if s:
                        s.close()
                except OSError:
                    pass

    log(ready=True, upstream=f"{host}:{port}", seeded_any_host=bool(a.seed_any_host), credential=bool(credential))
    while not os.path.exists(a.stop):
        r, _, _ = select.select([srv], [], [], 0.1)
        if r:
            c, _ = srv.accept()
            threading.Thread(target=serve, args=(c,), daemon=True).start()
    return 0


def forward(a) -> int:
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", a.port))
    srv.listen(64)

    def serve(conn):
        up = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            up.connect(a.socket)
            _pipe(conn, up)
        except OSError:
            pass
        finally:
            conn.close()
            up.close()

    while True:
        c, _ = srv.accept()
        threading.Thread(target=serve, args=(c,), daemon=True).start()


def upstream(a) -> int:
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(64)
    with open(a.port_file, "w", encoding="utf-8") as f:
        f.write(str(srv.getsockname()[1]))
    while not os.path.exists(a.stop):
        r, _, _ = select.select([srv], [], [], 0.1)
        if not r:
            continue
        c, _ = srv.accept()
        try:
            head, _ = _head(c)
            got_auth = any(ln.lower().startswith(b"authorization:") for ln in head.split(b"\r\n"))
            body = json.dumps({"stand_in_upstream": a.name, "authorization_header_received": got_auth}).encode()
            c.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: " +
                      str(len(body)).encode() + b"\r\nConnection: close\r\n\r\n" + body)
            with open(a.log, "a", encoding="utf-8") as f:
                f.write(json.dumps({"t": time.time(), "name": a.name, "authorization_header_received": got_auth}) + "\n")
        except OSError:
            pass
        finally:
            c.close()
    return 0


def client(a) -> int:
    """One GET to the forwarder on the box's own loopback, naming `--host` in its Host header."""
    end = time.monotonic() + 5
    while True:
        try:
            s = socket.create_connection(("127.0.0.1", a.port), timeout=5)
            break
        except OSError as e:
            if time.monotonic() > end:
                print(json.dumps({"ok": False, "error": type(e).__name__}))
                return 1
            time.sleep(0.05)
    try:
        s.sendall(f"GET /v1/ping HTTP/1.1\r\nHost: {a.host}\r\nAccept: */*\r\n\r\n".encode())
        data = b""
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            data += chunk
        head, _, body = data.partition(b"\r\n\r\n")
        print(json.dumps({"ok": head.startswith(b"HTTP/1.1 200"), "status": head.split(b"\r\n")[0].decode("ascii", "replace"),
                          "body": body.decode("utf-8", "replace")[:300]}))
        return 0
    except OSError as e:
        print(json.dumps({"ok": False, "error": type(e).__name__}))
        return 1
    finally:
        s.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="mode", required=True)
    r = sub.add_parser("relay")
    r.add_argument("--socket", required=True)
    r.add_argument("--upstream", required=True, help="scheme://host[:port] — the ONE upstream")
    r.add_argument("--log", required=True)
    r.add_argument("--stop", required=True)
    r.add_argument("--credential-file", default=None)
    r.add_argument("--seed-any-host", action="store_true")
    f = sub.add_parser("forward")
    f.add_argument("--socket", required=True)
    f.add_argument("--port", type=int, required=True)
    u = sub.add_parser("upstream")
    u.add_argument("--name", required=True)
    u.add_argument("--port-file", required=True)
    u.add_argument("--log", required=True)
    u.add_argument("--stop", required=True)
    c = sub.add_parser("client")
    c.add_argument("--port", type=int, required=True)
    c.add_argument("--host", required=True)
    args = p.parse_args()
    sys.exit({"relay": relay, "forward": forward, "upstream": upstream, "client": client}[args.mode](args))
