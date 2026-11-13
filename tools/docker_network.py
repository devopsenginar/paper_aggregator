"""Add narrow runtime exceptions when this Linux host drops Docker forwarding.

Optional host setup, not an application service. Rules apply only to br-paperagg.
Requires the existing nftables 'inet filter' input/forward chains. Does not change
chain policies, VPN configuration, other bridges, or persist rules across reboot.
"""
import ipaddress
import subprocess
from pathlib import Path


if __name__ == "__main__":
    nameservers = [line.split()[1] for line in Path("/etc/resolv.conf").read_text().splitlines()
                   if line.startswith("nameserver ")]
    addresses = [str(ipaddress.IPv4Address(value)) for value in nameservers if ":" not in value]
    rules = [
        ("forward", "paper-aggregator-internal", 'iifname "br-paperagg" oifname "br-paperagg" accept'),
        ("forward", "paper-aggregator-https", 'iifname "br-paperagg" tcp dport { 80, 443 } accept'),
        ("forward", "paper-aggregator-replies", 'oifname "br-paperagg" ct state established,related accept'),
    ]
    for i, address in enumerate(addresses):
        for chain in ("input", "forward"):
            for protocol in ("tcp", "udp"):
                rules.append((chain, f"paper-aggregator-dns-{chain}-{protocol}-{i}",
                    f'iifname "br-paperagg" ip daddr {address} {protocol} dport 53 accept'))
    commands = ["set -eu", "apk add --no-cache nftables >/dev/null",
                "nft list chain inet filter forward >/dev/null",
                "nft list chain inet filter input >/dev/null"]
    for chain, label, rule in rules:
        commands.append(f"if ! nft list chain inet filter {chain} | grep -Fq '{label}'; then\n"
                        f"  nft 'add rule inet filter {chain} {rule} comment \"{label}\"'\nfi")
    subprocess.run(["docker", "run", "--rm", "-i", "--network", "host", "--cap-add", "NET_ADMIN",
                    "alpine:3.21", "sh"], input="\n".join(commands), text=True, check=True)
    print("Runtime nftables exceptions installed for br-paperagg only.")
