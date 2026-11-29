# Greg Westmoreland
# Task 2 - Part C3

import csv
import logging
import os
import re
import subprocess
import sys
import time
from datetime import datetime

import paramiko
import requests

# Keep paramiko's internal tracebacks out of the terminal output
logging.getLogger("paramiko").setLevel(logging.CRITICAL)

CSV_FILE = "network-devices.csv"
API_TOKEN  = os.environ.get("HELPDESK_API_TOKEN")
TICKET_URL = "http://helpdesk.d522.wgu.internal:5000/api/tickets"
ISSUE_TYPE = "Device Unavailable"
ROUTER_NAME = "ROUTER1"
LEASES_CMD = "/opt/vyatta/bin/vyatta-op-cmd-wrapper show dhcp server leases"
IPV4 = r"\d+\.\d+\.\d+\.\d+"
SCAN_INTERVAL = 60  # seconds to wait between scans

def read_devices(csv_path):
    with open(csv_path, newline="") as f:
        return list(csv.DictReader(f))

def get_dhcp_leases(router):
    leases = {}
    try:
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        client.connect(
            hostname=router["Device Address"],
            port=22,
            username=router["Username"],
            password=router["Password"],
            timeout=10,
            banner_timeout=10,
            auth_timeout=10,
            look_for_keys=False,
            allow_agent=False,
        )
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

def ping_device(ip):
    if not ip or ip in ("DHCP", "None"):
        return None
    result = subprocess.run(
        ["ping", "-c", "1", "-W", "2", ip],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return result.returncode == 0

def create_ticket(device, ip, timestamp):
    payload = {
        "title": f"Device Unavailable - {device['Device Name']}",
        "device_id": device["Device ID"],
        "device_name": device["Device Name"],
        "ip_address": ip,
        "issue_type": ISSUE_TYPE,
        "description": (
            f"Device '{device['Device Name']}' at {ip} "
            f"is not responding to ping. Ping check failed at {timestamp}."
        ),
        "timestamp": timestamp,
        "status": "open",
    }
    headers = {"Authorization": f"Bearer {API_TOKEN}"}
    response = requests.post(TICKET_URL, json=payload, headers=headers, timeout=10)
    return response

def scan_devices(devices, router, ticketed):
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    leases = get_dhcp_leases(router)

    print(f"\n[{timestamp}] Scanning {len(devices)} device(s) and creating tickets for any unavailable ones...\n")
    print(f"{'Device':<12}  {'IP':<18}  {'Ping':<8}  Ticket Result")
    print("  " + "-" * 60)

    for device in devices:
        name = device["Device Name"]
        ip = device["Device Address"]
        if ip == "DHCP":
            ip = leases.get(name.lower())

        if device["Device Address"] == "DHCP" and not ip:
            print(f"{name:<12} {'None':<18} {'UNKNOWN':<8} No DHCP lease found")
            continue

        up = ping_device(ip)

        if up is None:
            print(f"{name:<12} {str(ip):<18} {'UNKNOWN':<8} Skipped (no IP)")
            continue
        if up:
            print(f"{name:<12} {ip:<18} {'UP':<8} No ticket needed")
            ticketed.discard(name)
            continue
        if name in ticketed:
            print(f"{name:<12} {ip:<18} {'DOWN':<8} Ticket already created")
            continue

        try:
            resp = create_ticket(device, ip, timestamp)
            if resp.status_code in (200, 201):
                ticketed.add(name)
                print(f"{name:<12} {ip:<18} {'DOWN':<8} Ticket created: {resp.status_code}")
            else:
                print(f"{name:<12} {ip:<18} {'DOWN':<8} Ticket FAILED: {resp.status_code} {resp.text[:40]}")
        except Exception as e:
            print(f"{name:<12} {ip:<18} {'DOWN':<8} ERROR: {e}")

def main():
    if not API_TOKEN:
        print("HELPDESK_API_TOKEN is not set. Run: export HELPDESK_API_TOKEN='...'")
        sys.exit(1)

    script_dir = os.path.dirname(os.path.abspath(__file__))
    csv_path = os.path.join(script_dir, CSV_FILE)
    devices = read_devices(csv_path)
    router = next(d for d in devices if d["Device Name"] == ROUTER_NAME)
    ticketed = set()

    print(f"Monitoring started. Scanning every {SCAN_INTERVAL} seconds. Press Ctrl+C to stop.")
    try:
        while True:
            scan_devices(devices, router, ticketed)
            time.sleep(SCAN_INTERVAL)
    except KeyboardInterrupt:
        print("\nMonitoring stopped.")

if __name__ == "__main__":
    main()
