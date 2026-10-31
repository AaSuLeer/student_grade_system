# Student Grade System

Flask-based student grade management and academic feedback system, with
administrator, teacher and student roles, grade import/export, review workflows,
AI exam analysis and the EVA assistant. Phase reports are in `mds/`.

## Restoring from GitHub

Use Python 3.11 or later and a local MySQL database. After cloning, create the
`student_grade_system` database (UTF-8/utf8mb4) and a database user, then copy
`.env.example` to `.env`. Set `DATABASE_URL` with your own database username and
password. The repository deliberately excludes `.env`, certificate private keys,
local databases, uploaded files, logs and the Python virtual environment.
Existing machine credentials and database contents are not part of this source
archive; the migrations and `seed-demo` command recreate a demo database.

Install the dependencies and generate certificates using the setup commands
below. Set the LAN IP to your current address. `setup_lan_https.py` generates a
fresh session secret and HTTPS certificates. AI features use mock mode by
default; real AI access requires your own provider settings in `.env`.

For automated checks, run `.venv\\Scripts\\python.exe -m pytest tests -q`.

## HTTPS LAN access

The standard service URL is:

```text
https://student-grade.local:8443
```

The current WLAN IPv4 fallback URL is:

```text
https://10.162.236.233:8443
```

TLS certificates do not bind ports. The certificate only covers DNS names and IP addresses, so changing `8443` to another port does not require a new certificate. Changing the IP or hostname does require regenerating the server certificate.

## Setup

```powershell
cd D:\IS\student_grade_system

python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

.\.venv\Scripts\python.exe scripts\setup_lan_https.py --server-name student-grade.local --lan-ip 10.162.236.233 --port 8443

.\.venv\Scripts\flask.exe --app app.py db upgrade
.\.venv\Scripts\flask.exe --app app.py seed-demo

.\.venv\Scripts\python.exe app.py
```

Or run:

```powershell
.\first_run.ps1
.\start.ps1
```

## Certificate trust

Install this public CA certificate on each client device:

```text
certs\lan-ca.crt
```

Do not copy, share, upload, or commit:

```text
certs\lan-ca.key
certs\server.key
```

## Windows firewall

Run in Administrator PowerShell if other LAN devices cannot connect:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\open_https_firewall.ps1 -Port 8443
```

The default firewall rule only allows `LocalSubnet`. Do not use `-AllowAny` unless you intentionally want broader access.

## Hostname mapping

On the server machine, add this to `C:\Windows\System32\drivers\etc\hosts` if `student-grade.local` does not resolve:

```text
127.0.0.1 student-grade.local
```

On another LAN device, map the hostname to the server WLAN IP:

```text
10.162.236.233 student-grade.local
```

If hosts/DNS is not configured on the client, use:

```text
https://10.162.236.233:8443
```

## Clash Verge+ / VPN

When Clash Verge+ or VPN is enabled, LAN traffic must bypass the proxy. In Clash rules, add or verify:

```yaml
- DOMAIN,student-grade.local,DIRECT
- DOMAIN,LAPTOP-0S7L1745,DIRECT
- IP-CIDR,10.0.0.0/8,DIRECT,no-resolve
- IP-CIDR,172.16.0.0/12,DIRECT,no-resolve
- IP-CIDR,192.168.0.0/16,DIRECT,no-resolve
```

If TUN mode is enabled, also enable LAN bypass / bypass private networks. If `10.162.236.233` changes after reconnecting Wi-Fi or VPN, rerun:

```powershell
.\.venv\Scripts\python.exe scripts\setup_lan_https.py --server-name student-grade.local --lan-ip <new-ip> --port 8443
```

Reinstalling `lan-ca.crt` is not required unless the CA is rotated with `--rotate-ca`.
