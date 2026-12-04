#!/usr/bin/env bash
# Run ON THE VPS from the uploaded folder (scp -r lye-calc-mcp linuxuser@<vps>:~/). Asks for sudo.
# Then add deploy/nginx-locations.conf to the mcp.zhukovskyi.space nginx site (see the comment in that file).
set -euo pipefail
cd "$(dirname "$0")/.."
sudo mkdir -p /opt/lye-calc-mcp/data && sudo chown -R "$USER" /opt/lye-calc-mcp
cp server.py soap_core.py links.py requirements.txt LICENSE /opt/lye-calc-mcp/
cp data/oils.json /opt/lye-calc-mcp/data/
python3 -m venv /opt/lye-calc-mcp/.venv
/opt/lye-calc-mcp/.venv/bin/pip install -q -r /opt/lye-calc-mcp/requirements.txt
chmod -R a+rX /opt/lye-calc-mcp   # the service runs as a DynamicUser and reads these as "other"
sudo cp deploy/lye-calc-mcp.service /etc/systemd/system/
sudo touch /etc/lye-calc-mcp.env && sudo chmod 600 /etc/lye-calc-mcp.env
sudo systemctl daemon-reload && sudo systemctl enable --now lye-calc-mcp
sleep 2 && curl -fsS http://127.0.0.1:8811/health && echo " <- server up"
