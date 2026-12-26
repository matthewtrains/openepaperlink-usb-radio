#!/bin/sh
# Installs the server so that it starts by itself (Debian 13, systemd). Run as root, with your tags' channel:
#   sh install.sh 203
# Running it again updates the program and keeps the tag list and pictures.
set -e
case "$1" in
    10[0-5]|20[0-5]) ;;
    *) echo "Usage: sh install.sh CHANNEL    (100-105 for 868 MHz, 200-205 for 915 MHz)"; exit 1 ;;
esac
apt-get install -y python3-aiohttp python3-pil python3-usb python3-serial
id oepl >/dev/null 2>&1 || adduser --system --group --no-create-home oepl
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p /opt/oepl-server
rm -rf /opt/oepl-server/www
cp -r "$here"/v2link.py "$here"/tagimage.py "$here"/oepl_usb.py "$here"/usbport.py "$here"/store.py "$here"/history.py "$here"/screen.py "$here"/hub.py \
      "$here"/bletags.py "$here"/radioservice.py "$here"/updates.py "$here"/server.py "$here"/VERSION "$here"/www /opt/oepl-server/
chown -R root:root /opt/oepl-server
chmod -R a+rX /opt/oepl-server

# Lets the group dialout use the radio. A container gets it as a plain USB device, without a serial port
cat > /etc/systemd/system/oepl-usb.service <<'U'
[Unit]
Description=USB permission for the OpenEPaperLink radio

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/bin/sh -c "chgrp dialout /dev/bus/usb/*/* && chmod 660 /dev/bus/usb/*/*"

[Install]
WantedBy=multi-user.target
U

cat > /etc/systemd/system/oepl-server.service <<U
[Unit]
Description=OpenEPaperLink server for the USB radio
After=network-online.target oepl-usb.service
Wants=network-online.target oepl-usb.service

[Service]
User=oepl
SupplementaryGroups=dialout
StateDirectory=oepl
ExecStart=/usr/bin/python3 -B /opt/oepl-server/server.py --port usb --channel $1 --data /var/lib/oepl
AmbientCapabilities=CAP_NET_BIND_SERVICE
NoNewPrivileges=yes
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
U
# After an update of the radio's firmware a container may have lost the radio, which has a new USB number then.
# The server asks for a restart in that case, and only a container is restarted
cat > /etc/systemd/system/oepl-restart.path <<'U'
[Unit]
Description=Restarts this container when the OpenEPaperLink server asks for it
ConditionVirtualization=container

[Path]
PathChanged=/var/lib/oepl/restart-container

[Install]
WantedBy=multi-user.target
U
cat > /etc/systemd/system/oepl-restart.service <<'U'
[Unit]
Description=Restart of this container
ConditionVirtualization=container

[Service]
Type=oneshot
ExecStart=/usr/bin/systemctl --no-block reboot
U
systemctl daemon-reload
systemctl enable oepl-usb.service oepl-server.service oepl-restart.path
systemctl restart oepl-usb.service
systemctl restart oepl-server.service
systemctl restart oepl-restart.path
sleep 4
systemctl is-active --quiet oepl-server.service && echo SERVER READY || { journalctl -u oepl-server -n 20 --no-pager; echo SERVER FAILED; }
