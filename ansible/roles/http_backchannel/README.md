# http_backchannel

Ansible role to configure Traefik as an HTTP backchannel with Let's Encrypt certificates via Route53 DNS challenge.

## Requirements

- macOS with Homebrew installed
- AWS credentials with Route53 permissions for DNS challenge

## Role Variables

Available variables are listed in `defaults/main.yml`:

- `http_backchannel_acme_email`: Email for Let's Encrypt notifications (required)
- `http_backchannel_dnsname`: Domain name for wildcard certificate (required)
- `http_backchannel_aws_access_key_id`: AWS access key for Route53 (required)
- `http_backchannel_aws_secret_access_key`: AWS secret key for Route53 (required)
- `http_backchannel_aws_region`: AWS region for Route53 (default: "us-east-1")
- `http_backchannel_log_level`: Traefik log level (default: "DEBUG")
- `http_backchannel_traefik_binary`: Path to Traefik binary (default: "/opt/homebrew/bin/traefik")
- `http_backchannel_subdomains`: Dictionary mapping subdomains to localhost backend settings (default: `{}`)

## Linux firewall

Set `http_backchannel_firewalld_enable: true` to manage a dedicated firewalld
zone in this role. This requires running firewalld and its Python bindings
on the managed host, and the `ansible.posix` collection on the controller.

The default `backchannel` zone is assigned to `tailscale0` and allows
SSH, HTTP, and HTTPS. The role does not open web ports in the LAN zone
or make the Tailscale interface trusted.
Override `http_backchannel_firewalld_zone`,
`http_backchannel_firewalld_interface`,
`http_backchannel_firewalld_services`, or `http_backchannel_firewalld_ports`
as needed. Ports use firewalld syntax, such as `22000/tcp`.

Moving an interface into this zone replaces its previous zone's allowances.
List any other required tailnet services explicitly;
for example, add `syncthing` to the services list for direct synchronization.
The lists add allowances; removing an entry does not revoke an existing rule.
Disabling management does not remove the zone or its interface assignment.
Creating the zone requires a firewalld reload, which discards unrelated
runtime-only firewall changes.

## Dependencies

None

## Example Playbook

```yaml
- hosts: backchannel_servers
  roles:
    - role: http_backchannel
      vars:
        http_backchannel_acme_email: "admin@example.com"
        http_backchannel_dnsname: "backchannel.example.com"
        http_backchannel_aws_access_key_id: "AKIAIOSFODNN7EXAMPLE"
        http_backchannel_aws_secret_access_key: "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
```

## Subdomain Routes

Use `http_backchannel_subdomains` in `host_vars` to route subdomains to localhost backends:

```yaml
# In host_vars/myhost.yml
http_backchannel_dnsname: myhost.backchannel.example.com
http_backchannel_subdomains:
  plex: {port: 32400}
  syncthing: {port: 8384, passHostHeader: false}
```

Each entry requires a `port`. Traefik forwards the original `Host` header by default.
Set `passHostHeader: false` to send the backend's host and port instead,
for example when Syncthing's localhost GUI rejects the public hostname.

This creates the following Traefik routes:
- `plex.myhost.backchannel.example.com` → `http://127.0.0.1:32400`
- `syncthing.myhost.backchannel.example.com` → `http://127.0.0.1:8384`

All routes automatically use HTTPS with Let's Encrypt certificates. Requests to unmatched subdomains will return Traefik's 404 page.

## What This Role Does

1. Installs Traefik via Homebrew
2. Creates `/usr/local/etc/traefik/` with secure permissions (700, owned by root)
3. Creates subdirectories and files:
   - `dynamic/` - for dynamic Traefik configuration
   - `acme.json` - for Let's Encrypt certificate storage
   - `traefik.yml` - main Traefik configuration
   - `awscreds.conf` - AWS credentials for Route53 DNS challenge
   - `awsconfig.conf` - AWS config with region settings
4. Installs a launch daemon that runs Traefik on system boot
5. Configures Traefik to:
   - Listen on ports 80 and 443
   - Automatically redirect HTTP to HTTPS
   - Obtain wildcard certificates via Let's Encrypt using Route53 DNS challenge
   - Request certificates for both the domain and all subdomains (*.domain)
   - Store certificates in `acme.json`
   - Route configured subdomains to localhost ports

## Post-Installation

After running this role:

1. Configure subdomain routes in your `host_vars` (see example above)
2. Traefik will automatically reload when files in the dynamic directory change
3. Check logs at:
   - `/var/log/traefik.log` - main log (configured in traefik.yml)
   - `/var/log/traefik-access.log` - access log (configured in traefik.yml)

## Managing the Service

```bash
# Check status
sudo launchctl print system/us.younix.backchannel

# Stop service
sudo launchctl bootout system/us.younix.backchannel

# Start service
sudo launchctl bootstrap system /Library/LaunchDaemons/us.younix.backchannel.plist

# Restart service
sudo launchctl kickstart -k system/us.younix.backchannel

# View logs
tail -f /var/log/traefik.log
tail -f /var/log/traefik-access.log
```

## License

MIT

## Author Information

Created for psyops infrastructure management.
