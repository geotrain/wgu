# Greg Westmoreland
# Task 1 - C2

import csv
import os
import subprocess
import sys
import requests
from datetime import datetime

CSV_FILE = "network-device-list.csv"
AFFECTED_FILE = "affected-devices.csv"
TICKET_URL = "http://helpdesk.d522.wgu.internal:5000/api/tickets"
API_TOKEN = os.environ.get("HELPDESK_API_TOKEN")
ISSUE_TYPE = "DNS Compromise"
ISSUE_SERVICE = "DNS"

def read_devices(csv_path):
    with open(csv_path, newline="") as f:
        return list(csv.DictReader(f))

def get_device_status(ip):
    result = subprocess.run(
        ["ping", "-c", "1", "-W", "2", ip],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return "UP" if result.returncode == 0 else "DOWN"

def create_ticket(device):
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    # The API only stores title, description and status, so the device details go in the text
    payload = {
        "title": f"{ISSUE_TYPE} - {device['Device Name']} ({device['Device Status']})",
        "description": (
            f"Issue Type: {ISSUE_TYPE}\n"
            f"Service: {ISSUE_SERVICE}\n"
            f"Device ID: {device['Device ID']}\n"
            f"Device Name: {device['Device Name']}\n"
            f"IP Address: {device['Device Address']}\n"
            f"Device Status: {device['Device Status']}\n"
            f"Detected: {timestamp}\n"
            f"Unauthorized DNS configuration has been detected. Immediate remediation required. "
            f"Please contact CISO and Incident Response Team."
        ),
        "status": "open",
    }

    headers = {"Authorization": f"Bearer {API_TOKEN}"}
    response = requests.post(TICKET_URL, json=payload, headers=headers, timeout=10)
    return response

def main():
    if not API_TOKEN:
        print("[ERROR] Set the HELPDESK_API_TOKEN environment variable before running this script.")
        sys.exit(1)

    script_dir = os.path.dirname(os.path.abspath(__file__))
    affected_path = os.path.join(script_dir, AFFECTED_FILE)
    if not os.path.exists(affected_path):
        print(f"[ERROR] {AFFECTED_FILE} not found. Run check-devices.py first.")
        sys.exit(1)

    # The affected file has only name and IP, so take each device's ID from the device list
    ids = {d["Device Name"]: d["Device ID"] for d in read_devices(os.path.join(script_dir, CSV_FILE))}
    devices = []
    for a in read_devices(affected_path):
        devices.append({
            "Device ID": ids.get(a["Device Name"], ""),
            "Device Name": a["Device Name"],
            "Device Address": a["Device Address"],
            "Device Status": get_device_status(a["Device Address"]),
        })

    print(f"Creating tickets for {len(devices)} device(s)...\n")
    print(f"{'Device':<8} {'IP':<16} {'Device Status':<14} {'Issue Type':<16} Web Service Response")
    print("=" * 100)

    for device in devices:
        name = device["Device Name"]
        ip = device["Device Address"]
        left = f"{name:<8} {ip:<16} {device['Device Status']:<14} {ISSUE_TYPE:<16}"
        try:
            resp = create_ticket(device)
            if resp.status_code in (200, 201):
                print(f"{left} OK {resp.status_code} - {resp.text[:50]}")
            else:
                print(f"{left} FAIL {resp.status_code} - {resp.text[:50]}")
        except Exception as e:
            print(f"{left} ERROR {e}")

if __name__ == "__main__":
    main()