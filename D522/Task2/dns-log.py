# Greg Westmoreland
# Task 2 - C5

import csv
import logging
import os
import re
import time
from datetime import datetime

import paramiko

# Keep paramiko's internal tracebacks out of the terminal output
logging.getLogger("paramiko").setLevel(logging.CRITICAL)

CSV_FILE  = "network-devices.csv"
LOG_FILE  = "dns_health.log"
APPROVED_DNS = ("10.10.10.10", "10.10.10.20")
DNS_SERVICE  = "named"
ROUTER_NAME = "ROUTER1"
NO_CHANGES = ("SMTP", "ROUTER1")
LEASES_CMD = "/opt/vyatta/bin/vyatta-op-cmd-wrapper show dhcp server leases"
DNS_CMD = "grep '^nameserver' /etc/resolv.conf; resolvectl status 2>/dev/null | grep -E '^ *DNS Servers:'"
IPV4 = r"\d+\.\d+\.\d+\.\d+"
SCAN_INTERVAL = 60  # seconds to wait between scans

def read_devices(csv_path):
    with open(csv_path, newline="") as f:
        return list(csv.DictReader(f))

def open_ssh(ip, username, password):
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(
        hostname=ip,
        port=22,
        username=username,
        password=password,
        timeout=15,
        banner_timeout=15,
        auth_timeout=15,
        look_for_keys=False,
        allow_agent=False,
    )
    return client

def get_dhcp_leases(router):
    leases = {}
    try:
        client = open_ssh(router["Device Address"], router["Username"], router["Password"])
        _, stdout, _ = client.exec_command(LEASES_CMD)
        output = stdout.read().decode().strip()
        client.close()
    except Exception as e:
        print(f"[WARNING] Could not read DHCP leases from {router['Device Name']}: {type(e).__name__}")
        return leases

    for line in output.splitlines():
        parts = line.split()
        if parts and re.fullmatch(IPV4, parts[0]):
            leases[parts[-2].lower()] = parts[0]
    return leases

def check_device_dns(ip, device):
    client = open_ssh(ip, device["Username"], device["Password"])
    _, stdout, _ = client.exec_command(DNS_CMD)
    output = stdout.read().decode()

    servers = []
    for address in re.findall(IPV4, output):
        if not address.startswith("127.") and address not in servers:
            servers.append(address)

    dns_service_ok = None
    if device["Device Name"].startswith("DNS"):
        _, stdout, _ = client.exec_command(f"systemctl is-active {DNS_SERVICE}")
        dns_service_ok = (stdout.read().decode().strip() == "active")

    client.close()
    return servers, dns_service_ok

def dns_is_correct(servers):
    return bool(servers) and all(server in APPROVED_DNS for server in servers)

def write_log(log_path, entry):
    with open(log_path, "a") as f:
        f.write(entry + "\n")

def scan_devices(devices, router, log_path):
    targets = [
        d for d in devices
        if d["OS"] == "Ubuntu"
        and d["Username"] != "none"
        and d["Device Name"] not in NO_CHANGES
    ]
    leases = get_dhcp_leases(router)
    scan_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    print(f"\n[{scan_time}] Checking DNS health on {len(targets)} device(s)...\n")
    print(f"  {'Device':<12} {'IP':<18} {'DNS OK':<8} {'Svc OK':<8} Log Entry")
    print("  " + "-" * 70)

    for device in targets:
        name = device["Device Name"]
        ip   = device["Device Address"]
        if ip == "DHCP":
            ip = leases.get(name.lower())
            if not ip:
                print(f"  {name:<12} {'None':<18} {'N/A':<8} {'N/A':<8} NOT logged (no DHCP lease)")
                continue

        now  = datetime.now()
        date = now.strftime("%Y-%m-%d")
        time_of_day = now.strftime("%H:%M:%S")

        try:
            servers, svc_ok = check_device_dns(ip, device)
            dns_ok = dns_is_correct(servers)
            current_dns = ", ".join(servers) or "none"

            dns_label = "OK" if dns_ok else "ALTERED"
            svc_label = "OK" if svc_ok else ("DOWN" if svc_ok is False else "N/A")

            if dns_ok and svc_ok is not False:
                log_entry = (
                    f"Date: {date} | Time: {time_of_day} | Device: {name:<8} | IP: {ip:<15} | "
                    f"DNS: {current_dns} (correct) | Service: {svc_label} | Status: HEALTHY"
                )
                write_log(log_path, log_entry)
                print(f"  {name:<12} {ip:<18} {dns_label:<8} {svc_label:<8} Logged")
            else:
                print(f"  {name:<12} {ip:<18} {dns_label:<8} {svc_label:<8} NOT logged (issue detected: {current_dns})")

        except Exception as e:
            print(f"  {name:<12} {ip:<18} {'ERROR':<8} {'N/A':<8} {type(e).__name__}")

    print(f"\nLog file: {log_path}")

def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    csv_path   = os.path.join(script_dir, CSV_FILE)
    log_path   = os.path.join(script_dir, LOG_FILE)
    devices    = read_devices(csv_path)
    router = next(d for d in devices if d["Device Name"] == ROUTER_NAME)

    print(f"Monitoring started. Scanning every {SCAN_INTERVAL} seconds. Press Ctrl+C to stop.")
    try:
        while True:
            scan_devices(devices, router, log_path)
            time.sleep(SCAN_INTERVAL)
    except KeyboardInterrupt:
        print("\nMonitoring stopped.")

if __name__ == "__main__":
    main()
