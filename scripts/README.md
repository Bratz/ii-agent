# scripts/

Operational helpers for the ii-agent repo.

## Browser profile management

Named browser profiles give agents a persistent Chrome session (cookies, localStorage, IndexedDB) tied to a profile name. Agents configured with `browser=True` will use the profile specified via `BrowserConfig.profile_name`.

### Create a profile
    python scripts/browser_profile.py create bancs-demo

### Log in manually to seed a session
    .\scripts\browser-login.ps1 bancs-demo https://demoapps.tcsbancs.com/branchportal
    # ...complete login in the browser window that opens, then close it.
    # Cookies and storage are persisted to ~/.ii-agent/browser/bancs-demo/

### List / reset / delete profiles
    python scripts/browser_profile.py list
    python scripts/browser_profile.py reset bancs-demo --yes
    python scripts/browser_profile.py delete bancs-demo --yes

Profile storage: `~/.ii-agent/browser/<name>/user-data/`
Deleted profiles go to: `~/.ii-agent/browser/.trash/<name>-<timestamp>/`
