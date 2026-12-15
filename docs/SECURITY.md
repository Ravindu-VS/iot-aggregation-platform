# Security

**In place**
- Boards send a shared key in `X-API-Key`. Without `DEVICE_API_KEY` set, anyone who can reach the API can post readings.
- Sensor ids and metric names accept only safe characters, and the dashboard escapes everything it shows. A
  Content-Security-Policy blocks inline and third-party scripts.
- Containers run without root, with a read-only file system and no capabilities (`api`, `worker`, `frontend`).
- Only the dashboard port can be opened to the network. `/metrics` is not served publicly.
- Passwords come from `.env` or a Kubernetes Secret, both git-ignored. There are no default passwords.
- Kubernetes blocks all traffic between pods that is not listed in `networkpolicy.yaml`.
- CI scans the git history for secrets, the Python packages and the images for known vulnerabilities.

**Known gaps**
- The dashboard has no login. Anyone who can open it can read all data and clear alerts. Put it behind a VPN or an
  authenticating proxy before exposing it.
- One key is shared by all boards, so a lost board means changing the key on every one.
- The firmware encrypts its traffic but does not verify the server certificate (`setInsecure`), so it would not notice
  an impostor server. Pin the CA certificate with `setTrustAnchors` before using it outside a trusted network.
- Without the `https` profile, Docker Compose serves plain HTTP. Use `deploy/server/setup.sh` for anything beyond the
  local network.
- Alloy reads the Docker socket, which is equivalent to root on the host. Leave out the `monitoring` profile where that
  is not acceptable.
- SeaweedFS checks keys on its S3 port only. Its other ports stay inside the Docker network, where any container can
  reach them; in Kubernetes, `networkpolicy.yaml` blocks them.
