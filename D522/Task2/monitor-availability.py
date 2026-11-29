# Greg Westmoreland
# Task 2 - Part C2

import csv
import logging
import os
import re
import subprocess
import smtplib
import time
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import paramiko

# Keep paramiko's internal tracebacks out of the terminal output
logging.getLogger("paramiko").setLevel(logging.CRITICAL)

CSV_FILE = "network-devices.csv"
SMTP_HOST = "10.10.10.100"
SMTP_PORT = 1025
FROM_ADDR = "nms@my-company.local"
TO_ADDR = "admin@my-company.local"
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

def send_unavailable_email(device_name, ip_address, timestamp):
    subject = f"Network Device Unavailable: {device_name} ({ip_address})"
    body = f"""Dear Network Administrator,

    This is an automated notification that the following network device is currently unavailable:

        Device Name: {device_name}
        IP Address: {ip_address}
        Last Checked: {timestamp}

    Please investigate this issue at your earliest convenience.

    Best regards,
    Network Monitoring System"""

    msg = MIMEMultipart()
    msg["From"] = FROM_ADDR
    msg["To"]  = TO_ADDR
    msg["Subject"] = subject
    msg.attach(MIMEText(body, "plain"))

    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=10) as server:
        server.sendmail(FROM_ADDR, [TO_ADDR], msg.as_string())

def scan_devices(devices, router, alerted):
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    leases = get_dhcp_leases(router)

    print(f"\n[{timestamp}] Checking availability of {len(devices)} device(s)...\n")
    print(f"{'Device':<12} {'IP':<18} Status")
    print("  " + "-" * 44)

    for device in devices:
        name = device["Device Name"]
        ip = device["Device Address"]
        if ip == "DHCP":
            ip = leases.get(name.lower())

        if device["Device Address"] == "DHCP" and not ip:
            print(f"{name:<12} {'None':<18} NO DHCP LEASE FOUND")
            continue

        up = ping_device(ip)

        if up is None:
            status = "UNKNOWN (No IP)"
        elif up:
            status = "UP"
            alerted.discard(name)
        elif name in alerted:
            status = "DOWN  → Already alerted"
        else:
            status = "DOWN"
            try:
                send_unavailable_email(name, ip, timestamp)
                alerted.add(name)
                status += "  → Alert email sent"
            except Exception as e:
                status += f"  → Email ERROR: {e}"

        print(f"{name:<12} {str(ip):<18} {status}")

def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    csv_path = os.path.join(script_dir, CSV_FILE)
    devices = read_devices(csv_path)
    router = next(d for d in devices if d["Device Name"] == ROUTER_NAME)
    alerted = set()

    print(f"Monitoring started. Scanning every {SCAN_INTERVAL} seconds. Press Ctrl+C to stop.")
    try:
        while True:
            scan_devices(devices, router, alerted)
            time.sleep(SCAN_INTERVAL)
    except KeyboardInterrupt:
        print("\nMonitoring stopped.")

if __name__ == "__main__":
    main()
