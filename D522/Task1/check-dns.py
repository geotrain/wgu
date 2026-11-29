# Greg Westmoreland
# Task 1 - D1

import csv
import os
import paramiko

CSV_FILE = "network-device-list.csv"
DNS_DEVICES = ("DNS1", "DNS2")
DNS_SERVICE = "bind9"

def read_devices(csv_path):
    with open(csv_path, newline="") as f:
        return list(csv.DictReader(f))

def check_dns_service(host, username, password, service):
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

    print(f"Attempting connection to DNS server with IP/Port {host}:22 ...")
    client.connect(hostname=host, port=22, username=username, password=password, timeout=15)
    print("Successfully connected.\n")

    _, stdout, stderr = client.exec_command(
        f"sudo systemctl status {service} --no-pager"
    )
    output = stdout.read().decode()
    error = stderr.read().decode()
    client.close()

    return output if output else error

def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    csv_path = os.path.join(script_dir, CSV_FILE)
    devices = read_devices(csv_path)
    dns_servers = [d for d in devices if d["Device Name"] in DNS_DEVICES]

    for server in dns_servers:
        name = server["Device Name"]
        ip = server["Device Address"]
        print("=" * 50)
        print(f"Checking {name} ({ip})")
        print("=" * 50)

        try:
            status_output = check_dns_service(
                ip,
                server["Username"],
                server["Password"],
                DNS_SERVICE
            )
        except Exception as e:
            print(f"[ERROR] Could not connect to {name} ({ip}): {e}\n")
            continue

        print(f"DNS Service ({DNS_SERVICE}) Status on {name}:")
        print(status_output)

        if "inactive" in status_output or "failed" in status_output:
            print(f"[CONFIRMED] {DNS_SERVICE} on {name} is confirmed to be DOWN. Immediate remediation required.\n")
        elif "active (running)" in status_output:
            print(f"[INFO] {DNS_SERVICE} on {name} is confirmed to be currently UP.\n")
        else:
            print(f"[UNKNOWN] Could not determine {DNS_SERVICE} status on {name}.\n")

if __name__ == "__main__":
    main()
