# Team Test Tracker — Bottlecapps POS

One page where the testing team sees where Bottlecapps POS testing stands.

- **Link:** https://tms-akash.github.io/team-test-tracker/
- **Tabs:** Dashboard · Coverage · Bugs Reported
- **Opens with:** the team password (ask an admin). Without it the data is scrambled.
- **The team only reads.** Bugs are logged in Zoho as usual. The page shows them after the next update.
- **Updated by:** an admin, with one double-click (below). The page shows "Last updated by Admin" and the time.

Everything on this site is locked with the team password. No keys, no passwords and no names are stored here.

---

## Admin guide (for the two admins only)

### What Publish does
1. Gets the latest version of the tracker.
2. Brings the **one shared coverage plan** up to date. If the other admin changed it, you get their version.
   If **both** of you changed it, Publish stops and uploads nothing, so no change is lost.
3. Reads every bug ticket (tag "Bug") from the Zoho project **"Bottlecapps POS system"** with your
   `zoho.py`. The Zoho key stays on your laptop.
4. Locks everything with the team password and uploads it.

### One-time setup on a new admin laptop
1. Install **Git** and **Python 3** (tick "Add python.exe to PATH").
2. Sign in to GitHub with an account that has write access to this repository (an admin adds you
   under Settings → Collaborators).
3. Get the tracker:
   `git clone https://github.com/tms-akash/team-test-tracker.git`
4. Install the lock library once: `python -m pip install cryptography`
5. Copy **`zoho.py`** (from the other admin — it is never uploaded here) into the `publish` folder.
6. Put the Zoho key on your laptop as three Windows user environment variables:
   `ZOHO_CLIENT_ID`, `ZOHO_CLIENT_SECRET`, `ZOHO_REFRESH_TOKEN` (same key as the other admin).
   Then open a new window and check: `python publish\zoho.py check` → it must say `OK`.
7. Get the shared coverage plan: double-click **Publish.bat** once with `get`, i.e. run
   `Publish.bat get` in a command window. The plan is saved at `publish\work\coverage-plan.md`.

### Every update
- Edit the coverage plan if needed (`publish\work\coverage-plan.md`, or the file set in
  `publish\settings.local.json`).
- Double-click **Publish.bat** and type the team password.
- It ends with `Published: … bugs, … rows.` Refresh the page to see it.

### If something goes wrong
| Message | What to do |
|---|---|
| `wrong team password` | Type it again; it must match the one the page uses |
| `BOTH admins changed the coverage plan` | Agree which changes to keep. Run `Publish.bat get` to take the other admin's version (yours is kept as a copy in `publish\work`) |
| `upload refused` | The other admin published a moment ago. Run Publish again |
| `reading Zoho failed` | Check the Zoho key: `python publish\zoho.py check` |
| `"cryptography" package is missing` | `python -m pip install cryptography` |

### Changing the team password
Run `Publish.bat new-password` in a command window. It asks for the old password, then the new one twice,
and publishes everything locked with the new one. Then give the new password to the other admin and the team.

### Kept only on each admin's laptop (never uploaded)
`publish\zoho.py` · `publish\settings.local.json` · `publish\.state.json` · `publish\work\`

The old Firebase version of this tracker is kept in the Git history under the tag `firebase-version`.
