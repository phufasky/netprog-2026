"""
server.py - Real-time game server (hybrid TCP control + TCP/UDP state relay).

* TCP port 7000 : every client connects here first and sends JOIN.
                  The server answers WELCOME with a player id.
                  In "tcp" mode the client then also sends its STATE packets on this
                  connection and the server relays them to all other TCP players.
* UDP port 7001 : in "udp" (hybrid) mode the client sends STATE datagrams here.
                  The server learns each player's UDP address from its first datagram
                  and relays (broadcasts) every update to all other UDP players.

Usage:  python3 server.py [--host 0.0.0.0]
"""

import argparse
import socket
import threading
import time

from protocol import (MSG_JOIN, MSG_LEAVE, MSG_WELCOME, TCP_PORT, UDP_PORT,
                      pack_control, recv_frame, send_frame, unpack_control,
                      unpack_state)

lock = threading.Lock()
tcp_players = {}      # player_id -> (conn, send_lock)   players using TCP for state
udp_players = {}      # player_id -> (ip, port)          players using UDP for state
next_id = [1]
stats = {"tcp_relayed": 0, "udp_relayed": 0, "bad_packets": 0}


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


# ---------------- TCP: control + TCP-mode state ----------------

def relay_tcp(sender_id, payload):
    """Send a STATE frame to every other TCP player."""
    with lock:
        targets = [(pid, c) for pid, c in tcp_players.items() if pid != sender_id]
    for pid, (conn, send_lock) in targets:
        try:
            with send_lock:
                send_frame(conn, payload)
            stats["tcp_relayed"] += 1
        except OSError:
            pass  # that player's own handler thread will clean it up


def handle_client(conn, addr):
    player_id = None
    send_lock = threading.Lock()
    conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)  # no Nagle delay for small packets
    conn.settimeout(30)  # drop players that go silent
    try:
        # First frame must be JOIN
        msg_type, body = unpack_control(recv_frame(conn))
        if msg_type != MSG_JOIN:
            log(f"{addr} sent no JOIN, closing")
            return
        mode = body.get("mode", "udp")
        with lock:
            player_id = next_id[0]
            next_id[0] += 1
            if mode == "tcp":
                tcp_players[player_id] = (conn, send_lock)
        with send_lock:
            send_frame(conn, pack_control(MSG_WELCOME, {"player_id": player_id,
                                                        "udp_port": UDP_PORT}))
        log(f"Player {player_id} '{body.get('name')}' joined from {addr} (state over {mode.upper()})")

        while True:
            payload = recv_frame(conn)
            if payload[0] == MSG_LEAVE:
                break
            if unpack_state(payload) is None:
                stats["bad_packets"] += 1
                continue
            relay_tcp(player_id, payload)
    except (ConnectionError, ConnectionResetError, socket.timeout, ValueError) as e:
        log(f"Player {player_id} {addr} dropped: {e.__class__.__name__}")
    finally:
        with lock:
            tcp_players.pop(player_id, None)
            udp_players.pop(player_id, None)
        conn.close()
        log(f"Player {player_id} left")


def tcp_loop(host):
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((host, TCP_PORT))
    srv.listen(16)
    log(f"TCP control listening on {host}:{TCP_PORT}")
    while True:
        conn, addr = srv.accept()
        threading.Thread(target=handle_client, args=(conn, addr), daemon=True).start()


# ---------------- UDP: hybrid-mode state ----------------

def udp_loop(host):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((host, UDP_PORT))
    log(f"UDP state listening on {host}:{UDP_PORT}")
    while True:
        data, addr = sock.recvfrom(1024)
        state = unpack_state(data)
        if state is None:
            stats["bad_packets"] += 1
            continue
        pid = state[0]
        with lock:
            if udp_players.get(pid) != addr:
                udp_players[pid] = addr
                log(f"Player {pid} UDP address is {addr}")
            targets = [a for p, a in udp_players.items() if p != pid]
        for a in targets:
            sock.sendto(data, a)   # fire-and-forget: no error if the packet is lost
            stats["udp_relayed"] += 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    args = ap.parse_args()

    threading.Thread(target=udp_loop, args=(args.host,), daemon=True).start()
    threading.Thread(target=tcp_loop, args=(args.host,), daemon=True).start()
    try:
        while True:
            time.sleep(5)
            with lock:
                n = len(tcp_players) + len(udp_players)
            log(f"players={n} relayed tcp={stats['tcp_relayed']} udp={stats['udp_relayed']} "
                f"bad={stats['bad_packets']}")
    except KeyboardInterrupt:
        log("Server shutting down. Goodbye!")


if __name__ == "__main__":
    main()
