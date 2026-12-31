# Beacon Agent

This agent is used to monitor the state of a system and send periodic updates, or updates on thresholds reached to a remote server which in turn then will notify a user so they can take action.

Beacon Agent currently implements pushing the status to a [UptimeKuma](https://uptime.kuma.pet/) server, which can then send push notifications to a user using for example [Gotify](https://gotify.net/).

The Beacon Agent currently has the following features:
- Read basic system info like CPU load, Memory and Disk usage
- Check for any required security packages requiring upgrading
- Check whether a reboot is required via `/var/run/reboot-required` on Debian/Ubuntu systems
- Read S.M.A.R.T. values of SATA, SCSCI and NVME disks
- Validate disks are consecutive, i.e. no disk fails completely during system runtime
- On Docker hosts: Validate all docker containers currently known are in state running
- On Proxmox hosts: Validate all virtual machines and LX containers are in state running

## Example

![example_UptimeKuma.png](doc/example_UptimeKuma.png) 

# Requirements
The agent is written in Python and is known to work on Python 3.8. The agent has been tested on the following servers:
- Proxmox 7.x
- Ubuntu 22.04
- Synology NAS DSM 7.2.x

# Configuration
Configure your `config.json`, by updating the relevant fields:

    {
      "agent": {
        "api_type": "UptimeKuma",
        "api_url": "https://status.example.ch/api/push",
        "api_key": "your_api_key_here",
        "refresh_interval_seconds": 10,
        "notify_delay_minutes": 10,
        "notify_threshold_percent": 90
      },
      "system_metrics": {},
      "smartctl": {
        "enabled": true
      },
      "docker": {
        "enabled": true,
        "ignored_containers": []
      },
      "proxmox": {
        "enabled": true,
        "token_id": "",
        "token_secret": ""
      }
    }

Currently `api_type` can be one of `UptimeKuma` or `Simulated`.

Docker containers whose names appear in `docker.ignored_containers` are excluded from monitoring. Entries can be either a container name (for example, `intruvia-prepare-state-1`) or a project-qualified name (for example, `intruvia:intruvia-prepare-state-1`, matching the Kuma alert format). Matching is exact and case-sensitive; the default empty list keeps all containers.

To disable a reader, simply delete the section in the config file, or set `enabled` to `false`.

After modifying the file, restart the systemd service:

    sudo systemctl restart beacon-agent.service


# Installation

## Debian systems
### Install the latest GitHub release
Install the package dependencies first:

    sudo apt install python3-requests python3-psutil

Then download and install the latest release package:

    tag=$(curl -fsSLI -o /dev/null -w '%{url_effective}' https://github.com/eitch/beacon-agent/releases/latest) && tag=${tag##*/tag/} && curl -fL "https://github.com/eitch/beacon-agent/releases/download/${tag}/beacon-agent-${tag#v}.deb" -o "beacon-agent-${tag#v}.deb" && sudo dpkg -i "beacon-agent-${tag#v}.deb"

If installing `beacon-agent-0.2.9.deb` failed because `/usr/share/doc` is excluded or missing, and that package is still in the current directory, restore its example file and complete configuration before installing the fixed release:

    tmp=$(mktemp -d)
    dpkg-deb -x beacon-agent-0.2.9.deb "$tmp"
    sudo install -D -m 0644 "$tmp/usr/share/doc/beacon-agent/example_config.json" /usr/share/doc/beacon-agent/example_config.json
    rm -r "$tmp"
    sudo dpkg --configure -a

This restores only the packaged example; it does not overwrite `/etc/beacon-agent/config.json`. New packages also include the example under `/usr/share/beacon-agent`, so setup does not depend on documentation being installed. The installer creates `config.json` when it is missing, but preserves an existing config and its permissions. A dangling symlink or a config path that is not a regular file is left untouched and prevents the service from starting; repair the link or path, then run `sudo dpkg --configure -a` and restart `beacon-agent.service`.

### Build from source
Build debian package:

    ./build-deb.sh

Copy the package to your server and install the package:

    sudo apt install python3-requests python3-psutil
    sudo dpkg -i dist/beacon-agent-0.1.0.deb

Update your configuration, as described below, then restart the service:

    sudo systemctl restart beacon-agent.service

### Uninstall
To uninstall the agent, use the following command:

    sudo dpkg --remove beacon-agent

## Non-Debian systems, using systemd
### Synology NAS (DSM 7.x)
Ensure Python 3, the `requests` and `psutil` Python modules, and systemd are available. This downloads the latest release, installs it under `/usr/local/lib`, and copies the example configuration only if no `config.json` exists, preserving your configuration on upgrades:

    tag=$(curl -fsSLI -o /dev/null -w '%{url_effective}' https://github.com/eitch/beacon-agent/releases/latest) && tag=${tag##*/tag/} && curl -fL "https://github.com/eitch/beacon-agent/releases/download/${tag}/beacon-agent-${tag#v}.tar.gz" -o "/tmp/beacon-agent-${tag#v}.tar.gz" && sudo tar -xzf "/tmp/beacon-agent-${tag#v}.tar.gz" -C /usr/local/lib && if [ ! -e /usr/local/lib/beacon-agent/config.json ]; then sudo cp /usr/local/lib/beacon-agent/example_config.json /usr/local/lib/beacon-agent/config.json; fi && sudo /usr/local/lib/beacon-agent/install_systemd.sh

Edit `/usr/local/lib/beacon-agent/config.json` for your system, then restart the service with `sudo systemctl restart beacon-agent.service`.

### Build tarball from source
Build tarball:

    ./build-dist.sh

Copy the package to your server and then extract it:

    tar -xvzf beacon-agent-0.1.0.tar.gz

Move/copy the `beacon-agent` directory to an appropriate place, e.g. `/usr/local/lib`

    sudo mv beacon-agent /usr/local/lib/
    cd /usr/local/lib/beacon-agent

Copy the example config and update it for your system:

    cp example_config.json config.json

Install the systemd service:

    sudo /usr/local/lib/beacon-agent/install_systemd.sh
    sudo journalctl --follow --unit beacon-agent.service

### Upgrade
Copy the package to your server and then extract it:

    tar -xvzf beacon-agent-0.2.0.tar.gz

And use rsync to copy the files, excluding any config file:

    sudo systemctl stop beacon-agent.service
    sudo rsync -avr --exclude='*config.json' beacon-agent/ /usr/local/lib/beacon-agent
    sudo /usr/local/lib/beacon-agent/install_systemd.sh
    sudo systemctl status beacon-agent.service
    sudo journalctl --follow --unit beacon-agent.service

And now remove the temporary files, which were extracted:

    rm -rf beacon-agent*

### Uninstall
To remove the agent, use the following commands:

    sudo systemctl stop beacon-agent.service
    sudo rm /etc/systemd/system/beacon-agent.service
    sudo rm -rf /usr/local/lib/beacon-agent
