# Greg Westmoreland
# Task 2 - Part C4

import csv
import logging
import os
import re
import smtplib
import sys
import time
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import paramiko
import requests

# Keep paramiko's internal tracebacks out of the terminal output
logging.getLogger("paramiko").setLevel(logging.CRITICAL)

CSV_FILE = "network-devices.csv"
EXPECTED_DNS = "10.10.10.10"
FALLBACK_DNS = "10.10.10.20"
SEARCH_DOMAIN = "company.local"
RESOLV_CONTENT = (
    f"#Managed by Network Monitoring System\n"
    f"search {SEARCH_DOMAIN}\n"
    f"nameserver {EXPECTED_DNS}\n"
    f"nameserver {FALLBACK_DNS}\n"
)
SMTP_HOST = "10.10.10.100"
SMTP_PORT = 1025
FROM_ADDR = "nms@my-company.local"
TO_ADDR = "admin@my-company.local"
API_TOKEN  = os.environ.get("HELPDESK_API_TOKEN")
TICKET_URL = "http://helpdesk.d522.wgu.internal:5000/api/tickets"
ROUTER_NAME = "ROUTER1"
NO_CHANGES = ("SMTP", "ROUTER1")
LEASES_CMD = "/opt/vyatta/bin/vyatta-op-cmd-wrapper show dhcp server leases"
IPV4 = r"\d+\.\d+\.\d+\.\d+"
SCAN_INTERVAL = 60  # seconds to wait between scans
APPROVED_DNS = ("10.10.10.10", "10.10.10.20")
DNS_CMD = "grep '^nameserver' /etc/resolv.conf; resolvectl status 2>/dev/null | grep -E '^ *DNS Servers:'"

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

def get_current_dns(ip, device):
    client = open_ssh(ip, device["Username"], device["Password"])
    _, stdout, _ = client.exec_command(DNS_CMD)
    output = stdout.read().decode()
    client.close()

    servers = []
    for address in re.findall(IPV4, output):
        if not address.startswith("127.") and address not in servers:
            servers.append(address)
    return servers

def dns_is_correct(servers):
    return bool(servers) and all(server in APPROVED_DNS for server in servers)

def correct_dns(ip, device):
    client = open_ssh(ip, device["Username"], device["Password"])
    escaped = RESOLV_CONTENT.replace("'", "'\\''")
    _, stdout, _ = client.exec_command(f"echo '{escaped}' | sudo tee /etc/resolv.conf > /dev/null")
    stdout.channel.recv_exit_status()
    client.close()

def send_email(subject, body):
    msg = MIMEMultipart()
    msg["From"] = FROM_ADDR
    msg["To"] = TO_ADDR
    msg["Subject"] = subject
    msg.attach(MIMEText(body, "plain"))
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=10) as server:
        server.sendmail(FROM_ADDR, [TO_ADDR], msg.as_string())

def send_altered_email(name, ip, current_dns, timestamp):
    subject = f"DNS Configuration Alert: {name} ({ip})"
    body = f"""Dear Network Administrator,

    This is an automated alert that the DNS configuration for the following device has been altered from the expected settings:

        Device Name: {name}
        IP Address: {ip}
        Detected DNS Setting: {current_dns}
        Expected DNS Setting: {EXPECTED_DNS}
        Time Detected: {timestamp}

    The system will attempt to automatically correct this configuration.

    Best regards,
    Network Monitoring System"""
    send_email(subject, body)

def send_corrected_email(name, ip, timestamp):
    subject = f"DNS Configuration Corrected: {name} ({ip})"
    body = f"""Dear Network Administrator,

    The DNS configuration issue previously detected on the following device has been automatically corrected:

        Device Name: {name}
        IP Address: {ip}
        Corrected DNS Setting: {EXPECTED_DNS}
        Time Corrected: {timestamp}

    No further action is required at this time.

    Best regards,
    Network Monitoring System"""
    send_email(subject, body)

def create_ticket(device, ip, current_dns, timestamp):
    payload = {
        "title": f"DNS Configuration Altered - {device['Device Name']}",
        "device_id": device["Device ID"],
        "device_name": device["Device Name"],
        "ip_address": ip,
        "issue_type": "DNS Configuration Altered",
        "description": (
            f"DNS setting on '{device['Device Name']}' at {ip} was altered. "
            f"Detected: {current_dns} | Expected: {EXPECTED_DNS}. "
            f"Detected at {timestamp}."
        ),
        "timestamp": timestamp,
        "status": "open",
    }
    headers = {"Authorization": f"Bearer {API_TOKEN}"}
    return requests.post(TICKET_URL, json=payload, headers=headers, timeout=10)

def update_ticket(ticket_id):
    payload = {"status": "resolved"}
    headers = {"Authorization": f"Bearer {API_TOKEN}"}
    return requests.patch(f"{TICKET_URL}/{ticket_id}", json=payload, headers=headers, timeout=10)

def open_ticket(device, ip, current_dns, timestamp):
    try:
        resp = create_ticket(device, ip, current_dns, timestamp)
        if resp.status_code in (200, 201):
            data = resp.json()
            ticket_id = data.get("id") or data.get("ticket_id")
            print(f"  [TICKET] Created (ID: {ticket_id})")
            return ticket_id
        print(f"  [TICKET] Creation failed: {resp.status_code} {resp.text[:60]}")
    except Exception as e:
        print(f"  [TICKET] Error: {e}")
    return None

def resolve_ticket(ticket_id):
    if not ticket_id:
        print("  [TICKET] No ticket ID to update.")
        return
    try:
        resp = update_ticket(ticket_id)
        if resp.status_code in (200, 204):
            print(f"  [TICKET] Ticket {ticket_id} updated to resolved.")
        else:
            print(f"  [TICKET] Update failed: {resp.status_code} {resp.text[:60]}")
    except Exception as e:
        print(f"  [TICKET] Update error: {e}")

def scan_devices(devices, router, alerted):
    targets = [
        d for d in devices
        if d["OS"] == "Ubuntu"
        and d["Username"] != "none"
        and d["Device Name"] not in NO_CHANGES
    ]
    leases = get_dhcp_leases(router)
    scan_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    print(f"\n[{scan_time}] Monitoring DNS settings on {len(targets)} device(s)...\n")

    for device in targets:
        name = device["Device Name"]
        ip = device["Device Address"]
        if ip == "DHCP":
            ip = leases.get(name.lower())
            if not ip:
                print(f"--- {name} (no DHCP lease) ---")
                print("  [SKIP] No DHCP lease found.\n")
                continue

        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        print(f"--- {name} ({ip}) ---")
        try:
            servers = get_current_dns(ip, device)
            current_dns = ", ".join(servers) or "none"
            print(f"  Current DNS : {current_dns}")
            print(f"  Expected DNS: {', '.join(APPROVED_DNS)}")

            if dns_is_correct(servers):
                print("  [OK] DNS setting is correct. No action needed.")
                alerted.pop(name, None)
                print()
                continue

            print("  [ALERT] DNS mismatch detected!")
            if name not in alerted:
                send_altered_email(name, ip, current_dns, timestamp)
                print("  [EMAIL] DNS Altered Notification sent.")
                alerted[name] = open_ticket(device, ip, current_dns, timestamp)

            correct_dns(ip, device)
            if not dns_is_correct(get_current_dns(ip, device)):
                print("  [WARNING] DNS was not corrected. Will retry on the next scan.\n")
                continue
            print(f"  [FIX] DNS corrected to {EXPECTED_DNS}.")

            corrected_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            send_corrected_email(name, ip, corrected_ts)
            print("  [EMAIL] DNS Corrected Notification sent.")
            resolve_ticket(alerted.pop(name))

        except Exception as e:
            print(f"  [ERROR] {e}")
        print()

def main():
    if not API_TOKEN:
        print("HELPDESK_API_TOKEN is not set. Run: export HELPDESK_API_TOKEN='...'")
        sys.exit(1)

    script_dir = os.path.dirname(os.path.abspath(__file__))
    csv_path = os.path.join(script_dir, CSV_FILE)
    devices = read_devices(csv_path)
    router = next(d for d in devices if d["Device Name"] == ROUTER_NAME)
    alerted = {}  # device name -> ticket ID for DNS problems not yet fixed

    print(f"Monitoring started. Scanning every {SCAN_INTERVAL} seconds. Press Ctrl+C to stop.")
    try:
        while True:
            scan_devices(devices, router, alerted)
            time.sleep(SCAN_INTERVAL)
    except KeyboardInterrupt:
        print("\nMonitoring stopped.")

if __name__ == "__main__":
    main()
