# Greg Westmoreland
# Task 1 - B2

import csv
import logging
import os
import re
import socket
import subprocess
import time
import paramiko

# Keep paramiko's internal tracebacks out of the terminal output
logging.getLogger("paramiko").setLevel(logging.CRITICAL)

CSV_FILE = "network-device-list.csv"
AFFECTED_FILE = "affected-devices.csv"
STATUS_FILE = "device-status.csv"
APPROVED_DNS = ("10.10.10.10", "10.10.10.20")
ROUTER_NAME = "ROUTER1"
LEASES_CMD = "/opt/vyatta/bin/vyatta-op-cmd-wrapper show dhcp server leases"
NO_CHANGES = ("SMTP", "ROUTER1")
VYOS_DNS_CMD = "/opt/vyatta/bin/vyatta-op-cmd-wrapper show configuration commands | grep -o \"name-server '[0-9.]*'\""
IPV4 = r"\d+\.\d+\.\d+\.\d+"

def read_devices(csv_path):
    with open(csv_path, newline="") as f:
        return list(csv.DictReader(f))

def save_status(path, rows):
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["Device ID", "Device Name", "Device Address", "Ping Status", "DNS Servers", "DNS Status"])
        writer.writerows(rows)

def save_affected(path, affected):
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["Device Name", "Device Address"])
        writer.writerows(affected)

def open_ssh(ip, username, password):
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(
        hostname=ip,
        port=22,
        username=username,
        password=password,
        timeout=10,
        banner_timeout=10,
        auth_timeout=10,
        look_for_keys=False,
        allow_agent=False,
    )
    return client

def run_command(client, command):
    _, stdout, _ = client.exec_command(command)
    return stdout.read().decode().strip()

def get_dhcp_leases(router):
    leases = {}
    try:
        client = open_ssh(router["Device Address"], router["Username"], router["Password"])
        output = run_command(client, LEASES_CMD)
        client.close()
    except Exception as e:
        print(f"[WARNING] Could not read DHCP leases from {router['Device Name']}: {type(e).__name__}")
        return leases

    for line in output.splitlines():
        parts = line.split()
        if parts and re.fullmatch(IPV4, parts[0]):
            leases[parts[-2].lower()] = parts[0]
    return leases

def ping_device(ip):
    if not ip or ip in ("DHCP", "None"):
        return None
    result = subprocess.run(
        ["ping", "-c", "1", "-W", "2", ip],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return result.returncode == 0

def get_dns_servers(ip, username, password, os_type):
    try:
        client = open_ssh(ip, username, password)
    except Exception as e:
        return None, f"SSH failed ({type(e).__name__})"

    if os_type == "VyOS":
        output = run_command(client, VYOS_DNS_CMD)
    else:
        output = run_command(client, "resolvectl status 2>/dev/null | grep -E '^ *DNS Servers:'")
        if not output:
            output = run_command(client, "grep '^nameserver' /etc/resolv.conf")
    client.close()

    servers = []
    for address in re.findall(IPV4, output):
        if not address.startswith("127.") and address not in servers:
            servers.append(address)
    return servers, None

def get_container_dns(name):
    # SMTP is a Docker container with no SSH, so read its resolv.conf through docker
    try:
        found = subprocess.run(
            ["docker", "ps", "--filter", f"name=GNS3.{name}", "--format", "{{.ID}}"],
            capture_output=True, text=True, timeout=10,
        )
        container_id = found.stdout.split()[0] if found.stdout.split() else None
        if not container_id:
            return None, "CONTAINER NOT FOUND"
        result = subprocess.run(
            ["docker", "exec", container_id, "cat", "/etc/resolv.conf"],
            capture_output=True, text=True, timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None, "DOCKER UNAVAILABLE"

    servers = []
    for line in result.stdout.splitlines():
        if line.strip().startswith("nameserver"):
            for address in re.findall(IPV4, line):
                if not address.startswith("127.") and address not in servers:
                    servers.append(address)
    return servers, None

def classify_dns(servers):
    if not servers:
        return "NONE SET"
    if all(server in APPROVED_DNS for server in servers):
        return "OK"
    return "ROGUE"

def tcp_port_open(host, port, timeout=3):
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except (OSError, ValueError):
        return False

def console_port_open(port):
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=3):
            return True
    except (OSError, ValueError):
        return False

def read_console_output(sock, wait_for, timeout):
    data = b""
    sock.settimeout(1)
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            chunk = sock.recv(4096)
        except socket.timeout:
            chunk = b""
        except OSError:
            break
        data += chunk
        if wait_for in data.decode(errors="ignore"):
            break
    return data.decode(errors="ignore")

def get_switch_dns(name, port):
    prompt = f"{name}:/#"
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=3) as sock:
            sock.sendall(b"\r\n")
            read_console_output(sock, prompt, 8)
            sock.sendall(b"cat /etc/resolv.conf\r\n")
            output = read_console_output(sock, prompt, 8)
    except (OSError, ValueError):
        return None, "CONSOLE UNAVAILABLE"

    if prompt not in output and "cat /etc/resolv.conf" not in output:
        return None, "NO CONSOLE PROMPT"

    servers = []
    for line in output.splitlines():
        if line.strip().startswith("nameserver"):
            for address in re.findall(IPV4, line):
                if not address.startswith("127.") and address not in servers:
                    servers.append(address)
    return servers, None

def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    csv_path = os.path.join(script_dir, CSV_FILE)
    devices = read_devices(csv_path)

    router = next(d for d in devices if d["Device Name"] == ROUTER_NAME)
    leases = get_dhcp_leases(router)

    print(f"Approved DNS servers: {', '.join(APPROVED_DNS)}\n")
    print(f"{'Device':<10} {'IP':<16} {'Ping':<13} {'DNS Servers':<28} {'DNS Status'}")
    print("=" * 84)

    rogue_devices = []
    status_rows = []

    for dev in devices:
        name = dev["Device Name"]
        ip = dev["Device Address"]
        if ip == "DHCP":
            ip = leases.get(name.lower())

        up = ping_device(ip)
        if up is None:
            ping_status = "N/A"
        elif up:
            ping_status = "UP"
        else:
            ping_status = "DOWN"

        if dev["Device Address"] == "DHCP" and not ip:
            dns_text, dns_status = "N/A", "NO LEASE FOUND"
        elif up is None:
            if console_port_open(dev["Access Port"]):
                ping_status = "CONSOLE UP"
                servers, error = get_switch_dns(name, dev["Access Port"])
                if error:
                    dns_text, dns_status = "N/A", error
                else:
                    dns_text = ", ".join(servers) if servers else "none configured"
                    dns_status = classify_dns(servers)
            else:
                ping_status = "CONSOLE DOWN"
                dns_text, dns_status = "N/A", "CONSOLE UNAVAILABLE"
        elif dev["Username"] == "none":
            dns_text, dns_status = "N/A", "NO LOGIN"
        elif not up:
            dns_text, dns_status = "N/A", "HOST NOT REACHABLE"
        else:
            servers, error = get_dns_servers(ip, dev["Username"], dev["Password"], dev["OS"])
            if error:
                servers, error = get_container_dns(name)
            if error:
                ssh_open = tcp_port_open(ip, 22)
                smtp_open = tcp_port_open(ip, 1025)
                dns_text = "N/A"
                dns_status = (
                    f"NO SSH (22 {'open' if ssh_open else 'closed'}); "
                    f"SMTP 1025 {'open' if smtp_open else 'closed'}"
                )
            else:
                dns_text = ", ".join(servers) if servers else "none configured"
                dns_status = classify_dns(servers)
                if dns_status == "ROGUE" and name not in NO_CHANGES:
                    rogue_devices.append((name, ip))

        print(f"{name:<10} {str(ip or 'None'):<16} {ping_status:<13} {dns_text:<28} {dns_status}")
        status_rows.append([dev["Device ID"], name, str(ip or "None"), ping_status, dns_text, dns_status])

    print("=" * 84)
    if rogue_devices:
        names = ", ".join(name for name, _ in rogue_devices)
        print(f"Devices using an unapproved DNS server: {names}")
    else:
        print("No devices are using an unapproved DNS server.")

    save_status(os.path.join(script_dir, STATUS_FILE), status_rows)
    save_affected(os.path.join(script_dir, AFFECTED_FILE), rogue_devices)
    print(f"Affected device list saved to {AFFECTED_FILE}")

if __name__ == "__main__":
    main()
