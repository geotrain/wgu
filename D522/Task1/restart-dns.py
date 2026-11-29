# Greg Westmoreland
# Task 1 - D2

import csv
import os
import paramiko
import time

CSV_FILE = "network-device-list.csv"
DNS_DEVICES = ("DNS1", "DNS2")
DNS_SERVICE = "bind9"

def read_devices(csv_path):
    with open(csv_path, newline="") as f:
        return list(csv.DictReader(f))

def run_ssh_command(client, command):
    _, stdout, stderr = client.exec_command(command)
    out = stdout.read().decode()
    err = stderr.read().decode()
    return out if out else err

def restart_dns_service(host, username, password, service):
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

    print(f"Attempting connection to DNS server with IP/Port {host}:22 ...")
    client.connect(hostname=host, port=22, username=username, password=password, timeout=15)
    print("Successfully connected.\n")

    print(f"Step [1 of 3] Checking current status of {service} ...")
    pre_status = run_ssh_command(client, f"sudo systemctl status {service} --no-pager")
    print(pre_status)

    print(f"Step [2 of 3] Restarting {service} ...")
    run_ssh_command(client, f"sudo systemctl restart {service}")
    time.sleep(3)

    print(f"Step [3 of 3] Verifying {service} status after restart ...")
    post_status = run_ssh_command(client, f"sudo systemctl status {service} --no-pager")
    print(post_status)

    client.close()
    return post_status

def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    csv_path = os.path.join(script_dir, CSV_FILE)
    devices = read_devices(csv_path)
    dns_servers = [d for d in devices if d["Device Name"] in DNS_DEVICES]

    for server in dns_servers:
        name = server["Device Name"]
        ip = server["Device Address"]
        print("=" * 50)
        print(f"Restarting DNS service on {name} ({ip})")
        print("=" * 50)

        try:
            post_status = restart_dns_service(
                ip,
                server["Username"],
                server["Password"],
                DNS_SERVICE
            )
        except Exception as e:
            print(f"[ERROR] Could not connect to {name} ({ip}): {e}\n")
            continue

        if "active (running)" in post_status:
            print(f"[SUCCESS] {DNS_SERVICE} on {name} is confirmed to be UP and running.\n")
        else:
            print(f"[FAILURE] {DNS_SERVICE} on {name} did not start correctly. Manual intervention is needed.\n")

if __name__ == "__main__":
    main()
