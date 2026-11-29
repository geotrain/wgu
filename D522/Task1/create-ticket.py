# Greg Westmoreland
# Task 1 - C2

import csv
import os
import sys
import requests
from datetime import datetime

STATUS_FILE = "device-status.csv"
TICKET_URL = "http://helpdesk.d522.wgu.internal:5000/api/tickets"
API_TOKEN = os.environ.get("HELPDESK_API_TOKEN")
ISSUE_SERVICE = "DNS"

def read_devices(csv_path):
    with open(csv_path, newline="") as f:
        return list(csv.DictReader(f))

def get_issue_type(dns_status):
    # The issue type comes from the DNS result that check-devices.py recorded for the device
    if dns_status == "ROGUE":
        return "DNS Compromise"
    if dns_status == "OK":
        return "No Issue - DNS OK"
    if dns_status == "NONE SET":
        return "No DNS Configured"
    return "DNS Not Verified"

def create_ticket(device, issue_type):
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    compromised = issue_type == "DNS Compromise"
    # The API only stores title, description, status and priority, so the device details go in the text
    payload = {
        "title": f"{issue_type} - {device['Device Name']} ({device['Ping Status']})",
        "description": (
            f"Issue Type: {issue_type}\n"
            f"Service: {ISSUE_SERVICE}\n"
            f"Device ID: {device['Device ID']}\n"
            f"Device Name: {device['Device Name']}\n"
            f"IP Address: {device['Device Address']}\n"
            f"Device Status: {device['Ping Status']}\n"
            f"DNS Servers: {device['DNS Servers']}\n"
            f"DNS Status: {device['DNS Status']}\n"
            f"Checked: {timestamp}"
        ),
        "status": "open",
        "priority": "high" if compromised else "low",
    }

    headers = {"Authorization": f"Bearer {API_TOKEN}"}
    return requests.post(TICKET_URL, json=payload, headers=headers, timeout=10)

def main():
    if not API_TOKEN:
        print("[ERROR] Set the HELPDESK_API_TOKEN environment variable before running this script.")
        sys.exit(1)

    script_dir = os.path.dirname(os.path.abspath(__file__))
    status_path = os.path.join(script_dir, STATUS_FILE)
    if not os.path.exists(status_path):
        print(f"[ERROR] {STATUS_FILE} not found. Run check-devices.py first.")
        sys.exit(1)

    devices = read_devices(status_path)

    print(f"Creating tickets for {len(devices)} device(s)...\n")
    print(f"{'Device':<8} {'IP':<16} {'Device Status':<14} {'Issue Type':<20} Web Service Response")
    print("=" * 110)

    for device in devices:
        issue_type = get_issue_type(device["DNS Status"])
        left = f"{device['Device Name']:<8} {device['Device Address']:<16} {device['Ping Status']:<14} {issue_type:<20}"
        try:
            resp = create_ticket(device, issue_type)
            if resp.status_code in (200, 201):
                print(f"{left} OK {resp.status_code} - {resp.text[:40]}")
            else:
                print(f"{left} FAIL {resp.status_code} - {resp.text[:40]}")
        except Exception as e:
            print(f"{left} ERROR {e}")

if __name__ == "__main__":
    main()
