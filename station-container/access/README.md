# Bird Atlas public password access

The public website and direct origin use the same password-only sign-in form. The private bookmark keeps its owner identity checks. Settings changes and live microphone grants always require the existing station authorization online.

## Installing and checking access

Before the first install, export `BIRD_ATLAS_PUBLIC_ORIGIN` as the HTTPS origin of the address people use to sign in, for example `https://atlas.example.org`. Omit the trailing slash and path. Use the same origin when packaging the website. The installer stores it in the user service and reuses it when you rotate passwords.

Use a Python build with OpenSSL scrypt for the tests. Stage `access.py`, `gateway.conf` and `install_access.py` together on the home server. Run `python3 -B install_access.py` as the existing service account. By default the installer copies the station’s salted password verifier without reading the password itself. It saves private recovery files, starts the loopback verifier, reloads the gateway and checks anonymous denial, authenticated access and private viewing.

Run `python3 -B install_access.py --check` from the staged access directory to check the verifier without writing files. In shared mode this compares it with the current station verifier. Rerun the installer after changing the station password. In separate mode it checks the independent verifier format. Verify actual sign-in through the online address after either change.

## Separating viewing from station controls

The shared default gives a viewer the same password used for owner actions. Before sharing online access, run `python3 -B install_access.py --set-viewing-password` from a private terminal on the home server and enter a different, unique password twice. This replaces the password used for **all** online sign-ins, including the owner’s. Visitors can view the site and hear saved recordings. Keep the station password private for Settings, live listening and other owner actions. This option leaves Pi, Wi-Fi, administrator and station credentials unchanged.

Changing the viewing password invalidates earlier viewing sessions. Repeat the command to rotate it. Ordinary reinstalls preserve the separate verifier. Keep its backup private and restore the matching verifier and service together if rolling back. Older access services cannot read the separate verifier format.

Normal viewing uses signed seven-day HttpOnly, Secure, SameSite=Strict session cookies. The loopback machine check remains separate; its credential is never forwarded by the public proxy.

The native microphone bundle supports `package.py --access-only --installed-release PATH --output PATH`. This preserves the installed website, manifest and recorder files and updates native verification to use a separate owner-only machine credential on the exact loopback public endpoint. The credential is never packaged or printed. Publish the forwarding proxy together with gateway activation so browser credentials reach the protected origin and cached artwork cannot bypass authentication.

Use the installation record under `~/.local/share/bird-atlas-access/installation.json` to locate its private rollback configuration. Disable the global nginx access include only as a deliberate rollback: that reopens public viewing. Keep the configured password/check files private.
