# Setup, from an empty Windows PC

What you get: Trino, Keycloak, PostgreSQL, nginx and the MCP server, running in Linux inside Windows (WSL), and Claude Code in Windows to ask the questions.

You need Windows 11 with administrator rights for step 1, about 10 GB of free disk space, 8 GB of memory or more, an internet connection, and a Claude account.

## 1. Linux inside Windows

In PowerShell **as administrator**:

```powershell
wsl --install Ubuntu-24.04
```

Restart the PC if it asks. Ubuntu then asks for a user name and a password: choose them freely, and remember the password for step 4. Use version 24.04: the setup takes PostgreSQL 16 from it.

## 2. The Windows programs

In a normal PowerShell, **not** as administrator:

```powershell
winget install -e --id Git.Git
winget install -e --id Python.Python.3.12
winget install -e --id Anthropic.ClaudeCode
winget install -e --id FiloSottile.mkcert
```

Close PowerShell and open it again, so that it finds them. Then:

```powershell
mkcert -install     # Windows asks to trust a new authority: answer Yes
claude              # log in to your Claude account, then type /exit
```

mkcert makes the HTTPS certificates of the demo trusted by this PC, without cost. The key of its authority stays in `%LOCALAPPDATA%\mkcert`: never share it. Whoever has it can imitate any web site towards this PC.

## 3. The files

Clone this repository, or copy its folder, on a disk of Windows, for instance in `C:\git\trino-data-mesh-demo`. The rest of this page uses that folder: replace it with yours.

## 4. Install

Open Ubuntu from the Start menu, and type:

```bash
sudo apt-get update && sudo apt-get install -y curl unzip openssl
curl -LsSf https://astral.sh/uv/install.sh | sh
cd /mnt/c/git/trino-data-mesh-demo
./setup.sh
```

It takes a few minutes, and downloads about 1 GB in `~/trino-mesh`. Nothing is installed as a system service.

## 5. Start

Still in Ubuntu, in the same folder:

```bash
./demo.sh start      # the services; the first time, it also creates the passwords and the certificates
./demo.sh build      # the access rules, then the views
./demo.sh verify     # must end with: 50 of 50 checks passed
```

Open <https://localhost:8440>: the page with all the addresses. The browser must not show any warning.

## 6. Ask

The password of the demo accounts is `USERS_PASSWORD` in `build\secrets.env`.

**As yourself**, in PowerShell:

```powershell
cd C:\git\trino-data-mesh-demo
claude
```

Accept the `trino` server, then type `/mcp`, choose `trino`, *Authenticate*. Log in as `rep_alice` or `buyer_blue`, and ask: *What is our margin per label?* To become somebody else, clear the authentication in `/mcp`, and log out on the page *Keycloak, my account*.

**As several people**, one after the other:

```powershell
python ask.py "What is our margin per label?" --as rep_alice buyer_blue
```

The login page opens once per person. Claude runs in an empty folder there, so it only knows what the MCP server gives it. Prefer this way in front of an audience.

## Every day

| | In Ubuntu, in the folder of the demo |
|---|---|
| Start, also after a restart of the PC | `./demo.sh start` |
| After a change in `dbt/` or `governance/` | `./demo.sh build`, then `./demo.sh verify` |
| Stop | `./demo.sh stop` |

## When it does not work

| What you see | What to do |
|---|---|
| The browser warns about the certificate | The certificates were created before mkcert was there. `./demo.sh stop`, delete `build/certs`, `./demo.sh start` |
| `./demo.sh start` says that a service did not start | It shows the end of its log. All the logs are in `~/trino-mesh/log` |
| A port is already in use | The demo needs 3000, 3001, 5433, 8081, 8090, 8440, 8443, 8444, and 8765 in Windows during a login |
| The services are gone after a while | WSL may stop when no Ubuntu window is open: keep one open, and `./demo.sh start` again |
| `ask.py` says that the browser is logged in as somebody else | Log out on the page *Keycloak, my account*, or use a private window |

## Remove it

1. `./demo.sh stop`, then delete `~/trino-mesh` in Ubuntu and the folder of the demo.
2. `mkcert -uninstall` in PowerShell, then delete `%LOCALAPPDATA%\mkcert`.
3. To remove Ubuntu and **everything in it**: `wsl --unregister Ubuntu-24.04`.
